//! Wayland backends over xdg-desktop-portal (Linux only): ScreenCast capture
//! (frames from PipeWire), RemoteDesktop input for drive mode, and the
//! GlobalShortcuts stop shortcut.
//!
//! Never run on real Linux by its author: cross-checked from macOS. Needs a
//! portal backend (GNOME, KDE, wlroots, Hyprland) and, for frames, the
//! `pipewire` feature.

use std::collections::HashMap;
use std::rc::Rc;
use std::sync::mpsc::Sender;
use std::time::Duration;

use freefall_client_core::backend::{Capture, Frame, Input};
use freefall_client_core::plan::PlannedEvent;
use freefall_client_core::privacy::{CapturePlan, TargetBinding, WindowInfo};
use freefall_client_core::protocol::{DisplayInfo, Mode};
// `Stream` is also the name of the portal's stream type, so the trait comes in
// anonymously: it is here for `poll_next` on the signal streams.
use futures_core::stream::Stream as _;
use zbus::proxy::CacheProperties;
use zbus::{Connection, DynamicType, ObjectPath, OwnedFd, OwnedObjectPath, OwnedVariant, Variant};

use crate::input::{self, Op};
use crate::keysyms;
use crate::monitor;
use crate::pixels::{self, Canvas, PixelFormat};
use crate::portal::{self, DESTINATION, OBJECT, Stream};

fn e<E: std::fmt::Display>(err: E) -> String {
    format!("portal: {err}")
}

type Options<'a> = HashMap<&'a str, Variant<'a>>;

/// One portal session on the session bus (closed when dropped).
pub struct Portal {
    conn: Connection,
    tokens: u32,
}

/// A portal method call itself (not the user's answer) must not hang.
const CALL_TIMEOUT: Duration = Duration::from_secs(10);
/// How long a Response may take: the user may be looking at a picker.
const RESPONSE_TIMEOUT: Duration = Duration::from_secs(120);

impl Portal {
    pub fn connect() -> Result<Portal, String> {
        // zbus 6 has no blocking API: the connection is built inside one
        // `block_on`, and the calls below drive it on this thread.
        let conn = zbus::block_on(
            zbus::connection::Builder::session()
                .method_timeout(CALL_TIMEOUT)
                .build(),
        )
        .map_err(e)?;
        Ok(Portal { conn, tokens: 0 })
    }

    fn token(&mut self) -> String {
        self.tokens += 1;
        format!("freefall_{}_{}", std::process::id(), self.tokens)
    }

    /// Call a portal method that answers through a Request object, and wait
    /// for its Response (the user may be looking at a dialog).
    fn request<B>(
        &self,
        iface: &str,
        method: &str,
        token: &str,
        body: &B,
    ) -> Result<HashMap<String, OwnedVariant>, String>
    where
        B: serde::Serialize + DynamicType,
    {
        let unique = self
            .conn
            .unique_name()
            .ok_or("no unique name on the session bus")?
            .to_string();
        let path = portal::request_path(&unique, token);
        // The wait is bounded by a thread that sleeps until the deadline, so
        // a portal that never answers can not hang the client and nothing
        // spins. The answer cancels the sleep.
        let (cancel, cancelled) = std::sync::mpsc::channel::<()>();
        let mut timer = Some(cancelled);
        let result = zbus::block_on(async {
            let proxy = zbus::proxy::Builder::<zbus::Proxy>::new(&self.conn)
                .destination(DESTINATION)
                .path(path)
                .interface("org.freedesktop.portal.Request")
                .cache_properties(CacheProperties::No)
                .build()
                .await
                .map_err(e)?;
            // Subscribe before the call so the Response can not be missed.
            let mut responses = proxy.receive_signal("Response").await.map_err(e)?;
            self.conn
                .call_method(Some(DESTINATION), OBJECT, Some(iface), method, body)
                .await
                .map_err(e)?;
            let deadline = std::time::Instant::now() + RESPONSE_TIMEOUT;
            let answered = std::future::poll_fn(|cx| {
                if let std::task::Poll::Ready(item) = std::pin::Pin::new(&mut responses).poll_next(cx) {
                    return std::task::Poll::Ready(item);
                }
                if let Some(cancelled) = timer.take() {
                    let waker = cx.waker().clone();
                    let _ = std::thread::Builder::new()
                        .name("freefall-portal-deadline".into())
                        .spawn(move || {
                            if cancelled.recv_timeout(RESPONSE_TIMEOUT).is_err() {
                                waker.wake();
                            }
                        });
                }
                if std::time::Instant::now() >= deadline {
                    return std::task::Poll::Ready(None);
                }
                std::task::Poll::Pending
            })
            .await;
            let msg = match answered {
                Some(msg) => msg,
                None if std::time::Instant::now() >= deadline => {
                    return Err(format!(
                        "the portal did not answer {method} within {} s",
                        RESPONSE_TIMEOUT.as_secs()
                    ));
                }
                None => return Err("the portal went away".into()),
            };
            let (code, results): (u32, HashMap<String, OwnedVariant>) = msg.body().deserialize().map_err(e)?;
            portal::response(code)?;
            Ok(results)
        });
        // The answer is in, or the wait is over: let the timer thread go.
        let _ = cancel.send(());
        result
    }

