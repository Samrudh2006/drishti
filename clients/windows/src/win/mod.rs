//! The real Windows backends. Compiled on Windows only; every decision they
//! make lives in the OS-neutral modules next to this one, tested on any OS.

pub mod grab;
pub mod input;
pub mod monitor;
pub mod probe;
pub mod uia_glue;
pub mod wic;

use freefall_client_core::backend::Backends;
use freefall_client_core::privacy::TargetBinding;
use windows::Win32::UI::HiDpi::{DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, SetProcessDpiAwarenessContext};

use crate::winlist;

/// Once per process, on the thread that runs the session: per-monitor DPI
/// awareness, so every coordinate is a physical pixel.
///
/// The COM apartment is not entered here. It belongs to the objects that need
/// it: `uia_glue::WinAx` and `wic::Jpeg` each hold one for exactly the objects
/// they made, so the elements and the apartment they live in are created and
/// released on one thread and in that order. A process-wide `CoInitializeEx`
/// with no owner is what leaves COM objects alive past the apartment.
pub fn init() -> Result<(), String> {
    // SAFETY: a process-wide setting, called before any window or COM object.
    unsafe {
        // Fails when already set (by a manifest): fine either way.
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    }
    Ok(())
}

/// The app instance for `--private NAME`: the process of the topmost visible
/// window whose executable is NAME.exe.
pub fn find_target(name: &str) -> Result<TargetBinding, String> {
    winlist::find_target(&probe::windows(), name, &probe::image_path)
}

/// Capture, UI Automation, input and the process probe. `target` is the
/// bound instance in Private mode; None for full screen.
pub fn backends(target: Option<TargetBinding>) -> Result<Backends, String> {
    Ok(Backends {
        capture: Box::new(grab::WinCapture::new(target)?),
        ax: Box::new(uia_glue::WinAx::new()?),
        input: Box::new(input::WinInput::default()),
        probe: Box::new(probe::WinProbe),
    })
}
