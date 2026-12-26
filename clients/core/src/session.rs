//! One client session with the brain: send frames and element tables, run the
//! brain's commands through the mode gate, answer confirmations and queries.
//!
//! Defaults are the safe ones: dry-run mode (plan, post nothing), full-screen
//! capture unless the user picks Private mode, confirmations denied by a
//! client without UI, Esc twice stops everything.

use std::collections::VecDeque;
use std::time::{Duration, Instant};

use serde::Serialize;
use serde_json::{Value, json};

use crate::backend::{AxAction, Backends};
use crate::effect;
use crate::lines::{self, Line};
use crate::media::{self, MediaKind};
use crate::plan::{self, Mapping};
use crate::privacy::{self, CaptureScope, FrameGuard, TargetBinding};
use crate::tree;
use crate::protocol::*;
use crate::safety::{self, ConfirmPolicy, Decision, InputArbiter, UserEvent};
use crate::transport::{Incoming, Transport};

#[derive(Debug, Clone)]
pub struct ClientConfig {
    /// `client` in session.create, e.g. "drishti-windows/0.1".
    pub client_name: String,
    pub mode: Mode,
    pub scope: CaptureScope,
    pub drive_consent: bool,
    pub confirm: ConfirmPolicy,
    /// `platform` in session.create (macos, windows, linux): the brain plans
    /// ctrl shortcuts on Windows and Linux. From the client name by default.
    pub platform: Option<String>,
    /// The executables the brain keeps off every frame, from session.created.
    /// The brain owns the list; the client applies it and never invents one.
    /// Empty when the brain sent none (a client that does not advertise
    /// `vault.redact` is never sent it).
    pub vault_apps: Vec<String>,
}

impl ClientConfig {
    pub fn new(client_name: &str) -> Self {
        ClientConfig {
            client_name: client_name.to_string(),
            mode: Mode::DryRun,
            scope: CaptureScope::FullScreen { display: 1 },
            drive_consent: false,
            confirm: ConfirmPolicy::Deny,
            platform: platform_of(client_name).map(|p| p.as_str().to_string()),
            vault_apps: Vec::new(),
        }
    }
}

/// Drains the user's input since the last call (the OS monitor).
pub type UserMonitor = Box<dyn FnMut() -> Vec<UserEvent>>;

const KEEP_FRAMES: usize = 16;
/// Reads spent answering "did the typing land?": one, plus two for an app
/// that publishes a field's value late.
const READ_BACK_LOOKS: u8 = 3;
const KEEP_TABLES: usize = 8;

pub struct Client<T: Transport> {
    pub cfg: ClientConfig,
    t: T,
    b: Backends,
    started: Instant,
    ids: u64,
    /// What this session attempted to post, and how much of it it saw.
    tally: effect::Tally,
    pub session: Option<String>,
    seq: u32,
    frames: VecDeque<(u32, Mapping)>,
    guard: FrameGuard,
    tables: VecDeque<(String, Vec<AxElement>)>,
    last_table: Option<(Vec<AxElement>, [u32; 2])>,
    table_serial: u32,
    arbiter: InputArbiter,
    /// Commands not finished yet, the running one first.
    queue: VecDeque<WireCommand>,
    /// When the `wait` at the front of the queue is over.
    wake: Option<Instant>,
    /// Results not sent yet.
    finished: Vec<CommandResult>,
    stopped: bool,
    /// The OS user-input monitor (low-level hooks on Windows), polled between
    /// brain messages and before every command, so takeover and Esc twice
    /// fire while a batch runs.
    monitor: Option<UserMonitor>,
    /// Local-only notes (never sent to the brain or a model).
    pub log: Vec<String>,
    pub said: Vec<String>,
    pub labels: Vec<String>,
    pub results: Vec<CommandResult>,
}