    fn session_handle(results: &HashMap<String, OwnedVariant>) -> Result<OwnedObjectPath, String> {
        let v = results.get("session_handle").ok_or("no session handle")?;
        let s: String = match &**v {
            Variant::Str(s) => s.to_string(),
            Variant::ObjectPath(p) => p.to_string(),
            _ => return Err("bad session handle".into()),
        };
        OwnedObjectPath::try_from(s).map_err(e)
    }

    fn create_session(&mut self, iface: &str) -> Result<OwnedObjectPath, String> {
        let token = self.token();
        let session_token = self.token();
        let mut o = Options::new();
        o.insert("handle_token", Variant::from(token.as_str()));
        o.insert("session_handle_token", Variant::from(session_token.as_str()));
        let r = self.request(iface, "CreateSession", &token, &(o,))?;
        Self::session_handle(&r)
    }

    /// Start a screencast (and, for drive mode, remote input in the same
    /// session). Shows the compositor's picker.
    pub fn start(mut self, private: bool, remote: bool) -> Result<PortalSession, String> {
        const SC: &str = "org.freedesktop.portal.ScreenCast";
        const RD: &str = "org.freedesktop.portal.RemoteDesktop";
        let session = self.create_session(if remote { RD } else { SC })?;
        let handle = ObjectPath::from(&session);
        if remote {
            let token = self.token();
            let mut o = Options::new();
            o.insert("handle_token", Variant::from(token.as_str()));
            o.insert("types", Variant::from(portal::DEVICE_KEYBOARD | portal::DEVICE_POINTER));
            self.request(RD, "SelectDevices", &token, &(&handle, o))?;
        }
        let token = self.token();
        let mut o = Options::new();
        o.insert("handle_token", Variant::from(token.as_str()));
        o.insert("types", Variant::from(portal::source_type(private)));
        o.insert("multiple", Variant::from(false));
        o.insert("cursor_mode", Variant::from(portal::CURSOR_EMBEDDED));
        if self.request(SC, "SelectSources", &token, &(&handle, o)).is_err() {
            // Some backends do not offer an embedded cursor: ask without it.
            let token = self.token();
            let mut o = Options::new();
            o.insert("handle_token", Variant::from(token.as_str()));
            o.insert("types", Variant::from(portal::source_type(private)));
            o.insert("multiple", Variant::from(false));
            self.request(SC, "SelectSources", &token, &(&handle, o))?;
        }
        let token = self.token();
        let mut o = Options::new();
        o.insert("handle_token", Variant::from(token.as_str()));
        let results = self.request(if remote { RD } else { SC }, "Start", &token, &(&handle, "", o))?;
        let streams = results.get("streams").map(|v| parse_streams(v)).unwrap_or_default();
        let stream = streams.into_iter().next().ok_or("the portal started no stream")?;
        if private && stream.source_type.is_some_and(|t| t != portal::SOURCE_WINDOW) {
            return Err("Private mode needs a window, and a whole screen was picked".into());
        }
        let fd: OwnedFd = zbus::block_on(async {
            self.conn
                .call_method(
                    Some(DESTINATION),
                    OBJECT,
                    Some(SC),
                    "OpenPipeWireRemote",
                    &(&handle, Options::new()),
                )
                .await
                .map_err(e)?
                .body()
                .deserialize()
                .map_err(e)
        })?;
        Ok(PortalSession {
            conn: self.conn,
            handle: session,
            stream,
            fd: Some(fd),
        })
    }
}

