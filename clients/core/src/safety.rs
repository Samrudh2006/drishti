//! Client-side safety: Esc twice stops everything, user input interrupts the
//! agent, the session mode gates every command, and confirmations default to
//! deny. Mirrors `KillSwitch` and `InputArbiter` in the Swift client.

use std::fmt;

use crate::protocol::Mode;

/// Tag put on every input event the agent posts, so the monitor can tell agent
/// input from the user's. Same value as the Python core and the Swift client.
pub const EVENT_TAG: i64 = 0x05C7_D1FE;

#[derive(Debug, Clone, Default)]
pub struct KillSwitch {
    window_s: f64,
    last_escape: Option<f64>,
    reason: Option<String>,
}

impl KillSwitch {
    pub fn new() -> Self {
        KillSwitch {
            window_s: 1.0,
            last_escape: None,
            reason: None,
        }
    }
    pub fn stopped(&self) -> bool {
        self.reason.is_some()
    }
    pub fn reason(&self) -> Option<&str> {
        self.reason.as_deref()
    }
    /// Returns true when this Esc is the second within the window.
    pub fn on_escape(&mut self, t: f64) -> bool {
        if let Some(last) = self.last_escape
            && t - last >= 0.0
            && t - last <= self.window_s
        {
            self.trigger("Esc pressed twice");
            self.last_escape = None;
            return true;
        }
        self.last_escape = Some(t);
        false
    }
    pub fn trigger(&mut self, why: &str) {
        if self.reason.is_none() {
            self.reason = Some(why.to_string());
        }
    }
    pub fn reset(&mut self) {
        self.reason = None;
        self.last_escape = None;
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum UserEventKind {
    KeyDown { escape: bool },
    KeyUp,
    MouseDown,
    MouseUp,
    MouseMove,
    Scroll,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct UserEvent {
    pub kind: UserEventKind,
    /// The tag the OS reports for the event (`EVENT_TAG` for agent input).
    pub tag: i64,
    pub t: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Decision {
    Ignore,
    /// The user took over: NACK pending commands, release held input.
    Interrupt,
    /// Esc twice: stop everything, end Live, release everything.
    KillAll,
}

#[derive(Debug, Clone, Default)]
pub struct InputArbiter {
    pub kill: KillSwitch,
    moves: Vec<f64>,
}

impl InputArbiter {
    pub fn new() -> Self {
        InputArbiter {
            kill: KillSwitch::new(),
            moves: Vec::new(),
        }
    }
    pub fn observe(&mut self, e: UserEvent, agent_busy: bool) -> Decision {
        if e.tag == EVENT_TAG {
            return Decision::Ignore;
        }
        if let UserEventKind::KeyDown { escape: true } = e.kind {
            if self.kill.on_escape(e.t) {
                return Decision::KillAll;
            }
            return if agent_busy {
                Decision::Interrupt
            } else {
                Decision::Ignore
            };
        }
        if !agent_busy {
            return Decision::Ignore;
        }
        match e.kind {
            UserEventKind::KeyDown { .. } | UserEventKind::MouseDown | UserEventKind::Scroll => Decision::Interrupt,
            UserEventKind::MouseMove => {
                self.moves.retain(|t| e.t - t <= 0.25);
                self.moves.push(e.t);
                if self.moves.len() >= 3 {
                    Decision::Interrupt
                } else {
                    Decision::Ignore
                }
            }
            UserEventKind::KeyUp | UserEventKind::MouseUp => Decision::Ignore,
        }
    }
}

/// What a client without UI answers to `confirm.request`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum ConfirmPolicy {
    #[default]
    Deny,
    Approve,
}

/// Why a command may not run: two halves that must not drift apart.
///
/// The code is what the brain's closed set knows and what the wire carries;
/// the sentence is what a person reading the log needs. Keeping them in one
/// value is the point: before, the reason existed only as text glued together
/// at each refusal site, so a refusal could carry a code and no reason - which
/// is what `no_target_app` used to be - and nothing could tell.
///
/// `Display` is the wire string and nothing else, so the brain sees exactly
/// what it saw before this type existed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Refusal {
    code: &'static str,
    why: String,
}

impl Refusal {
    /// A refusal with a reason a person can read.
    pub fn new(code: &'static str, why: impl Into<String>) -> Self {
        Refusal {
            code,
            why: why.into(),
        }
    }
    /// A refusal whose whole answer is the brain's own code, for the cases
    /// where the code already says what happened and a sentence would be
    /// invented rather than known.
    pub fn bare(code: &'static str) -> Self {
        Refusal {
            code,
            why: String::new(),
        }
    }
    pub fn code(&self) -> &'static str {
        self.code
    }
    /// The reason, or `""` for a bare refusal.
    pub fn why(&self) -> &str {
        &self.why
    }
    pub fn is_bare(&self) -> bool {
        self.why.is_empty()
    }
}

impl fmt::Display for Refusal {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.is_bare() {
            f.write_str(self.code)
        } else {
            write!(f, "{}: {}", self.code, self.why)
        }
    }
}