impl<T: Transport> Client<T> {
    pub fn new(cfg: ClientConfig, t: T, b: Backends) -> Self {
        let guard = FrameGuard::new(&cfg.scope);
        Client {
            cfg,
            t,
            b,
            started: Instant::now(),
            tally: effect::Tally::default(),
            ids: 0,
            session: None,
            seq: 0,
            frames: VecDeque::new(),
            guard,
            tables: VecDeque::new(),
            last_table: None,
            table_serial: 0,
            arbiter: InputArbiter::new(),
            queue: VecDeque::new(),
            wake: None,
            finished: Vec::new(),
            stopped: false,
            monitor: None,
            log: Vec::new(),
            said: Vec::new(),
            labels: Vec::new(),
            results: Vec::new(),
        }
    }

    /// What this session attempted to post, and how much of it it saw. One line
    /// of it goes in the client's own report, so a run says how much of what it
    /// did was observed rather than assumed.
    pub fn tally(&self) -> &effect::Tally {
        &self.tally
    }

    pub fn now(&self) -> f64 {
        self.started.elapsed().as_secs_f64()
    }

    pub fn stopped(&self) -> bool {
        self.stopped
    }

    fn send(&mut self, kind: &str, data: &impl Serialize) -> Result<(), String> {
        self.ids += 1;
        let text = encode(kind, self.session.as_deref(), self.now(), self.ids, data);
        self.t.send_text(text)
    }

    fn binding(&self) -> Option<TargetBinding> {
        self.cfg.scope.binding()
    }

    /// Send `session.create` and wait for `session.created`.
    pub fn start(&mut self, timeout: Duration) -> Result<SessionCreated, String> {
        let mut modes = vec![Mode::DryRun];
        if self.cfg.mode != Mode::DryRun {
            modes.push(self.cfg.mode);
        }
        let target_app = match &self.cfg.scope {
            CaptureScope::Private { name, .. } => Some(name.clone()),
            CaptureScope::FullScreen { .. } => None,
        };
        let mut capabilities = vec![CAPABILITIES[0].to_string()];
        if target_app.is_some() {
            capabilities.push(CAPABILITIES[1].to_string()); // element tables need a bound target
        }
        if self.b.capture.names_window_executables() {
            // This client blacks a password manager's window out of a frame, so
            // it is the one that says it can. A client that does not advertise
            // this is never sent the list.
            capabilities.push(VAULT_REDACT.to_string());
        }
        // The brain uses the first display until the frame metadata arrives.
        let mut displays = self.b.capture.displays();
        if self.cfg.platform.as_deref() == Some("windows")
            && let CaptureScope::Private { display, .. } = self.cfg.scope
            && let Some(index) = displays.iter().position(|d| d.id == display)
        {
            displays[..=index].rotate_right(1);
        }
        let create = SessionCreate {
            client: Some(self.cfg.client_name.clone()),
            displays: Some(displays),
            modes,
            mode: self.cfg.mode,
            input_backend: Some(if self.cfg.mode.posts_nothing() {
                "dry-run".into()
            } else {
                self.b.input.name().into()
            }),
            target_app,
            capabilities: Some(capabilities),
            drive_consent: (self.cfg.mode == Mode::Drive).then_some(self.cfg.drive_consent),
            capture: Some(match &self.cfg.scope {
                CaptureScope::Private { .. } => Capture::App,
                CaptureScope::FullScreen { .. } => Capture::Screen,
            }),
            confirmations: Some(self.cfg.confirm != ConfirmPolicy::Deny),
            platform: self.cfg.platform.as_deref().and_then(Platform::parse),
            app_notes: None,
        };
        self.send(ev::SESSION_CREATE, &create)?;
        let deadline = Instant::now() + timeout;
        while Instant::now() < deadline {
            if let Some(BrainEvent::SessionCreated(c)) = self.pump(deadline - Instant::now())? {
                // The list arrives with the session and lasts as long as it does.
                self.cfg.vault_apps = c.vault_apps.clone().unwrap_or_default();
                return Ok(c);
            }
        }
        Err("no session.created from the brain".into())
    }

    pub fn send_text(&mut self, text: &str) -> Result<(), String> {
        self.send(ev::INPUT_TEXT_APPEND, &json!({ "text": text }))
    }

