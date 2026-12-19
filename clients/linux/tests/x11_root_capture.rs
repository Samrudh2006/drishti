//! The X11 rung on a real X server: a frame of the right size and the right
//! contents, and a black one refused.
//!
//! Runs under Xvfb (`scripts/e2e.sh` starts it) and skips with a reason when
//! there is no DISPLAY, because there is nothing to capture without one.
//! The colours asserted here are colours this test put on the screen through
//! the same connection, not values read back from the capture under test.
#![cfg(target_os = "linux")]

use std::io::Write;

use freefall_client_core::screen::{self, Image, Rung};
use freefall_linux::grab_x11::{RootCapture, ladder};
use x11rb::connection::Connection;
use x11rb::wrapper::ConnectionExt as _;
use x11rb::protocol::xproto::{ConnectionExt as _, CreateWindowAux, WindowClass};

const GREEN: u32 = 0x00ff00;
const RED: u32 = 0xff0000;

/// An 8-bit colour packed into the server's own visual, by its masks.
///
/// `background_pixel(0x00ff00)` is green on a depth-24 screen and cyan on a
/// depth-16 one, where that value is a packed RGB565 pixel. A test that
/// hard-codes the number therefore only passes at the depth ci happens to use,
/// and fails on a 16-bit box as if the capture were wrong.
fn pack(conn: &x11rb::rust_connection::RustConnection, rgb: u32) -> u32 {
    let root = &conn.setup().roots[0];
    let visual = root
        .allowed_depths
        .iter()
        .flat_map(|d| d.visuals.iter())
        .find(|v| v.visual_id == root.root_visual)
        .expect("the root visual");
    let field = |v: u32, mask: u32| {
        if mask == 0 {
            return 0;
        }
        let bits = (mask >> mask.trailing_zeros()).count_ones();
        let max = (1u32 << bits) - 1;
        (((v & 0xff) * max + 127) / 255) << mask.trailing_zeros()
    };
    field(rgb >> 16, visual.red_mask) | field(rgb >> 8, visual.green_mask) | field(rgb, visual.blue_mask)
}

/// Poll until `f` answers, with a deadline, rather than sleeping a fixed time
/// and hoping the server had caught up. Waiting for a fact is deterministic;
/// waiting for a duration is a test that fails on a slower machine for a
/// reason nobody can reproduce.
fn until<T>(what: &str, mut f: impl FnMut() -> Option<T>) -> T {
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(10);
    loop {
        if let Some(v) = f() {
            return v;
        }
        assert!(std::time::Instant::now() < deadline, "timed out waiting for {what}");
        std::thread::sleep(std::time::Duration::from_millis(10));
    }
}

fn place(conn: &x11rb::rust_connection::RustConnection, root: u32, x: i16, y: i16, w: u16, h: u16, pixel: u32) -> u32 {
    let win = conn.generate_id().unwrap();
    conn.create_window(
        conn.setup().roots[0].root_depth,
        win,
        root,
        x,
        y,
        w,
        h,
        0,
        WindowClass::INPUT_OUTPUT,
        0,
        &CreateWindowAux::new().background_pixel(pixel),
    )
    .unwrap();
    conn.map_window(win).unwrap();
    win
}

fn pixel_at(img: &Image, x: u32, y: u32) -> [u8; 3] {
    let i = (y as usize * img.width as usize + x as usize) * 4;
    [img.data[i], img.data[i + 1], img.data[i + 2]]
}

/// A rung that answers with a picture of one colour, so a real black frame from
/// the server can be shown to demote to something.
struct Flat(Image);
impl Rung for Flat {
    fn name(&self) -> &'static str {
        "scripted"
    }
    fn available(&self) -> bool {
        true
    }
    fn grab(&mut self) -> Result<Image, String> {
        Ok(self.0.clone())
    }
}

fn white(w: u32, h: u32) -> Image {
    let mut img = Image::black(w, h);
    let (px, _) = img.data.as_chunks_mut::<4>();
    for p in px {
        p[..3].copy_from_slice(&[255, 255, 255]);
    }
    img
}

#[test]
fn the_frame_holds_the_colours_that_were_put_on_the_screen() {
    if std::env::var("DISPLAY").is_err() {
        eprintln!("skipped: no DISPLAY, so there is no X server to capture");
        return;
    }
    let capture = RootCapture::connect().expect("an X server on DISPLAY");
    let (w, h) = capture.size();
    let root = capture.connection().setup().roots[0].root;
    // Two windows at known places: green at (40, 30), red at (400, 30).
    let green = place(capture.connection(), root, 40, 30, 320, 200, pack(capture.connection(), GREEN));
    let red = place(capture.connection(), root, 400, 30, 320, 200, pack(capture.connection(), RED));
    capture.connection().sync().unwrap();
    // Give the server a moment to paint the maps.
    for _ in 0..50 {
        std::thread::sleep(std::time::Duration::from_millis(20));
        let img = capture.capture([0.0, 0.0, w as f64, h as f64]).unwrap();
        if pixel_at(&img, 200, 130) == [0, 255, 0] && pixel_at(&img, 560, 130) == [0, 0, 255] {
            break;
        }
    }
    let img = capture.capture([0.0, 0.0, w as f64, h as f64]).unwrap();
    assert_eq!((img.width, img.height), (w as u32, h as u32));
    assert_eq!(pixel_at(&img, 200, 130), [0, 255, 0], "green window at (40,30) 320x200");
    assert_eq!(pixel_at(&img, 560, 130), [0, 0, 255], "red window at (400,30) 320x200");
    assert_eq!(pixel_at(&img, 900, 700), [0, 0, 0], "root background elsewhere");

    // The frame the rung really produced, for a person to look at.
    let (stride, rows) = screen::to_bgr24(&img);
    let mut out = Vec::new();
    let enc = jpeg_encoder::Encoder::new(&mut out, 80);
    enc.encode(&rows, img.width as u16, img.height as u16, jpeg_encoder::ColorType::Rgb)
        .unwrap();
    let path = std::env::var("DRISHTI_FRAME_OUT").unwrap_or_else(|_| "/tmp/xvfb-frame.jpg".into());
    let mut f = std::fs::File::create(&path).unwrap();
    f.write_all(&out).unwrap();
    eprintln!("frame written to {path} ({stride} bytes a row, {} bytes)", out.len());

    for win in [green, red] {
        capture.connection().destroy_window(win).unwrap();
    }
    capture.connection().sync().unwrap();
}