/// One gate: what it refuses, and why. A gate returns a refusal or nothing.
type Gate = fn(Mode, Option<Mode>, bool, bool) -> Option<Refusal>;

fn mode_mismatch(session: Mode, cmd: Option<Mode>, _consent: bool, _bound: bool) -> Option<Refusal> {
    let m = cmd?;
    (m != session).then(|| {
        Refusal::new(
            "bad_command",
            format!("mode {} in a {} session", m.as_str(), session.as_str()),
        )
    })
}

fn guide_never_acts(session: Mode, _cmd: Option<Mode>, _consent: bool, _bound: bool) -> Option<Refusal> {
    // Defense in depth: the brain never sends acting lines in guide, and the
    // client refuses them anyway (like the Swift Executor).
    (session == Mode::Guide).then(|| Refusal::new("bad_command", "guide mode never acts"))
}

fn background_needs_target(session: Mode, _cmd: Option<Mode>, _consent: bool, bound: bool) -> Option<Refusal> {
    (session == Mode::Background && !bound).then(|| Refusal::bare("no_target_app"))
}

fn drive_needs_consent(session: Mode, _cmd: Option<Mode>, consent: bool, _bound: bool) -> Option<Refusal> {
    (session == Mode::Drive && !consent).then(|| Refusal::new("bad_command", "drive needs consent"))
}

/// The gates, in the order they are asked. The first refusal wins, so the
/// order is part of the answer: a wrong mode is reported before the mode's own
/// precondition, and both before anything reaches a backend.
///
/// Guide refuses everything that acts, so `guide_never_acts` sits before the
/// mode-specific gates: a guide session with no consent and no target must say
/// "guide never acts", not "drive needs consent".
pub const GATES: [Gate; 4] = [
    mode_mismatch,
    guide_never_acts,
    background_needs_target,
    drive_needs_consent,
];