    /// Capture and send one frame if the scope allows it, then the target's
    /// element table (Private mode). Returns whether a frame was sent.
    pub fn capture_once(&mut self) -> Result<bool, String> {
        if self.stopped || self.guard.tripped().is_some() {
            return Ok(false);
        }
        let display = self.cfg.scope.display();
        let bounds = self.b.capture.display_bounds(display).ok_or("unknown display")?;
        let windows = self.b.capture.windows();
        let mut plan = match privacy::plan_capture(&self.cfg.scope, bounds, &windows) {
            Ok(p) => p,
            Err(why) => {
                self.log.push(format!("no frame: {why:?}"));
                return Ok(false);
            }
        };
        // What the brain keeps off every frame, applied to this one before the
        // encoder sees it. Full screen only: a Private-mode frame is built from
        // the bound app's own windows, so the only password manager it can hold
        // is the one the person chose to share.
        if !self.cfg.vault_apps.is_empty() && plan.keep.is_none() {
            plan.redact = privacy::vault_rects(&self.b.capture.app_windows(), &self.cfg.vault_apps, plan.region);
            if !plan.redact.is_empty() {
                self.log.push(format!(
                    "frame: {} password manager window(s) blacked out",
                    plan.redact.len()
                ));
            }
        }
        // Commands run in this same loop, so every input acknowledged so far
        // was posted before this instant and none during the grab.
        let captured = self.now();
        let frame = self.b.capture.grab(display, &plan)?;
        if !self.guard.allow(frame.owner, self.b.probe.as_ref()) {
            self.log
                .push(format!("capture stopped: {}", self.guard.tripped().unwrap_or("guard")));
            return Ok(false);
        }
        self.seq += 1;
        let seq = self.seq;
        let size = [frame.width, frame.height];
        self.t
            .send_binary(media::encode(MediaKind::ScreenFrame, self.now(), seq, &frame.jpeg))?;
        let private = plan.keep.is_some();
        let meta = FrameMeta {
            seq,
            width: Some(frame.width),
            height: Some(frame.height),
            display: Some(display),
            scale: Some(frame.width as f64 / plan.region[2]),
            changed_rect: None,
            region: private.then_some(plan.region),
            windows: plan.windows,
            captured: Some(captured),
        };
        self.send(ev::FRAME_META, &meta)?;
        self.frames.push_back((
            seq,
            Mapping {
                region: plan.region,
                frame: size,
            },
        ));
        while self.frames.len() > KEEP_FRAMES {
            self.frames.pop_front();
        }
        if let Some(target) = self.binding() {
            self.send_table(target, seq, plan.region, size)?;
        }
        Ok(true)
    }

    fn send_table(&mut self, target: TargetBinding, seq: u32, region: [f64; 4], size: [u32; 2]) -> Result<(), String> {
        let tree = self.b.ax.tree(target, region, size)?;
        let t = tree::table(&tree, target, size);
        if t.drops.total() > 0 {
            let line = t.summary();
            self.log.push(line);
        }
        let (elements, truncated) = (t.elements, t.truncated);
        if self.last_table.as_ref() == Some(&(elements.clone(), size))
            && let Some((table, _)) = self.tables.back()
        {
            let table = table.clone();
            return self.send(
                ev::AX_ELEMENTS,
                &AxElements {
                    table,
                    frame_seq: seq,
                    frame: size,
                    elements: None,
                    truncated: None,
                    unchanged: Some(true),
                },
            );
        }
        self.table_serial += 1;
        let table = format!("t{}", self.table_serial);
        self.tables.push_back((table.clone(), elements.clone()));
        while self.tables.len() > KEEP_TABLES {
            self.tables.pop_front();
        }
        self.last_table = Some((elements.clone(), size));
        self.send(
            ev::AX_ELEMENTS,
            &AxElements {
                table,
                frame_seq: seq,
                frame: size,
                elements: Some(elements),
                truncated: truncated.then_some(true),
                unchanged: None,
            },
        )
    }

