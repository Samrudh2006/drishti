//! What a client may capture and read.
//!
//! Two capture scopes. Full screen is the default: the display the user picked.
//! Private mode binds the session to one app instance (pid plus process start
//! time) and fails closed: frames hold only that process's windows, a frame
//! from anything else or after the process is gone stops capture for good, and
//! no window means no frame (never a fallback to the full display).
//!
//! Accessibility reads are always limited to the bound target: element tables
//! never hold another process's elements, and secure (password) fields and
//! everything under them are never listed. The OS crates normalize roles
//! (UI Automation control types, AT-SPI roles) before calling in here.

use crate::protocol::DisplayInfo;

/// One app instance. A pid alone can be reused; the start time pins it.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct TargetBinding {
    pub pid: u32,
    /// OS process start time (Windows: creation FILETIME, Linux: /proc start ticks).
    pub start_time: u64,
}

#[derive(Debug, Clone, PartialEq)]
pub enum CaptureScope {
    FullScreen {
        display: u32,
    },
    Private {
        display: u32,
        binding: TargetBinding,
        name: String,
    },
}

impl CaptureScope {
    pub fn binding(&self) -> Option<TargetBinding> {
        match self {
            CaptureScope::Private { binding, .. } => Some(*binding),
            CaptureScope::FullScreen { .. } => None,
        }
    }
    pub fn display(&self) -> u32 {
        match self {
            CaptureScope::FullScreen { display } | CaptureScope::Private { display, .. } => *display,
        }
    }
}

/// A top-level window with the executable that owns it: what the client needs
/// to keep a password manager off a frame. The brain sends the names, the OS
/// reports the paths, and the comparison happens in [`is_vault_exe`].
#[derive(Debug, Clone, PartialEq)]
pub struct AppWindow {
    pub exe: String,
    pub rect: [f64; 4],
    pub owner: TargetBinding,
}

/// The comparable form of an executable name: the last path component, lower
/// case, without a `.exe` suffix, and without the spaces, hyphens and
/// underscores a package name may carry.
///
/// One list covers every platform that way. The same application is
/// `1Password.exe` on Windows, `1Password` on macOS and `proton-pass` on Linux,
/// and the brain should not have to keep three lists to say one thing.
fn comparable(path: &str) -> String {
    let leaf = path.rsplit(['\\', '/']).next().unwrap_or(path).to_lowercase();
    let stem = leaf.strip_suffix(".exe").unwrap_or(&leaf);
    stem.chars().filter(|c| !matches!(c, ' ' | '-' | '_')).collect()
}

/// Is this executable path one of the names the brain keeps off a frame?
///
/// On the last path component, in [`comparable`] form: the brain sends names
/// (`1Password.exe`), the OS reports full paths, and a file called
/// `bitwarden-notes.txt` is not Bitwarden.
pub fn is_vault_exe(path: &str, names: &[String]) -> bool {
    let leaf = comparable(path);
    !leaf.is_empty() && names.iter().any(|n| comparable(n) == leaf)
}

/// The parts of a frame that must be black before it leaves the client: every
/// window of one of `names` that is on `region`, clipped to it.
///
/// Full screen only. A Private-mode frame is composited from the bound app's
/// own windows and nothing else, so a password manager cannot be in it unless
/// the person bound the session to that app, which is a request to share the
/// app they chose. The scope decides which rule applies; this function is the
/// full-screen one.
pub fn vault_rects(windows: &[AppWindow], names: &[String], region: [f64; 4]) -> Vec<[f64; 4]> {
    if names.is_empty() {
        return Vec::new();
    }
    windows
        .iter()
        .filter(|w| is_vault_exe(&w.exe, names))
        .filter_map(|w| intersect(w.rect, region))
        .filter(|r| r[2] > 0.0 && r[3] > 0.0)
        .collect()
}

/// A top-level window as the OS lists it, rect in global points.
#[derive(Debug, Clone, PartialEq)]
pub struct WindowInfo {
    pub owner: TargetBinding,
    pub rect: [f64; 4],
    pub on_screen: bool,
}