#[test]
fn a_real_black_frame_is_refused_and_demotes_the_ladder() {
    if std::env::var("DISPLAY").is_err() {
        eprintln!("skipped: no DISPLAY, so there is no X server to capture");
        return;
    }
    let capture = RootCapture::connect().expect("an X server on DISPLAY");
    let (w, h) = capture.size();
    let root = capture.connection().setup().roots[0].root;
    // Cover the whole screen in black: the rung now returns a real frame, of the
    // right size, with no content. Every counter downstream would call it a
    // success.
    let cover = place(capture.connection(), root, 0, 0, w, h, 0x000000);
    capture.connection().sync().unwrap();
    for _ in 0..50 {
        std::thread::sleep(std::time::Duration::from_millis(20));
        let img = capture.capture([0.0, 0.0, w as f64, h as f64]).unwrap();
        if screen::dead(&img).is_some() {
            break;
        }
    }
    let mut l = screen::Ladder::new(vec![
        Box::new(capture) as Box<dyn Rung>,
        Box::new(Flat(white(w as u32, h as u32))) as Box<dyn Rung>,
    ]);
    let img = l.grab().expect("the second rung answers");
    assert_eq!(img.width, w as u32);
    let stats = l.stats();
    assert_eq!(stats.rungs[0].attempts, 1, "the real rung was asked once");
    assert_eq!(stats.rungs[0].dead, 1, "and its frame was called dead");
    assert_eq!(stats.demotions, 1, "the ladder moved down");
    assert_eq!(l.current(), "scripted");
    assert_eq!(stats.rungs[1].attempts, 1);

    // With one rung, the same frame is an error that names the measurement.
    let capture = RootCapture::connect().expect("an X server on DISPLAY");
    let mut alone = ladder(capture);
    let err = alone.grab().unwrap_err();
    assert!(err.contains("x11-root: dead frame"), "{err}");
    assert!(err.contains("mean luma"), "the error carries the numbers: {err}");

    let _ = cover;
}

#[test]
fn private_mode_reads_the_window_itself_and_says_so() {
    if std::env::var("DISPLAY").is_err() {
        eprintln!("skipped: no DISPLAY, so there is no X server to capture");
        return;
    }
    use freefall_client_core::backend::Seen;
    use freefall_client_core::privacy::TargetBinding;
    use freefall_linux::grab_x11::{PrivateCapture, Refusal};

    let (conn, _) = x11rb::connect(None).unwrap();
    let root = conn.setup().roots[0].root;
    let target = TargetBinding { pid: 1, start_time: 0 };
    let green = place(&conn, root, 40, 30, 200, 150, pack(&conn, GREEN));
    conn.sync().unwrap();

    let mut capture = PrivateCapture::new(target, vec![green]).unwrap();
    let got = until("the window's own pixels", || {
        capture
            .capture([0.0, 0.0, 400.0, 300.0])
            .ok()
            .filter(|g| g.seen == Seen::WindowContents && pixel_at(&g.image, 60, 60) == [0, 255, 0])
    });
    assert_eq!(got.seen, Seen::WindowContents, "these are the window's pixels");
    assert_eq!((got.image.width, got.image.height), (400, 300));
    // The window is at (40,30), so (60,60) in the frame is inside it.
    assert_eq!(pixel_at(&got.image, 60, 60), [0, 255, 0]);
    assert_eq!(pixel_at(&got.image, 5, 5), [0, 0, 0], "outside the window is black");

    // A window covered by another one still returns its own contents: more than
    // the screen shows, which is why the frame is labelled.
    let cover = place(&conn, root, 0, 0, 400, 300, pack(&conn, RED));
    conn.sync().unwrap();
    // The cover is a different window; the target's own pixmap still holds its
    // own pixels, which is the point.
    let covered = until("the covered window's own pixels", || {
        capture
            .capture([0.0, 0.0, 400.0, 300.0])
            .ok()
            .filter(|g| g.seen == Seen::WindowContents && pixel_at(&g.image, 60, 60) == [0, 255, 0])
    });
    assert_eq!(covered.seen, Seen::WindowContents);
    assert_eq!(
        pixel_at(&covered.image, 60, 60),
        [0, 255, 0],
        "the covered window's own contents, not the cover"
    );

    // Unmapped: a named refusal, not a black frame.
    conn.unmap_window(green).unwrap();
    conn.sync().unwrap();
    assert_eq!(
        until("the unmapped refusal", || {
            capture.capture([0.0, 0.0, 400.0, 300.0]).err().filter(|e| *e == Refusal::NoWindow)
        }),
        Refusal::NoWindow
    );

    // Destroyed between the redirect and the read: the other named refusal.
    conn.destroy_window(green).unwrap();
    conn.sync().unwrap();
    assert_eq!(
        until("the destroyed refusal", || {
            capture.capture([0.0, 0.0, 400.0, 300.0]).err().filter(|e| *e == Refusal::Vanished)
        }),
        Refusal::Vanished
    );
    conn.destroy_window(cover).unwrap();
    conn.sync().unwrap();
}