    /// Receive and handle at most one message, and carry on after a `wait`
    /// that is over. Returns early when a `wait` ends before `timeout`.
    pub fn pump(&mut self, timeout: Duration) -> Result<Option<BrainEvent>, String> {
        let left = |t: Instant| t.saturating_duration_since(Instant::now());
        let timeout = self.wake.map_or(timeout, |t| timeout.min(left(t)));
        let text = match self.t.recv(timeout)? {
            // Only when nothing has arrived: a stop already sent comes first.
            None => return self.run_queue().map(|_| None),
            Some(Incoming::Binary(_)) => return Ok(None), // agent voice: not in this skeleton
            Some(Incoming::Closed) => return Err("brain closed the session".into()),
            Some(Incoming::Text(t)) => t,
        };
        let event = BrainEvent::parse(&text).map_err(|e| e.to_string())?;
        self.handle(&event)?;
        Ok(Some(event))
    }

    fn handle(&mut self, event: &BrainEvent) -> Result<(), String> {
        match event {
            BrainEvent::SessionCreated(c) => self.session = Some(c.session.clone()),
            BrainEvent::Label(l) => {
                if matches!(
                    l.label.as_str(),
                    "Paused" | "Listening" | "Model busy" | "Needs a model" | "Allowance used up"
                ) {
                    // The task ended. As on macOS, what is left never runs and
                    // nothing stays held; the brain forgets its holds here too.
                    // The last two are the brain's other two ways to end with no
                    // answer: nothing configured, and the day's free allowance
                    // spent. A client that only knew "Model busy" kept running the
                    // rest of the batch against a brain that had already stopped.
                    self.queue.clear();
                    self.wake = None;
                    self.release_input();
                }
                self.labels.push(l.label.clone());
            }
            BrainEvent::SelectionRead(r) => {
                // This client does not advertise `selection.read`, so the brain
                // should never ask. If one does, it still gets an answer: a null
                // text is "nothing is selected", and the reason says why there is
                // no text to give. Silence would leave the brain waiting.
                self.send(
                    ev::SELECTION_RESULT,
                    &SelectionResult {
                        query_id: r.query_id.clone(),
                        text: None,
                        app: None,
                        window: None,
                        reason: Some("this client cannot read the selection".into()),
                    },
                )?;
            }
            BrainEvent::SelectionReplace(r) => {
                // Same shape as a read: answer, never go silent, and change nothing.
                self.send(
                    ev::SELECTION_REPLACED,
                    &SelectionReplaced {
                        query_id: r.query_id.clone(),
                        ok: false,
                        reason: Some("this client cannot replace the selection".into()),
                    },
                )?;
            }
            BrainEvent::Say(s) => self.said.push(s.text.clone()),
            BrainEvent::Error(e) => self.log.push(format!("brain error {}: {}", e.code, e.message)),
            BrainEvent::Commands(c) => {
                self.queue.extend(c.cmds.iter().cloned());
                self.run_queue()?;
            }
            BrainEvent::ConfirmRequest(r) => {
                let approved = self.cfg.confirm == ConfirmPolicy::Approve && !self.stopped;
                self.log.push(format!("confirm {:?}: {}", approved, r.summary));
                self.send(
                    ev::CONFIRM_REPLY,
                    &ConfirmReply {
                        confirm_id: r.confirm_id.clone(),
                        approved,
                        unavailable: None,
                    },
                )?;
            }
            BrainEvent::AxQuery(q) => {
                // Only the bound target's elements; without one, nothing (no other app is read).
                let (elements, frame) = match (self.binding(), self.frames.back().map(|(_, m)| *m)) {
                    (Some(target), Some(m)) => {
                        let tree = self.b.ax.tree(target, m.region, m.frame)?;
                        (tree::table(&tree, target, m.frame).elements, Some(m.frame))
                    }
                    _ => (Vec::new(), None),
                };
                let app = match &self.cfg.scope {
                    CaptureScope::Private { name, .. } => Some(name.clone()),
                    CaptureScope::FullScreen { .. } => None,
                };
                self.send(
                    ev::AX_RESULT,
                    &AxResult {
                        query_id: q.query_id.clone(),
                        app,
                        elements,
                        windows: None,
                        frame,
                    },
                )?;
            }
            // Events this client has nothing to do with, named one by one so a
            // new event has to be looked at rather than falling into a bucket.
            // Ink is received and this client draws nothing: the drawing
            // layer belongs to the platform client, not to this core. Both
            // lines exist so a future report of missing ink can tell a brain
            // that never emitted from a client that dropped it.
            BrainEvent::InkDraw(ink) => {
                self.log
                    .push(format!("ink: draw {:?} {} field(s)", ink.shape, ink.params.len()));
                let said = "ink: received, this client draws nothing";
                if !self.log.iter().any(|l| l == said) {
                    self.log.push(said.to_string());
                }
            }
            BrainEvent::TaskUpdated(_)
            | BrainEvent::SafetyStarted(_)
            | BrainEvent::SafetyFinished(_)
            | BrainEvent::ConsentRequest(_)
            | BrainEvent::ClockReport(_)
            | BrainEvent::LiveState(_)
            | BrainEvent::LiveTranscript(_)
            | BrainEvent::LiveActivity(_) => {}
        }
        Ok(())
    }