#[derive(Debug, Clone, PartialEq)]
pub struct CapturePlan {
    /// Area captured, `[x, y, w, h]` in global points.
    pub region: [f64; 4],
    /// Private mode: everything outside these rects (global points) is blacked out.
    pub keep: Option<Vec<[f64; 4]>>,
    /// Private mode: number of the target's windows in the frame.
    pub windows: Option<u32>,
    /// Windows to black out of the frame before it is encoded (global points,
    /// clipped to `region`): the brain's vault list, applied in both scopes.
    /// Empty when the brain sent no list, the platform cannot name window
    /// executables, or no such window is on the display.
    pub redact: Vec<[f64; 4]>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Refusal {
    /// Private mode and the target has no on-screen window: capture nothing.
    NoTargetWindow,
}

pub const CROP_PADDING_PT: f64 = 8.0;

fn intersect(a: [f64; 4], b: [f64; 4]) -> Option<[f64; 4]> {
    let x1 = a[0].max(b[0]);
    let y1 = a[1].max(b[1]);
    let x2 = (a[0] + a[2]).min(b[0] + b[2]);
    let y2 = (a[1] + a[3]).min(b[1] + b[3]);
    (x2 > x1 && y2 > y1).then_some([x1, y1, x2 - x1, y2 - y1])
}

/// Windows lists windows topmost first. For the first visible window of
/// this app instance, pick the display showing the largest part of it.
/// On equal areas keep the earlier display (primary first).
pub(crate) fn private_display(binding: TargetBinding, displays: &[DisplayInfo], windows: &[WindowInfo]) -> Option<u32> {
    for window in windows.iter().filter(|w| w.owner == binding && w.on_screen) {
        let mut best = None;
        let mut area = 0.0;
        for d in displays {
            let [x, y] = d.origin;
            if let Some([_, _, w, h]) = intersect(window.rect, [x, y, d.width_pt, d.height_pt])
                && w * h > area
            {
                area = w * h;
                best = Some(d.id);
            }
        }
        if best.is_some() {
            return best;
        }
    }
    None
}

/// Decide what one frame may show.
pub fn plan_capture(
    scope: &CaptureScope,
    display_bounds: [f64; 4],
    windows: &[WindowInfo],
) -> Result<CapturePlan, Refusal> {
    let binding = match scope {
        CaptureScope::FullScreen { .. } => {
            return Ok(CapturePlan {
                region: display_bounds,
                keep: None,
                windows: None,
                redact: Vec::new(),
            });
        }
        CaptureScope::Private { binding, .. } => *binding,
    };
    let mine: Vec<[f64; 4]> = windows
        .iter()
        .filter(|w| w.owner == binding && w.on_screen && w.rect[2] > 0.0 && w.rect[3] > 0.0)
        .filter_map(|w| intersect(w.rect, display_bounds))
        .collect();
    if mine.is_empty() {
        return Err(Refusal::NoTargetWindow);
    }
    let (mut x1, mut y1, mut x2, mut y2) = (f64::MAX, f64::MAX, f64::MIN, f64::MIN);
    for r in &mine {
        x1 = x1.min(r[0]);
        y1 = y1.min(r[1]);
        x2 = x2.max(r[0] + r[2]);
        y2 = y2.max(r[1] + r[3]);
    }
    let p = CROP_PADDING_PT;
    let region = intersect([x1 - p, y1 - p, x2 - x1 + 2.0 * p, y2 - y1 + 2.0 * p], display_bounds)
        .ok_or(Refusal::NoTargetWindow)?;
    Ok(CapturePlan {
        redact: Vec::new(),
        region,
        windows: Some(mine.len() as u32),
        keep: Some(mine),
    })
}

/// What a probe can say about a process.
///
/// `Option<u64>` said two things at once and lost the rest: no start time
/// meant gone, exited, not allowed to look, or not askable on this platform,
/// and every caller read it as "not running". A process this client may not
/// open is still on screen, so the client said the app was closed while it was
/// running. Each case is named here, and `Unknown` exists so a platform that
/// cannot tell does not have to guess.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Liveness {
    /// Running, with the creation time that pins a pid to one instance.
    Running(u64),
    /// The process object exists and is signalled: it has exited.
    Exited,
    /// No process has this pid.
    Gone,
    /// The pid exists and this probe is not allowed to look at it.
    Denied,
    /// This platform cannot tell these apart, and says so.
    Unknown,
}