/// May a command with `cmd_mode` run in a session in `session_mode`?
/// The refusal is the `bad_command`/`no_target_app` sent back.
pub fn check_mode(
    session_mode: Mode,
    cmd_mode: Option<Mode>,
    drive_consent: bool,
    bound: bool,
) -> Result<(), Refusal> {
    for gate in GATES {
        if let Some(refusal) = gate(session_mode, cmd_mode, drive_consent, bound) {
            return Err(refusal);
        }
    }
    // Dry-run and background (with a target) and drive (with consent) all
    // reach here; guide never does, because `guide_never_acts` refuses it.
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn key(escape: bool, t: f64) -> UserEvent {
        UserEvent {
            kind: UserEventKind::KeyDown { escape },
            tag: 0,
            t,
        }
    }

    #[test]
    fn escape_twice_within_a_second_kills() {
        let mut a = InputArbiter::new();
        assert_eq!(a.observe(key(true, 0.0), false), Decision::Ignore);
        assert_eq!(a.observe(key(true, 1.5), false), Decision::Ignore); // too slow: starts again
        assert_eq!(a.observe(key(true, 2.2), true), Decision::KillAll);
        assert!(a.kill.stopped());
    }

    #[test]
    fn agent_input_is_ignored_and_user_input_interrupts() {
        let mut a = InputArbiter::new();
        let ours = UserEvent {
            kind: UserEventKind::MouseDown,
            tag: EVENT_TAG,
            t: 0.0,
        };
        assert_eq!(a.observe(ours, true), Decision::Ignore);
        assert_eq!(
            a.observe(
                UserEvent {
                    kind: UserEventKind::MouseDown,
                    tag: 0,
                    t: 0.1
                },
                true
            ),
            Decision::Interrupt
        );
        assert_eq!(a.observe(key(false, 0.2), false), Decision::Ignore);
        let mv = |t| UserEvent {
            kind: UserEventKind::MouseMove,
            tag: 0,
            t,
        };
        assert_eq!(a.observe(mv(1.0), true), Decision::Ignore);
        assert_eq!(a.observe(mv(1.1), true), Decision::Ignore);
        assert_eq!(a.observe(mv(1.2), true), Decision::Interrupt);
    }

    /// The rule as it was written before the gates became a table: a ladder of
    /// ifs. It is the oracle, not the code - the table has to agree with it on
    /// every input, and the test below asks all of them.
    fn ladder(session: Mode, cmd: Option<Mode>, consent: bool, bound: bool) -> Result<(), String> {
        if let Some(m) = cmd
            && m != session
        {
            return Err(format!(
                "bad_command: mode {} in a {} session",
                m.as_str(),
                session.as_str()
            ));
        }
        match session {
            Mode::DryRun => Ok(()),
            Mode::Guide => Err("bad_command: guide mode never acts".into()),
            Mode::Background if !bound => Err("no_target_app".into()),
            Mode::Background => Ok(()),
            Mode::Drive if !consent => Err("bad_command: drive needs consent".into()),
            Mode::Drive => Ok(()),
        }
    }

    const MODES: [Mode; 4] = [Mode::DryRun, Mode::Background, Mode::Drive, Mode::Guide];
    const CMD_MODES: [Option<Mode>; 5] = [
        None,
        Some(Mode::DryRun),
        Some(Mode::Background),
        Some(Mode::Drive),
        Some(Mode::Guide),
    ];

    #[test]
    fn the_gates_agree_with_the_ladder_on_every_input() {
        let mut asked = 0;
        for session in MODES {
            for cmd in CMD_MODES {
                for consent in [false, true] {
                    for bound in [false, true] {
                        asked += 1;
                        let table = check_mode(session, cmd, consent, bound).map_err(|r| r.to_string());
                        assert_eq!(
                            table,
                            ladder(session, cmd, consent, bound),
                            "gate table and ladder disagree for session={} cmd={:?} consent={consent} bound={bound}",
                            session.as_str(),
                            cmd.map(Mode::as_str)
                        );
                    }
                }
            }
        }
        assert_eq!(asked, 80, "4 session modes x 5 command modes x consent x bound");
    }

    #[test]
    fn every_refusal_names_a_code_the_brain_knows_and_says_why() {
        use crate::protocol::error::{CLIENT_ERRORS, CODES};
        let known = |code: &str| {
            CODES.iter().any(|c| c.as_str() == code) || CLIENT_ERRORS.iter().any(|c| c.as_str() == code)
        };
        let mut refusals: Vec<Refusal> = Vec::new();
        for gate in GATES {
            for session in MODES {
                for cmd in CMD_MODES {
                    for consent in [false, true] {
                        for bound in [false, true] {
                            if let Some(r) = gate(session, cmd, consent, bound) {
                                refusals.push(r);
                            }
                        }
                    }
                }
            }
        }
        assert!(!refusals.is_empty(), "no gate refused anything; the loop is wrong");
        for r in &refusals {
            assert!(
                known(r.code()),
                "{} is not a code the protocol's closed set knows",
                r.code()
            );
            // Every refusal either says why, or is deliberately bare because
            // the brain's code is the whole answer.
            assert!(
                !r.why().is_empty() || r.code() == "no_target_app",
                "{} refuses without a reason",
                r.code()
            );
            assert!(r.to_string().starts_with(r.code()));
        }
        // The four gates each refuse something, and they are the four reasons
        // this client has: a wrong mode, guide acting, background with no
        // window, drive with no consent.
        let reasons: std::collections::BTreeSet<String> = refusals.iter().map(|r| r.to_string()).collect();
        assert_eq!(
            reasons,
            [
                "bad_command: drive needs consent",
                "bad_command: guide mode never acts",
                "bad_command: mode background in a dry-run session",
                "bad_command: mode background in a drive session",
                "bad_command: mode background in a guide session",
                "bad_command: mode drive in a background session",
                "bad_command: mode drive in a dry-run session",
                "bad_command: mode drive in a guide session",
                "bad_command: mode dry-run in a background session",
                "bad_command: mode dry-run in a drive session",
                "bad_command: mode dry-run in a guide session",
                "bad_command: mode guide in a background session",
                "bad_command: mode guide in a drive session",
                "bad_command: mode guide in a dry-run session",
                "no_target_app",
            ]
            .into_iter()
            .map(String::from)
            .collect()
        );
    }

    #[test]
    fn a_refusal_shows_its_code_and_its_reason_apart() {
        let r = Refusal::new("bad_command", "guide mode never acts");
        assert_eq!(r.code(), "bad_command");
        assert_eq!(r.why(), "guide mode never acts");
        assert_eq!(r.to_string(), "bad_command: guide mode never acts");
        // A bare refusal is the code alone on the wire, and says so.
        let bare = Refusal::bare("no_target_app");
        assert!(bare.is_bare());
        assert_eq!(bare.why(), "");
        assert_eq!(bare.to_string(), "no_target_app");
    }

    #[test]
    fn modes_gate_commands() {
        assert!(check_mode(Mode::DryRun, Some(Mode::DryRun), false, false).is_ok());
        assert!(check_mode(Mode::DryRun, Some(Mode::Drive), true, true).is_err());
        assert_eq!(
            check_mode(Mode::Background, None, false, false),
            Err(Refusal::bare("no_target_app"))
        );
        assert!(check_mode(Mode::Drive, None, false, true).is_err());
        assert!(check_mode(Mode::Drive, None, true, false).is_ok());
        assert!(
            check_mode(Mode::Guide, None, true, true).is_err(),
            "guide never acts, even bound and consented"
        );
        assert!(check_mode(Mode::Guide, Some(Mode::Guide), true, true).is_err());
        assert_eq!(ConfirmPolicy::default(), ConfirmPolicy::Deny);
    }
}