    /// Run queued commands up to a `wait` that is not over, and send their
    /// results. It never sleeps: frames, queries and stop go on meanwhile.
    fn run_queue(&mut self) -> Result<(), String> {
        while let Some(c) = self.queue.front().cloned() {
            // The user moves first: a takeover or Esc twice since the last
            // command NACKs the rest, which then never run.
            if self.poll_user()? != Decision::Ignore {
                break;
            }
            if let Ok(Line::Wait { ms }) = lines::parse(&c.line)
                && !self.stopped
            {
                let now = Instant::now();
                if now < *self.wake.get_or_insert(now + Duration::from_millis(ms)) {
                    break;
                }
                self.wake = None;
            }
            let result = self.execute(&c);
            self.finished.push(result);
            self.queue.pop_front();
        }
        self.send_results()
    }

    fn send_results(&mut self) -> Result<(), String> {
        if self.finished.is_empty() {
            return Ok(());
        }
        let results = std::mem::take(&mut self.finished);
        self.results.extend(results.iter().cloned());
        self.send(ev::COMMAND_RESULTS, &CommandResults { results })
    }

    fn execute(&mut self, c: &WireCommand) -> CommandResult {
        // When the line started, not when it finished: the brain compares this
        // with the frame the line was planned against, so a line that ran long
        // is not mistaken for one that ran late.
        let started = self.now();
        let outcome = self.run(c);
        let at = self.now();
        let observed = match &outcome {
            Ok(value) => value.as_object().cloned(),
            Err(_) => None,
        };
        match outcome {
            Ok(_) => CommandResult {
                cmd_id: c.cmd_id.clone(),
                ok: true,
                at,
                started: Some(started),
                error: None,
                observed,
            },
            Err(error) => CommandResult {
                cmd_id: c.cmd_id.clone(),
                ok: false,
                at,
                started: Some(started),
                error: Some(error),
                observed: None,
            },
        }
    }