fn parse_streams(v: &Variant) -> Vec<Stream> {
    let v = if let Variant::Variant(inner) = v { &**inner } else { v };
    let Variant::Array(items) = v else { return Vec::new() };
    let mut out = Vec::new();
    for item in items.iter() {
        let item = if let Variant::Variant(inner) = item {
            &**inner
        } else {
            item
        };
        let Variant::Structure(s) = item else { continue };
        let (Some(Variant::U32(node)), Some(Variant::Dict(props))) = (s.fields().first(), s.fields().get(1)) else {
            continue;
        };
        let mut stream = Stream {
            node: *node,
            ..Default::default()
        };
        for (k, val) in props.iter() {
            let val = if let Variant::Variant(inner) = val {
                &**inner
            } else {
                val
            };
            let pair = |v: &Variant| match v {
                Variant::Structure(p) => match p.fields() {
                    [Variant::I32(a), Variant::I32(b)] => Some([*a, *b]),
                    _ => None,
                },
                _ => None,
            };
            match (k, val) {
                (Variant::Str(k), v) if k.as_str() == "position" => stream.position = pair(v),
                (Variant::Str(k), v) if k.as_str() == "size" => stream.size = pair(v),
                (Variant::Str(k), Variant::U32(t)) if k.as_str() == "source_type" => stream.source_type = Some(*t),
                _ => {}
            }
        }
        out.push(stream);
    }
    out
}

/// BindShortcuts results: `shortcuts` is `a(sa{sv})`; each id with its
/// `trigger_description` (empty when the compositor gives none).
fn parse_shortcuts(v: &Variant) -> Vec<(String, String)> {
    let v = if let Variant::Variant(inner) = v { &**inner } else { v };
    let Variant::Array(items) = v else { return Vec::new() };
    let mut out = Vec::new();
    for item in items.iter() {
        let item = if let Variant::Variant(inner) = item {
            &**inner
        } else {
            item
        };
        let Variant::Structure(s) = item else { continue };
        let (Some(Variant::Str(id)), Some(Variant::Dict(props))) = (s.fields().first(), s.fields().get(1)) else {
            continue;
        };
        let mut trigger = String::new();
        for (k, val) in props.iter() {
            let val = if let Variant::Variant(inner) = val {
                &**inner
            } else {
                val
            };
            if let (Variant::Str(k), Variant::Str(t)) = (k, val)
                && k.as_str() == "trigger_description"
            {
                trigger = t.to_string();
            }
        }
        out.push((id.to_string(), trigger));
    }
    out
}

/// A started screencast (and remote desktop) session.
pub struct PortalSession {
    conn: Connection,
    handle: OwnedObjectPath,
    pub stream: Stream,
    /// The PipeWire remote; taken by the frame source.
    pub fd: Option<OwnedFd>,
}

impl PortalSession {
    fn notify<B>(&self, method: &str, body: &B) -> Result<(), String>
    where
        B: serde::Serialize + zbus::zvariant::DynamicType,
    {
        zbus::block_on(async {
            self.conn
                .call_method(
                    Some(DESTINATION),
                    OBJECT,
                    Some("org.freedesktop.portal.RemoteDesktop"),
                    method,
                    body,
                )
                .await
                .map(|_| ())
                .map_err(e)
        })
    }
}

impl Drop for PortalSession {
    fn drop(&mut self) {
        let _ = zbus::block_on(self.conn.call_method(
            Some(DESTINATION),
            &self.handle,
            Some("org.freedesktop.portal.Session"),
            "Close",
            &(),
        ));
    }
}

// ------------------------------------------------------------------ frames

/// The newest frame PipeWire delivered.
#[derive(Debug, Clone)]
pub struct RawFrame {
    pub width: u32,
    pub height: u32,
    pub stride: usize,
    pub format: PixelFormat,
    pub data: Vec<u8>,
}

pub trait FrameSource {
    fn latest(&self) -> Option<RawFrame>;
}

/// Capture over a portal stream.
pub struct PortalCapture {
    session: Rc<PortalSession>,
    frames: Box<dyn FrameSource>,
    /// Private mode: the app instance the user picked the window for.
    target: Option<TargetBinding>,
}

impl PortalCapture {
    pub fn new(session: Rc<PortalSession>, frames: Box<dyn FrameSource>, target: Option<TargetBinding>) -> Self {
        PortalCapture {
            session,
            frames,
            target,
        }
    }

