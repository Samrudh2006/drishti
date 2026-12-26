//! The OS seams. Each client implements these for its platform; `fakes`
//! implements them for tests on any OS.

use crate::effect::Observed;
use crate::plan::PlannedEvent;
use crate::privacy::{AppWindow, CapturePlan, ProcessProbe, TargetBinding, WindowInfo};
use crate::tree::Node;
use crate::protocol::{AxElement, DisplayInfo, Mode};

/// What a frame's pixels are, which is not the same question as which process
/// they came from.
///
/// A compositing capture can read a window that the screen does not show: one
/// behind another window, one on a desktop nobody is looking at, one minimised.
/// That is more capability than a screenshot has, so the frame says which it is
/// and the caller can tell. A frame labelled `WindowContents` is not evidence
/// about what the person can see.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Seen {
    /// What is on the screen right now: a window in front hides the target.
    AsSeen,
    /// What the window itself contains, whether or not the screen shows it.
    WindowContents,
}

/// One encoded frame.
#[derive(Debug, Clone)]
pub struct Frame {
    pub jpeg: Vec<u8>,
    pub width: u32,
    pub height: u32,
    /// The process the pixels came from: Some(binding) for a Private-mode
    /// frame built only from that process's windows, None for full screen.
    pub owner: Option<TargetBinding>,
    /// What the pixels are: the screen, or the window's own contents.
    pub seen: Seen,
}

pub trait Capture {
    fn displays(&self) -> Vec<DisplayInfo>;
    /// `[x, y, w, h]` of a display in global points.
    fn display_bounds(&self, display: u32) -> Option<[f64; 4]>;
    /// Top-level windows with their owning process (for Private mode).
    fn windows(&self) -> Vec<WindowInfo>;
    /// Top-level windows with the executable that owns them, for the blackout
    /// the brain's vault list asks for. Empty where the platform cannot name
    /// the owning executable: the Linux backend cannot today, so its frames
    /// carry no blackout and the brain says so rather than pretending.
    fn app_windows(&self) -> Vec<AppWindow> {
        Vec::new()
    }
    /// Whether `app_windows` answers at all. The session advertises
    /// `vault.redact` only for a backend that says yes, so the brain never sends
    /// a list a client cannot apply.
    fn names_window_executables(&self) -> bool {
        false
    }
    /// Capture what `plan` allows: its region, masked to `plan.keep` when set.
    /// Windows: Windows.Graphics.Capture (per window in Private mode).
    /// Linux: X11 per-window capture, or the ScreenCast portal on Wayland.
    fn grab(&mut self, display: u32, plan: &CapturePlan) -> Result<Frame, String>;
}

#[derive(Debug, Clone, PartialEq)]
pub enum AxAction {
    Press,
    Focus,
    Insert(String),
}

pub trait Accessibility {
    /// The bound target's accessibility tree, rects in pixels of the frame
    /// that shows `region` at `frame` size. Reads only that process.
    /// Windows: UI Automation. Linux: AT-SPI.
    fn tree(&mut self, target: TargetBinding, region: [f64; 4], frame: [u32; 2]) -> Result<Vec<Node>, String>;
    /// A reading of one element, for the before/after comparison that decides
    /// whether an element line's effect was seen: its value where the client can
    /// read one, its name otherwise. `None` means this backend cannot read the
    /// element, which is counted as unobservable and never as an effect.
    ///
    /// The element comes from the table this client built, which never lists a
    /// password field or anything under one, so a read here cannot land on one.
    fn observe(&mut self, _target: TargetBinding, _element: &AxElement) -> Option<Observed> {
        None
    }
    /// Act on an element without the pointer (invoke, focus, set value).
    /// Returns the `observed.via` value: ax-press, ax-focus, ax-insert, ax-value.
    fn act(&mut self, target: TargetBinding, element: &AxElement, action: &AxAction) -> Result<&'static str, String>;
}

pub trait Input {
    /// `input_backend` in session.create.
    fn name(&self) -> &'static str;
    /// Post events. Background mode delivers to `target` only (no pointer
    /// takeover); drive mode posts system input. Returns `observed.via`.
    fn post(
        &mut self,
        events: &[PlannedEvent],
        mode: Mode,
        target: Option<TargetBinding>,
    ) -> Result<&'static str, String>;
    /// A cheap reading of the target, for the before/after comparison that
    /// decides whether a line's effect was seen (`effect::compare`). `None`
    /// means this backend cannot see the target, which is counted as
    /// unobservable and never as an effect.
    fn observe(&mut self, _target: Option<TargetBinding>) -> Option<Observed> {
        None
    }
    /// The window this backend's last post resolved to, for the result: an
    /// action that acts where the pointer is has to say which window that was,
    /// or it is a guess with a receipt. `None` when the backend does not name
    /// one.
    fn resolved_window(&self) -> Option<String> {
        None
    }
    /// Keys and buttons the agent holds down now (`plan::Held::names`). A
    /// backend that posts system input tracks them, leaves them out of its
    /// "user holds a modifier" check, and lets go of them in `release_all`.
    fn held(&self) -> Vec<String> {
        Vec::new()
    }
    /// Let go of everything the agent holds; returns what was released. The
    /// session calls it on Esc twice, user takeover, a failed post, `release
    /// all` and exit. A backend whose post fails part way through also
    /// releases before returning the error.
    fn release_all(&mut self) -> Result<Vec<String>, String> {
        Ok(Vec::new())
    }
    /// Let go as a stop does (Esc twice, takeover, a failed post, exit): a
    /// held mouse button first goes back to where it went down
    /// (`Held::let_go_events`), so the control it was dragged onto does not
    /// fire. Backends that hold a button override it.
    fn let_go(&mut self) -> Result<Vec<String>, String> {
        self.release_all()
    }
}

/// Every OS seam a client needs, boxed so the session is OS-neutral.
pub struct Backends {
    pub capture: Box<dyn Capture>,
    pub ax: Box<dyn Accessibility>,
    pub input: Box<dyn Input>,
    pub probe: Box<dyn ProcessProbe>,
}