/// Answers whether a pid is still the same process.
pub trait ProcessProbe {
    fn start_time(&self, pid: u32) -> Option<u64>;
    /// What this probe can say about a process.
    ///
    /// The default is the floor, not a decision: it can report a running
    /// process because `start_time` proved one, and for everything else it
    /// says it cannot tell rather than reporting "not running".
    fn liveness(&self, pid: u32) -> Liveness {
        match self.start_time(pid) {
            Some(t) => Liveness::Running(t),
            None => Liveness::Unknown,
        }
    }
}

/// Checks every frame before it is sent. In Private mode the first frame from
/// another process, or any frame after the target exited or its pid was
/// reused, latches the guard: capture stops for the rest of the session.
#[derive(Debug, Clone)]
pub struct FrameGuard {
    binding: Option<TargetBinding>,
    tripped: Option<String>,
}

impl FrameGuard {
    pub fn new(scope: &CaptureScope) -> Self {
        FrameGuard::for_binding(scope.binding())
    }
    /// A guard for a binding alone, for a backend that binds a target without
    /// building a whole scope.
    pub fn for_binding(binding: Option<TargetBinding>) -> Self {
        FrameGuard {
            binding,
            tripped: None,
        }
    }
    pub fn tripped(&self) -> Option<&str> {
        self.tripped.as_deref()
    }
    /// `owner` is the process the capture backend says the frame came from.
    pub fn allow(&mut self, owner: Option<TargetBinding>, probe: &dyn ProcessProbe) -> bool {
        if self.tripped.is_some() {
            return false;
        }
        let Some(binding) = self.binding else { return true };
        // A frame is dropped in every case but a live, unchanged target, and
        // the reason says which case it was: "the process cannot be read" is
        // not "the target exited", and a person reading the log can tell.
        let why = if owner != Some(binding) {
            Some("frame not from the bound target")
        } else {
            match probe.liveness(binding.pid) {
                Liveness::Running(t) if t == binding.start_time => None,
                Liveness::Running(_) => Some("target exited or its pid was reused"),
                Liveness::Exited | Liveness::Gone => Some("target exited or its pid was reused"),
                Liveness::Denied => Some("the target's process cannot be read (denied)"),
                Liveness::Unknown => Some("the target's process cannot be read"),
            }
        };
        if let Some(why) = why {
            self.tripped = Some(why.to_string());
            return false;
        }
        true
    }
}