    fn frame_size(&self) -> Option<[u32; 2]> {
        self.frames.latest().map(|f| [f.width, f.height])
    }

    fn bounds(&self) -> Option<[f64; 4]> {
        let b = self.session.stream.bounds(self.frame_size())?;
        // A window stream is its own display: origin at 0,0.
        Some(if self.target.is_some() {
            [0.0, 0.0, b[2], b[3]]
        } else {
            b
        })
    }
}

impl Capture for PortalCapture {
    fn displays(&self) -> Vec<DisplayInfo> {
        let Some(b) = self.bounds() else { return Vec::new() };
        let scale = self.frame_size().map(|f| f[0] as f64 / b[2]).unwrap_or(1.0);
        vec![DisplayInfo {
            id: 1,
            width_pt: b[2],
            height_pt: b[3],
            scale,
            origin: [b[0], b[1]],
        }]
    }

    fn display_bounds(&self, display: u32) -> Option<[f64; 4]> {
        (display == 1).then(|| self.bounds()).flatten()
    }

    fn windows(&self) -> Vec<WindowInfo> {
        match self.target {
            Some(t) => portal::private_window(&self.session.stream, t, self.frame_size()),
            None => Vec::new(),
        }
    }

    fn grab(&mut self, _display: u32, plan: &CapturePlan) -> Result<Frame, String> {
        let f = self.frames.latest().ok_or("no frame from the compositor yet")?;
        let bounds = self.bounds().ok_or("unknown stream size")?;
        let rgb = pixels::to_rgb(&f.data, f.width, f.height, f.stride, f.format)?;
        let full = Canvas {
            width: f.width,
            height: f.height,
            rgb,
        };
        // The plan's region in buffer pixels (HiDPI buffers are larger than points).
        let region = [
            plan.region[0] - bounds[0],
            plan.region[1] - bounds[1],
            plan.region[2],
            plan.region[3],
        ];
        let r = pixels::to_canvas(region, [0.0, 0.0, bounds[2], bounds[3]], [f.width, f.height]);
        let mut canvas = Canvas::black(r[2].max(1) as u32, r[3].max(1) as u32);
        canvas.paste(&full.rgb, full.width, full.height, -r[0], -r[1], [0, 0, r[2], r[3]]);
        let owner = match (plan.keep.is_some(), self.target) {
            (false, _) => None,
            // The compositor streams only the picked window.
            (true, Some(t)) if self.session.stream.source_type == Some(portal::SOURCE_WINDOW) => Some(t),
            (true, _) => return Err("Private mode without a window stream".into()),
        };
        let canvas = canvas.fit_width(pixels::MAX_FRAME_WIDTH);
        Ok(Frame {
            jpeg: canvas.jpeg(pixels::JPEG_QUALITY)?,
            width: canvas.width,
            height: canvas.height,
            owner,
        })
    }
}

// ------------------------------------------------------------------ drive-mode input

/// RemoteDesktop portal input for drive mode (the user allowed it in the
/// compositor's dialog).
pub struct RemoteInput {
    session: Rc<PortalSession>,
}

impl RemoteInput {
    pub fn new(session: Rc<PortalSession>) -> Self {
        RemoteInput { session }
    }
}

impl Input for RemoteInput {
    fn name(&self) -> &'static str {
        "portal-remote-desktop"
    }

    fn post(
        &mut self,
        events: &[PlannedEvent],
        mode: Mode,
        target: Option<TargetBinding>,
    ) -> Result<&'static str, String> {
        if mode != Mode::Drive {
            return input::ElementsOnly.post(events, mode, target);
        }
        let s = &self.session;
        let handle = ObjectPath::from(&s.handle);
        let origin = s.stream.position.unwrap_or([0, 0]);
        for op in input::ops(events)? {
            match op {
                Op::Motion { x, y } => s.notify(
                    "NotifyPointerMotionAbsolute",
                    &(
                        &handle,
                        Options::new(),
                        s.stream.node,
                        x - origin[0] as f64,
                        y - origin[1] as f64,
                    ),
                )?,
                Op::Button { button, press } => s.notify(
                    "NotifyPointerButton",
                    &(&handle, Options::new(), keysyms::evdev_button(button), press as u32),
                )?,
                Op::Scroll { x_button, count } => {
                    let axis: u32 = if x_button >= 6 { 1 } else { 0 };
                    let steps = if x_button == 4 || x_button == 6 {
                        -(count as i32)
                    } else {
                        count as i32
                    };
                    s.notify("NotifyPointerAxisDiscrete", &(&handle, Options::new(), axis, steps))?
                }
                Op::Key { keysym, press } => s.notify(
                    "NotifyKeyboardKeysym",
                    &(&handle, Options::new(), keysym as i32, press as u32),
                )?,
                Op::Sleep { ms } => std::thread::sleep(std::time::Duration::from_millis(ms)),
            }
        }
        Ok("hid-events")
    }
}