    fn run(&mut self, c: &WireCommand) -> Result<Value, String> {
        if self.stopped {
            return Err("bad_command: stopped by the user".into());
        }
        let line = lines::parse(&c.line).map_err(|e| format!("bad_command: {e}"))?;
        if !line.posts_input() {
            return Ok(json!({ "via": "noop" }));
        }
        let target = self.binding();
        // A line that wants to post is attempted, and refused if it never gets
        // as far as a post: "attempted" is not "reached the call". An element
        // line is counted in `run_element`, so each line is counted once. A mode
        // that posts nothing attempts nothing.
        let counts = !self.cfg.mode.posts_nothing();
        if let Err(e) = safety::check_mode(self.cfg.mode, c.mode, self.cfg.drive_consent, target.is_some()) {
            if counts {
                self.tally.attempted += 1;
                self.tally.refused += 1;
            }
            return Err(e.to_string());
        }
        if line.is_element() {
            return self.run_element(c, &line);
        }
        if counts {
            self.tally.attempted += 1;
        }
        if matches!(&line, Line::Release { key } if key == "all") {
            if self.cfg.mode == Mode::DryRun {
                return Ok(json!({ "via": "dry-run", "planned": ["release all"] }));
            }
            // The brain's own `release all` ends a drag where the pointer is.
            let released = self.release(false);
            return Ok(json!({ "via": "hid-events", "released": released }));
        }
        if let Line::Open { target } = &line {
            return self.open(target);
        }
        let Some(seq) = c.frame_seq.or(c.seq) else {
            if counts {
                self.tally.refused += 1;
            }
            return Err("no_frame_mapping".into());
        };
        let Some(mapping) = self.frames.iter().find(|(s, _)| *s == seq).map(|(_, m)| *m) else {
            if counts {
                self.tally.refused += 1;
            }
            return Err("no_frame_mapping".into());
        };
        let events = match plan::plan(&line, &mapping) {
            Ok(plan::Plan::Input(events)) => events,
            // A line that posts no input is handled above, before the frame
            // mapping is needed. Reaching here means a line kind fell through:
            // say so rather than posting an empty list, which would count as a
            // post that did nothing.
            Ok(plan::Plan::Elsewhere(why)) => {
                if counts {
                    self.tally.refused += 1;
                }
                return Err(format!("bad_command: {why}"));
            }
            Err(e) => {
                if counts {
                    self.tally.refused += 1;
                }
                return Err(e);
            }
        };
        if self.cfg.mode == Mode::DryRun {
            let planned: Vec<String> = events.iter().map(ToString::to_string).collect();
            return Ok(json!({ "via": "dry-run", "planned": planned }));
        }
        // The reading before the post, so the result can say what changed
        // rather than only that a call returned.
        let before = self.b.input.observe(target);
        match self.b.input.post(&events, self.cfg.mode, target) {
            Ok(via) => {
                self.tally.posted += 1;
                let effect = match (before, self.b.input.observe(target)) {
                    (Some(before), Some(after)) => effect::compare(&before, &after),
                    _ => effect::Effect::Unobservable("this backend cannot read the target"),
                };
                self.tally.record(&effect);
                let mut observed = json!({
                    "via": via,
                    "effect": effect.as_str(),
                    "effect_why": effect.why()
                });
                // An action that acted where the pointer was says which window
                // that turned out to be.
                if let Some(window) = self.b.input.resolved_window() {
                    observed["window"] = json!(window);
                }
                Ok(observed)
            }
            Err(e) => {
                self.tally.refused += 1;
                // Part of the events may have gone out: let go of anything
                // the agent still holds before reporting the failure.
                let released = self.release_input();
                if !released.is_empty() {
                    self.log.push(format!("released after a failed post: {released:?}"));
                }
                Err(e)
            }
        }
    }

    /// Let go of every key and button the agent holds (drive mode), as a stop
    /// does: a held mouse button goes back to where it went down first.
    /// Returns the names released; a failure is logged, never fatal.
    pub fn release_input(&mut self) -> Vec<String> {
        self.release(true)
    }

    fn release(&mut self, back: bool) -> Vec<String> {
        if self.cfg.mode.posts_nothing() {
            return Vec::new();
        }
        let res = if back {
            self.b.input.let_go()
        } else {
            self.b.input.release_all()
        };
        match res {
            Ok(names) => names,
            Err(e) => {
                self.log.push(format!("release failed: {e}"));
                Vec::new()
            }
        }
    }

    /// The OS user-input monitor, polled between brain messages and before
    /// every command.
    pub fn set_user_monitor(&mut self, monitor: UserMonitor) {
        self.monitor = Some(monitor);
    }

    /// Feed everything the user did since the last poll to the session.
    /// Returns the strongest decision (KillAll over Interrupt over Ignore).
    pub fn poll_user(&mut self) -> Result<Decision, String> {
        let events = match self.monitor.as_mut() {
            Some(m) => m(),
            None => return Ok(Decision::Ignore),
        };
        let mut strongest = Decision::Ignore;
        for e in events {
            match self.on_user_event(e)? {
                Decision::KillAll => strongest = Decision::KillAll,
                Decision::Interrupt if strongest == Decision::Ignore => strongest = Decision::Interrupt,
                _ => {}
            }
        }
        Ok(strongest)
    }