/// `client.state.frontmost_app`: the target's name when it is frontmost, else
/// None. Another app's name never leaves the client.
pub fn frontmost_for_wire(frontmost: Option<TargetBinding>, scope: &CaptureScope) -> Option<String> {
    match scope {
        CaptureScope::Private { binding, name, .. } if frontmost == Some(*binding) => Some(name.clone()),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const APP: TargetBinding = TargetBinding {
        pid: 42,
        start_time: 1000,
    };
    const OTHER: TargetBinding = TargetBinding { pid: 7, start_time: 5 };
    const REUSED: TargetBinding = TargetBinding {
        pid: 42,
        start_time: 2000,
    };

    fn private() -> CaptureScope {
        CaptureScope::Private {
            display: 1,
            binding: APP,
            name: "FixtureApp".into(),
        }
    }

    struct Probe(Option<u64>);
    impl ProcessProbe for Probe {
        fn start_time(&self, _pid: u32) -> Option<u64> {
            self.0
        }
    }

    /// A probe that answers whatever it was told, for the cases a real
    /// platform only produces rarely.
    struct Says(Liveness);
    impl ProcessProbe for Says {
        fn start_time(&self, _pid: u32) -> Option<u64> {
            match self.0 {
                Liveness::Running(t) => Some(t),
                _ => None,
            }
        }
        fn liveness(&self, _pid: u32) -> Liveness {
            self.0
        }
    }

    /// Every answer the probe can give drops a frame it cannot vouch for, and
    /// the reason says which answer it was: "cannot be read" is not "exited".
    #[test]
    fn a_frame_is_dropped_with_the_reason_the_probe_actually_gave() {
        let binding = TargetBinding { pid: 42, start_time: 7 };
        let scope = CaptureScope::Private {
            display: 1,
            binding,
            name: "notepad".into(),
        };
        let case = |l: Liveness| {
            let mut g = FrameGuard::new(&scope);
            let allowed = g.allow(Some(binding), &Says(l));
            (allowed, g.tripped().map(str::to_string))
        };
        assert_eq!(case(Liveness::Running(7)), (true, None), "the same instance");
        assert_eq!(
            case(Liveness::Running(8)).1.as_deref(),
            Some("target exited or its pid was reused"),
            "a reused pid"
        );
        assert_eq!(
            case(Liveness::Exited).1.as_deref(),
            Some("target exited or its pid was reused")
        );
        assert_eq!(
            case(Liveness::Gone).1.as_deref(),
            Some("target exited or its pid was reused")
        );
        // The case that used to be reported as an exit: the process is there
        // and this client may not look at it.
        assert_eq!(
            case(Liveness::Denied).1.as_deref(),
            Some("the target's process cannot be read (denied)")
        );
        assert_eq!(
            case(Liveness::Unknown).1.as_deref(),
            Some("the target's process cannot be read")
        );
        // A frame from another process is still its own reason.
        let mut g = FrameGuard::new(&scope);
        assert!(!g.allow(Some(TargetBinding { pid: 9, start_time: 1 }), &Says(Liveness::Running(7))));
        assert_eq!(g.tripped(), Some("frame not from the bound target"));
    }

    /// The trait's default is the floor: a platform that only knows start
    /// times reports a running process and says it cannot tell otherwise,
    /// rather than calling an unreadable process gone.
    #[test]
    fn a_probe_that_only_knows_start_times_says_it_cannot_tell() {
        struct Only(Option<u64>);
        impl ProcessProbe for Only {
            fn start_time(&self, _pid: u32) -> Option<u64> {
                self.0
            }
        }
        assert_eq!(Only(Some(5)).liveness(1), Liveness::Running(5));
        assert_eq!(Only(None).liveness(1), Liveness::Unknown);
    }

    #[test]
    fn full_screen_is_the_default_scope_and_captures_the_display() {
        let plan = plan_capture(
            &CaptureScope::FullScreen { display: 1 },
            [0.0, 0.0, 1920.0, 1080.0],
            &[],
        )
        .unwrap();
        assert_eq!(
            plan,
            CapturePlan {
                region: [0.0, 0.0, 1920.0, 1080.0],
                keep: None,
                windows: None,
                redact: Vec::new(),
            }
        );
    }

    #[test]
    fn private_display_follows_the_top_window_of_the_bound_instance() {
        let display = |id, origin| DisplayInfo {
            id,
            origin,
            width_pt: 1280.0,
            height_pt: 800.0,
            scale: 1.0,
        };
        let displays = [display(1, [0.0, 0.0]), display(7, [-1280.0, -200.0])];
        let win = |owner, rect, on_screen| WindowInfo { owner, rect, on_screen };
        let primary = [50.0, 50.0, 800.0, 500.0];
        let windows = [
            win(OTHER, primary, true),
            win(REUSED, primary, true),
            win(APP, primary, false),
            win(APP, [10.0, -150.0, 100.0, 50.0], true), // gap between displays
            win(APP, [-320.0, 50.0, 400.0, 200.0], true),
            win(APP, primary, true),
        ];
        assert_eq!(private_display(APP, &displays, &windows), Some(7));
        assert_eq!(private_display(APP, &displays, &windows[..4]), None);
        let tie = win(APP, [-100.0, 10.0, 200.0, 50.0], true);
        assert_eq!(private_display(APP, &displays, &[tie]), Some(1));
    }

    #[test]
    fn private_mode_crops_to_the_target_and_fails_closed() {
        let win = |owner, rect, on_screen| WindowInfo { owner, rect, on_screen };
        let windows = [
            win(APP, [100.0, 100.0, 400.0, 300.0], true),
            win(APP, [600.0, 120.0, 100.0, 100.0], true),
            win(OTHER, [0.0, 0.0, 1920.0, 1080.0], true),
            win(REUSED, [50.0, 50.0, 10.0, 10.0], true),
            win(APP, [900.0, 900.0, 50.0, 50.0], false),
        ];
        let plan = plan_capture(&private(), [0.0, 0.0, 1920.0, 1080.0], &windows).unwrap();
        assert_eq!(plan.region, [92.0, 92.0, 616.0, 316.0]);
        assert_eq!(plan.windows, Some(2));
        assert_eq!(plan.keep.unwrap().len(), 2);
        // Only other apps' windows, or the target minimized: nothing at all.
        assert_eq!(
            plan_capture(&private(), [0.0, 0.0, 1920.0, 1080.0], &windows[2..]),
            Err(Refusal::NoTargetWindow)
        );
    }

    #[test]
    fn frame_guard_latches_on_a_foreign_frame_or_pid_reuse() {
        let alive = Probe(Some(1000));
        let mut g = FrameGuard::new(&private());
        assert!(g.allow(Some(APP), &alive));
        assert!(!g.allow(Some(OTHER), &alive));
        assert!(!g.allow(Some(APP), &alive), "stays stopped for good");
        let mut g = FrameGuard::new(&private());
        assert!(!g.allow(Some(APP), &Probe(Some(2000))), "pid reused");
        let mut g = FrameGuard::new(&private());
        assert!(!g.allow(None, &alive), "unknown owner");
        let mut g = FrameGuard::new(&CaptureScope::FullScreen { display: 1 });
        assert!(g.allow(None, &Probe(None)));
    }

    fn app(exe: &str, rect: [f64; 4]) -> AppWindow {
        AppWindow {
            exe: exe.to_string(),
            rect,
            owner: OTHER,
        }
    }

    #[test]
    fn the_vault_list_matches_an_executable_name_not_a_substring() {
        let names = vec!["1Password.exe".to_string(), "KeePassXC.exe".to_string()];
        assert!(is_vault_exe("C:\\Program Files\\1Password\\1Password.exe", &names));
        assert!(is_vault_exe("1password.EXE", &names), "case is not a difference");
        assert!(!is_vault_exe("C:\\Users\\me\\bitwarden-notes.txt", &names));
        assert!(!is_vault_exe("C:\\Program Files\\1Password\\helper.exe", &names));
        assert!(!is_vault_exe("C:\\Tools\\KeePassXC.exe", &[]), "no list, no match");
        assert!(!is_vault_exe("", &names), "an empty path names nothing");
    }

    #[test]
    fn one_list_covers_the_name_the_same_app_has_on_each_platform() {
        // The brain sends the Windows names; the same application is
        // `1Password` on macOS and `proton-pass` on Linux.
        let names = vec!["1Password.exe".to_string(), "Proton Pass.exe".to_string()];
        assert!(is_vault_exe("/opt/1Password/1Password", &names));
        assert!(is_vault_exe("/usr/lib/proton-pass/proton-pass", &names));
        assert!(is_vault_exe("/app/bin/proton_pass", &names), "an underscore is the same word");
        // And a different application whose name only starts the same way is not.
        assert!(!is_vault_exe("/usr/bin/1password-helper", &names));
        assert!(!is_vault_exe("/usr/bin/proton-pass-cli", &names));
    }

    #[test]
    fn a_vault_window_on_the_display_is_the_rect_to_black_out() {
        let names = vec!["1Password.exe".to_string()];
        let region = [0.0, 0.0, 1920.0, 1080.0];
        let windows = [
            app("C:\\Windows\\explorer.exe", [0.0, 0.0, 1920.0, 1080.0]),
            app("C:\\Program Files\\1Password\\1Password.exe", [100.0, 100.0, 800.0, 600.0]),
        ];
        assert_eq!(vault_rects(&windows, &names, region), vec![[100.0, 100.0, 800.0, 600.0]]);
        // A window hanging off the display blacks out the part on it, and one
        // entirely off it blacks out nothing.
        let off = [app("1Password.exe", [1800.0, 1000.0, 400.0, 400.0])];
        assert_eq!(vault_rects(&off, &names, region), vec![[1800.0, 1000.0, 120.0, 80.0]]);
        let gone = [app("1Password.exe", [-900.0, 100.0, 400.0, 400.0])];
        assert_eq!(vault_rects(&gone, &names, region), Vec::<[f64; 4]>::new());
        // A second display's vault window is not in this display's frame.
        let other = [app("1Password.exe", [1920.0, 100.0, 400.0, 400.0])];
        assert_eq!(vault_rects(&other, &names, region), Vec::<[f64; 4]>::new());
    }
}