// ------------------------------------------------------------------ stop shortcut

/// Bind the stop shortcut through the GlobalShortcuts portal and report its
/// activations from a thread. Fails when the portal backend lacks it.
pub fn start_shortcut_monitor(tx: Sender<monitor::Signal>) -> Result<(), String> {
    let (ready, bound) = std::sync::mpsc::channel::<Result<(), String>>();
    std::thread::Builder::new()
        .name("freefall-stop-shortcut".into())
        .spawn(move || watch_stop_shortcut(tx, &ready))
        .map_err(|err| format!("shortcut thread: {err}"))?;
    // Binding goes through the compositor's dialog, so the answer can take as
    // long as a portal Response does.
    match bound.recv_timeout(RESPONSE_TIMEOUT + CALL_TIMEOUT) {
        Ok(result) => result,
        Err(_) => Err("the compositor did not answer the stop shortcut request".into()),
    }
}

/// Everything the shortcut needs runs on the thread that owns the connection:
/// a zbus 6 connection does its work on the thread that built it, so the
/// session is created here instead of being handed over from the caller.
fn watch_stop_shortcut(tx: Sender<monitor::Signal>, ready: &std::sync::mpsc::Sender<Result<(), String>>) {
    const GS: &str = "org.freedesktop.portal.GlobalShortcuts";
    let (p, session) = match bind_stop_shortcut() {
        Ok(bound) => bound,
        Err(err) => {
            let _ = ready.send(Err(err));
            return;
        }
    };
    let _ = ready.send(Ok(()));
    zbus::block_on(async {
        let proxy = match zbus::proxy::Builder::<zbus::Proxy>::new(&p.conn)
            .destination(DESTINATION)
            .path(OBJECT)
            .interface(GS)
            .cache_properties(CacheProperties::No)
            .build()
            .await
        {
            Ok(proxy) => proxy,
            Err(_) => return,
        };
        let mut activated = match proxy.receive_signal("Activated").await {
            Ok(activated) => activated,
            Err(_) => return,
        };
        loop {
            let Some(msg) = std::future::poll_fn(|cx| std::pin::Pin::new(&mut activated).poll_next(cx)).await else {
                return;
            };
            let Ok((handle, id, _ts, _o)) = msg
                .body()
                .deserialize::<(OwnedObjectPath, String, u64, HashMap<String, OwnedVariant>)>()
            else {
                continue;
            };
            if handle != session {
                continue;
            }
            if let Some(ev) = monitor::shortcut_activated(&id)
                && tx.send(ev).is_err()
            {
                return;
            }
        }
    });
}

/// The bind half: the session, the shortcut, and the trigger the compositor
/// reports for it. The Portal comes back so the thread can keep it alive.
fn bind_stop_shortcut() -> Result<(Portal, OwnedObjectPath), String> {
    const GS: &str = "org.freedesktop.portal.GlobalShortcuts";
    let mut p = Portal::connect()?;
    let session = p.create_session(GS)?;
    let token = p.token();
    let mut o = Options::new();
    o.insert("handle_token", Variant::from(token.as_str()));
    let mut props: HashMap<&str, Variant> = HashMap::new();
    props.insert("description", Variant::from("Stop Freefall (everything it is doing)"));
    props.insert("preferred_trigger", Variant::from(monitor::STOP_SHORTCUT_TRIGGER));
    let shortcuts = vec![(monitor::STOP_SHORTCUT_ID, props)];
    let results = p.request(
        GS,
        "BindShortcuts",
        &token,
        &(ObjectPath::from(&session), shortcuts, "", o),
    )?;
    // Only a shortcut the compositor bound to real keys can stop the agent.
    let bound = results.get("shortcuts").map(|v| parse_shortcuts(v)).unwrap_or_default();
    monitor::bound_trigger(&bound)?;
    Ok((p, session))
}