    /// `open "name"`: no input events. A session with a target app opens only
    /// that app (`Notepad` is `notepad.exe`). Dry-run plans it; the clients
    /// have no launcher yet, so acting says so instead of acknowledging it.
    fn open(&self, name: &str) -> Result<Value, String> {
        let app = |s: &str| s.trim().to_lowercase().trim_end_matches(".exe").to_string();
        if let CaptureScope::Private { name: target, .. } = &self.cfg.scope
            && app(name) != app(target)
        {
            return Err("off_target_app".into());
        }
        if self.cfg.mode == Mode::DryRun {
            return Ok(json!({ "via": "dry-run", "planned": ["open"] }));
        }
        Err("bad_command: this client cannot open apps or folders yet".into())
    }

    /// An element line, counted like a coordinate one: attempted when it wants
    /// to act, posted when the accessibility call returned, refused otherwise.
    fn run_element(&mut self, c: &WireCommand, line: &Line) -> Result<Value, String> {
        let counts = !self.cfg.mode.posts_nothing();
        if counts {
            self.tally.attempted += 1;
        }
        let out = self.element_action(c, line);
        if counts {
            match &out {
                Ok(value) => {
                    // A dry-run line plans and returns without acting: it is not
                    // a post, and the tally must not call it one.
                    if value.get("via").and_then(Value::as_str) != Some("dry-run") {
                        self.tally.posted += 1;
                    }
                }
                Err(_) => self.tally.refused += 1,
            }
        }
        out
    }

    fn element_action(&mut self, c: &WireCommand, line: &Line) -> Result<Value, String> {
        let target = self.binding().ok_or("no_target_app")?;
        let r = c.element.as_ref().ok_or("bad_command: element line without a table")?;
        let n = match line {
            Line::PressElement { n } | Line::TypeElement { n, .. } | Line::FocusElement { n } => *n,
            _ => unreachable!(),
        };
        if n != r.n {
            return Err("bad_command: element id differs from the table reference".into());
        }
        let (_, table) = self.tables.iter().find(|(t, _)| *t == r.table).ok_or("stale_target")?;
        let el = table.iter().find(|e| e.n == Some(n)).cloned().ok_or("stale_target")?;
        // Re-read: the element must still be there with the same role, name and frame.
        let m = self.frames.back().map(|(_, m)| *m).ok_or("no_frame_mapping")?;
        let tree = self.b.ax.tree(target, m.region, m.frame)?;
        let now = tree::table(&tree, target, m.frame).elements;
        let same = |e: &AxElement| {
            e.role == el.role
                && (
                    e.title.as_ref(),
                    e.label.as_ref(),
                    e.placeholder.as_ref(),
                    e.id.as_ref(),
                ) == (
                    el.title.as_ref(),
                    el.label.as_ref(),
                    el.placeholder.as_ref(),
                    el.id.as_ref(),
                )
                && (e.x - el.x).abs() <= 1
                && (e.y - el.y).abs() <= 1
                && (e.w - el.w).abs() <= 1
                && (e.h - el.h).abs() <= 1
        };
        let current = now.into_iter().find(same).ok_or("stale_target")?;
        let action = match line {
            Line::PressElement { .. } => AxAction::Press,
            Line::FocusElement { .. } => AxAction::Focus,
            Line::TypeElement { text, .. } => AxAction::Insert(text.clone()),
            _ => unreachable!(),
        };
        if current.enabled == Some(false) && action != AxAction::Focus {
            return Err("element_disabled".into());
        }
        let read_back = json!({ "role": current.role, "title": current.title, "label": current.label });
        if self.cfg.mode == Mode::DryRun {
            let verb = match action {
                AxAction::Press => "press",
                AxAction::Focus => "focus",
                AxAction::Insert(_) => "insert",
            };
            return Ok(json!({ "via": "dry-run", "planned": [format!("ax {verb} #{n}")], "element": read_back }));
        }
        // The reading before the act, so the result can say what changed rather
        // than only that the call returned.
        let before = self.b.ax.observe(target, &current);
        let via = self.b.ax.act(target, &current, &action)?;
        let mut observed = json!({ "via": via, "element": read_back });
        if let AxAction::Insert(text) = &action {
            // Read-back: look until the app publishes what was typed. A slow
            // app does it a read or two later, so one look at the moment the
            // command returns is not an answer.
            let mut check = tree::ReadBack::new(text.clone(), READ_BACK_LOOKS);
            let mut verdict = tree::Verdict::Missing;
            while let Ok(seen) = self.b.ax.tree(target, m.region, m.frame) {
                verdict = check.look(&seen);
                if !matches!(verdict, tree::Verdict::Waiting) {
                    break;
                }
            }
            observed["landed"] = json!(matches!(verdict, tree::Verdict::Landed(_)));
            observed["looks"] = json!(check.looks_taken());
            if let tree::Verdict::Landed(value) = verdict {
                observed["value"] = json!(value);
            }
        }
        // The effect, read before the act and again after it. The read-back
        // above answers "did the typed text land"; this answers "did anything
        // change at all", and the tally keeps the two apart.
        let effect = match (before, self.b.ax.observe(target, &current)) {
            (Some(before), Some(after)) => effect::compare(&before, &after),
            _ => effect::Effect::Unobservable("this backend cannot read the element"),
        };
        self.tally.record(&effect);
        observed["effect"] = json!(effect.as_str());
        observed["effect_why"] = json!(effect.why());
        Ok(observed)
    }

