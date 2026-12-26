//! Private mode on Linux refuses on the same conditions Windows does: a pid
//! that is no longer the process the capture was bound to ends the capture
//! rather than reading another app's windows.
//!
//! The processes here are real ones. A reused pid is staged by binding to a
//! live pid with the start time recorded before the reuse, which is exactly
//! what a stale binding looks like to a probe reading /proc: the probe and the
//! pid are real, only the record the capture was given is old.
#![cfg(target_os = "linux")]

use drishti_client_core::privacy::{CapturePlan, Liveness, ProcessProbe, TargetBinding};
use drishti_linux::proc::{start_time_from_stat, ProcProbe};
use drishti_linux::x11::{X11, X11Capture};

fn start_time_of(pid: u32) -> u64 {
    let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).expect("the pid's stat");
    start_time_from_stat(&stat).expect("a start time")
}

fn plan() -> CapturePlan {
    CapturePlan {
        region: [0.0, 0.0, 640.0, 480.0],
        keep: Some(vec![[0.0, 0.0, 640.0, 480.0]]),
        windows: Some(1),
        redact: Vec::new(),
    }
}

#[test]
fn a_pid_that_is_no_longer_the_same_process_is_refused() {
    if std::env::var("DISPLAY").is_err() {
        eprintln!("skipped: no DISPLAY, so there is no X server to capture");
        return;
    }
    let me = std::process::id();
    let mine = TargetBinding {
        pid: me,
        start_time: start_time_of(me),
    };
    // The same pid, bound to the start time it had before it was reused. A
    // probe reading /proc sees the real process, and it is not this one.
    let stale = TargetBinding {
        pid: me,
        start_time: mine.start_time + 1,
    };
    let x = X11::connect().expect("an X server on DISPLAY");

    let mut good = X11Capture::new(x, Some(mine)).expect("private mode on this server");
    let mut stale_capture = X11Capture::new(X11::connect().expect("a second connection"), Some(stale))
        .expect("private mode on this server");

    // The live binding is not refused by the guard. (This test owns no window,
    // so the capture itself has nothing to read - a different error, and one
    // that names pixels rather than the process.)
    match good.grab_canvas(1, &plan()) {
        Ok(_) => {}
        Err(e) => {
            // The guard passed and the capture ran: this test owns no window,
            // so what is left to fail is the pixels, not the process.
            eprintln!("the live binding got as far as: {e}");
            assert!(
                e.contains("no target pixels") || !e.contains("refused"),
                "a live target must not be refused by the guard: {e}"
            );
        }
    }

    let err = stale_capture.grab_canvas(1, &plan()).unwrap_err();
    assert!(err.contains("private mode refused"), "{err}");
    assert!(err.contains("pid was reused"), "the reason names the reuse: {err}");
    assert!(!err.contains("cannot be read"), "not the unknown-process wording: {err}");
}

#[test]
fn a_target_that_exited_before_the_capture_is_refused() {
    if std::env::var("DISPLAY").is_err() {
        eprintln!("skipped: no DISPLAY, so there is no X server to capture");
        return;
    }
    let mut child = std::process::Command::new("sleep").arg("0.2").spawn().expect("spawn sleep");
    let pid = child.id();
    let binding = TargetBinding {
        pid,
        start_time: start_time_of(pid),
    };
    // Exited and not yet reaped: /proc still has the entry, and a probe that
    // only read the start time would call this process live. Polled with a
    // deadline rather than slept for a fixed time.
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(10);
    while ProcProbe.liveness(pid) != Liveness::Exited {
        assert!(std::time::Instant::now() < deadline, "the child never exited");
        std::thread::sleep(std::time::Duration::from_millis(10));
    }

    let mut capture = X11Capture::new(X11::connect().expect("a connection"), Some(binding))
        .expect("private mode on this server");
    let err = capture.grab_canvas(1, &plan()).unwrap_err();
    assert!(err.contains("private mode refused"), "{err}");
    assert!(err.contains("target exited"), "{err}");
    let _ = child.wait();
}

#[test]
fn one_refusal_ends_private_capture() {
    if std::env::var("DISPLAY").is_err() {
        eprintln!("skipped: no DISPLAY, so there is no X server to capture");
        return;
    }
    let me = std::process::id();
    let stale = TargetBinding {
        pid: me,
        start_time: start_time_of(me) + 1,
    };
    let mut capture = X11Capture::new(X11::connect().expect("a connection"), Some(stale))
        .expect("private mode on this server");
    let first = capture.grab_canvas(1, &plan()).unwrap_err();
    let second = capture.grab_canvas(1, &plan()).unwrap_err();
    assert!(first.contains("refused"), "{first}");
    assert_eq!(first, second, "the guard latches: the same refusal, not a retry");
}
