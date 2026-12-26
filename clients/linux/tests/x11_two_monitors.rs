//! Two monitors with different origins, on a real X server.
//!
//! The fault this guards against is an origin assumed to be (0, 0): with two
//! displays, a capture of the second one that used the screen's origin instead
//! of the display's would still produce a frame of the right size, full of the
//! right window's pixels, with everything shifted by the second monitor's
//! origin. It would look like a working capture.
//!
//! How the displays are made: RandR monitors defined through the protocol.
//! `xrandr --setmonitor` on this image accepts the geometry and then reports
//! only the automatic monitor, so the command line is not a way to set this up;
//! the protocol call is.
//!
//! What a person writing another multi-monitor harness will hit first: an
//! Xvfb screen with two monitors defined hands the client THREE displays, not
//! two. The server keeps its automatic monitor over the whole screen alongside
//! the two defined ones, so a test that takes `displays()[0]` and
//! `displays()[1]` as "the two monitors" is reading the automatic one and the
//! left monitor. Pick them by origin, and delete what you defined afterwards:
//! another test in the same run asking for display 1 will get whatever monitor
//! is first in the list.
//!
//! Runs under Xvfb (the same harness as the other X11 tests) and skips with a
//! reason when there is no DISPLAY.
#![cfg(target_os = "linux")]

use drishti_client_core::backend::Capture;
use drishti_client_core::privacy::CapturePlan;
use drishti_linux::x11::{X11, X11Capture};
use x11rb::connection::Connection;
use x11rb::protocol::randr::{ConnectionExt as _, MonitorInfo};
use x11rb::protocol::xproto::{Atom, ConnectionExt as _, CreateWindowAux, WindowClass};
use x11rb::wrapper::ConnectionExt as _;

const GREEN: [u8; 3] = [0, 255, 0];

/// Two monitors, deleted when this goes out of scope - including on a panic,
/// because leaving them behind changes the display list for every test that
/// runs after this one in the same X server.
struct Monitors {
    conn: x11rb::rust_connection::RustConnection,
    root: u32,
    atoms: Vec<Atom>,
}

impl Monitors {
    fn define(width: u16, height: u16) -> Option<(Monitors, i16)> {
        let (conn, _) = x11rb::connect(None).ok()?;
        let root = conn.setup().roots[0].root;
        let half = width / 2;
        let mut atoms = Vec::new();
        for (name, x) in [("freefall-left", 0i16), ("freefall-right", half as i16)] {
            let atom = conn.intern_atom(false, name.as_bytes()).ok()?.reply().ok()?.atom;
            let info = MonitorInfo {
                name: atom,
                primary: false,
                automatic: false,
                x,
                y: 0,
                width: half,
                height,
                width_in_millimeters: (half / 4) as u32,
                height_in_millimeters: (height / 4) as u32,
                outputs: Vec::new(),
            };
            conn.randr_set_monitor(root, info).ok()?;
            atoms.push(atom);
        }
        conn.sync().ok()?;
        Some((Monitors { conn, root, atoms }, half as i16))
    }
}

impl Drop for Monitors {
    fn drop(&mut self) {
        for atom in &self.atoms {
            let _ = self.conn.randr_delete_monitor(self.root, *atom);
        }
        let _ = self.conn.sync();
    }
}

fn pixel_at(canvas: &drishti_linux::pixels::Canvas, x: u32, y: u32) -> [u8; 3] {
    let i = (y as usize * canvas.width as usize + x as usize) * 3;
    [canvas.rgb[i], canvas.rgb[i + 1], canvas.rgb[i + 2]]
}

#[test]
fn a_window_on_the_second_monitor_is_placed_by_that_monitors_origin() {
    if std::env::var("DISPLAY").is_err() {
        eprintln!("skipped: no DISPLAY, so there is no X server to capture");
        return;
    }
    let Some((conn, _)) = x11rb::connect(None).ok() else {
        eprintln!("skipped: no DISPLAY");
        return;
    };
    let (width, height, depth) = {
        let root = &conn.setup().roots[0];
        (root.width_in_pixels, root.height_in_pixels, root.root_depth)
    };
    if width < 400 || height < 200 {
        eprintln!("skipped: a {width}x{height} screen is too small for two monitors");
        return;
    }
    let root = conn.setup().roots[0].root;
    let Some((_guard, half)) = Monitors::define(width, height) else {
        eprintln!("skipped: this X server would not define two monitors");
        return;
    };

    // A green window 100px inside the right-hand monitor.
    let win = conn.generate_id().unwrap();
    conn.create_window(
        depth,
        win,
        root,
        half + 100,
        100,
        200,
        120,
        0,
        WindowClass::INPUT_OUTPUT,
        0,
        &CreateWindowAux::new().background_pixel(0x00ff00),
    )
    .unwrap();
    conn.map_window(win).unwrap();
    conn.sync().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(150));

    let mut capture = X11Capture::new(X11::connect().expect("a second connection"), None).expect("capture");
    let displays = capture.displays();
    // Three, not two: the server's automatic full-screen monitor stays.
    let origins: Vec<_> = (1..=displays.len())
        .filter_map(|d| capture.display_bounds(d as u32).map(|b| (d as u32, b)))
        .collect();
    assert!(
        origins.iter().any(|(_, b)| b[0] == 0.0 && b[2] == half as f64),
        "a monitor at the screen's origin: {origins:?}"
    );
    assert!(
        origins.iter().any(|(_, b)| b[0] == half as f64 && b[2] == half as f64),
        "and one starting at {half}: {origins:?}"
    );

    let grab = |capture: &mut X11Capture, region: [f64; 4]| {
        let plan = CapturePlan {
            region,
            keep: None,
            windows: None,
            redact: Vec::new(),
    };
        capture
            .grab_canvas(1, &plan)
            .unwrap_or_else(|e| panic!("capture of {region:?}: {e}"))
            .0
    };

    // The second monitor's frame: the window is 100px in from that frame's edge.
    let right = origins
        .iter()
        .find(|(_, b)| b[0] == half as f64 && b[2] == half as f64)
        .map(|(_, b)| *b)
        .expect("the right-hand monitor");
    let frame = grab(&mut capture, right);
    assert_eq!((frame.width, frame.height), (half as u32, height as u32));
    assert_eq!(
        pixel_at(&frame, 150, 150),
        GREEN,
        "the window at {} in the second monitor's frame",
        half as i32 + 100 - half as i32
    );

    // The first monitor's frame: the same point is not the window, and the frame
    // is the left monitor's pixels rather than the whole screen's.
    let left = origins
        .iter()
        .find(|(_, b)| b[0] == 0.0 && b[2] == half as f64)
        .map(|(_, b)| *b)
        .expect("the left-hand monitor");
    let frame = grab(&mut capture, left);
    assert_eq!((frame.width, frame.height), (half as u32, height as u32));
    assert_eq!(
        pixel_at(&frame, 150, 150),
        [0, 0, 0],
        "the window is on the other monitor, so nothing is drawn here"
    );

    conn.destroy_window(win).unwrap();
    conn.sync().unwrap();
}