    /// Feed one user input event from the OS monitor. Esc twice stops the
    /// session for good; other user input NACKs what is in flight.
    ///
    /// Takeover follows the macOS client: it applies while commands are in
    /// flight or the agent holds a key or button, and not in background or
    /// guide mode (the user keeps working elsewhere there). Esc twice applies
    /// in every mode. Both let go of whatever the agent holds.
    pub fn on_user_event(&mut self, e: UserEvent) -> Result<Decision, String> {
        let interrupts = !matches!(self.cfg.mode, Mode::Background | Mode::Guide);
        let busy = interrupts && (!self.queue.is_empty() || !self.b.input.held().is_empty());
        let d = self.arbiter.observe(e, busy);
        let scope = match d {
            Decision::Ignore => return Ok(d),
            Decision::Interrupt => NackScope::UserInput,
            Decision::KillAll => {
                self.stopped = true;
                NackScope::Escape
            }
        };
        let released = self.release_input();
        self.wake = None;
        let cmd_ids: Vec<String> = self.queue.drain(..).map(|c| c.cmd_id).collect();
        let at = self.now();
        self.finished.extend(cmd_ids.iter().map(|id| CommandResult {
            cmd_id: id.clone(),
            ok: false,
            at,
            started: None,
            error: Some("bad_command: interrupted by the user".into()),
            observed: None,
        }));
        let nack = InputNack {
            scope,
            cmd_ids,
            released,
        };
        self.send(ev::INPUT_NACK, &nack)?;
        self.send_results()?;
        Ok(d)
    }

    /// `client.state` with the pointer and held keys. `frontmost` is the
    /// frontmost app instance; only the target's name is ever sent.
    pub fn send_state(
        &mut self,
        held: Vec<String>,
        pointer: Point,
        frontmost: Option<TargetBinding>,
    ) -> Result<(), String> {
        let state = ClientState {
            held,
            frontmost_app: privacy::frontmost_for_wire(frontmost, &self.cfg.scope),
            pointer,
            drive_consent: (self.cfg.mode == Mode::Drive).then_some(self.cfg.drive_consent),
            ax_focus: None,
        };
        self.send(ev::CLIENT_STATE, &state)
    }
}

/// Exit, an error or a panic: never leave a key or button down.
impl<T: Transport> Drop for Client<T> {
    fn drop(&mut self) {
        let _ = self.release_input();
    }
}
