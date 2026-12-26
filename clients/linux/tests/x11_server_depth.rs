//! The pixel path reads the server's own pixel layout, not an assumed one.
//!
//! Runs under Xvfb (`scripts/e2e.sh` starts it) and skips with a reason when
//! there is no DISPLAY. The colours asserted are colours this test put on the
//! screen itself, and the layout comes from the server's root visual, so the
//! same test says something different on a 16-bit screen than on a 24-bit one
//! without being told which it is on.
#![cfg(target_os = "linux")]

use drishti_client_core::backend::Capture;
use drishti_client_core::privacy::CapturePlan;
use drishti_linux::pixels::to_rgb;
use drishti_linux::x11::{X11, X11Capture};
use x11rb::connection::Connection;
use x11rb::wrapper::ConnectionExt as _;
use x11rb::protocol::xproto::{ConnectionExt as _, CreateWindowAux, ImageFormat, WindowClass};

const GREEN: [u8; 3] = [0, 255, 0];
const RED: [u8; 3] = [255, 0, 0];

/// An 8-bit colour packed into the server's own visual, by its masks. A depth-16
/// screen does not read 0x00ff00 as green: that value is a packed RGB565 pixel
/// there, and it comes out yellow. So the test packs the colour the server's
/// way instead of assuming one layout.
fn pack(rgb: [u8; 3], red: u32, green: u32, blue: u32) -> u32 {
    let field = |v: u8, mask: u32| {
        if mask == 0 {
            return 0;
        }
        let bits = (mask >> mask.trailing_zeros()).count_ones();
        let max = (1u32 << bits) - 1;
        (((v as u32 * max) + 127) / 255) << mask.trailing_zeros()
    };
    field(rgb[0], red) | field(rgb[1], green) | field(rgb[2], blue)
}

#[test]
fn a_sixteen_bit_screen_keeps_its_colours_through_the_pixel_path() {
    let Some(screen) = x11rb::connect(None).ok().map(|(c, _)| c) else {
        eprintln!("skipped: no DISPLAY, so there is no X server to capture");
        return;
    };
    let root = screen.setup().roots[0].root;
    let depth = screen.setup().roots[0].root_depth;
    let visual = screen
        .setup()
        .roots
        .iter()
        .flat_map(|r| r.allowed_depths.iter())
        .flat_map(|d| d.visuals.iter())
        .find(|v| v.visual_id == screen.setup().roots[0].root_visual)
        .expect("the root visual");
    eprintln!("the server's root depth is {depth}");

    let places = [(40i16, GREEN), (400, RED)];
    for (x, colour) in places {
        let pixel = pack(colour, visual.red_mask, visual.green_mask, visual.blue_mask);
        let win = screen.generate_id().unwrap();
        screen
            .create_window(
                depth,
                win,
                root,
                x,
                30,
                320,
                200,
                0,
                WindowClass::INPUT_OUTPUT,
                0,
                &CreateWindowAux::new().background_pixel(pixel),
            )
            .unwrap();
        screen.map_window(win).unwrap();
    }
    screen.sync().unwrap();

    let mut capture = X11Capture::new(X11::connect().expect("a second connection"), None).expect("capture");
    let b = capture.display_bounds(1).expect("display 1");
    let plan = CapturePlan {
        region: b,
        keep: None,
        windows: None,
        redact: Vec::new(),
    };
    let (canvas, owner) = capture.grab_canvas(1, &plan).expect("the frame the server can give");
    assert!(owner.is_none(), "a full frame is not attributed to a target");

    // Window coordinates to canvas coordinates: the region starts at the
    // display's origin, and Xvfb's is (0, 0).
    let at = |cx: u32, cy: u32| {
        let i = (cy as usize * canvas.width as usize + cx as usize) * 3;
        [canvas.rgb[i], canvas.rgb[i + 1], canvas.rgb[i + 2]]
    };
    for (x, want) in places {
        assert_eq!(
            at((x + 60) as u32, 100),
            want,
            "the window at ({x}, 30) 320x200, at depth {depth}"
        );
    }
}

#[test]
fn every_depth_the_server_offers_converts_to_the_same_rgb() {
    let Some(screen) = x11rb::connect(None).ok().map(|(c, _)| c) else {
        eprintln!("skipped: no DISPLAY, so there is no X server to capture");
        return;
    };
    let depth = screen.setup().roots[0].root_depth;
    let visual = screen
        .setup()
        .roots
        .iter()
        .flat_map(|r| r.allowed_depths.iter())
        .flat_map(|d| d.visuals.iter())
        .find(|v| v.visual_id == screen.setup().roots[0].root_visual)
        .expect("the root visual");
    let pf = screen
        .setup()
        .pixmap_formats
        .iter()
        .find(|f| f.depth == depth)
        .expect("a pixmap format for the root depth");
    // One row as the server would hand it over: the same three colours packed
    // in the server's own layout, then the server's own stride padding.
    let width = 4u32;
    let stride = drishti_linux::pixels::x11_stride(width, pf.bits_per_pixel, pf.scanline_pad);
    let colours = [GREEN, RED, [0, 0, 255], [255, 255, 255]];
    let mut row = vec![0u8; stride];
    let bytes = pf.bits_per_pixel as usize / 8;
    for (i, c) in colours.iter().enumerate() {
        let pixel = pack(*c, visual.red_mask, visual.green_mask, visual.blue_mask);
        for b in 0..bytes {
            row[i * bytes + b] = ((pixel >> (8 * b)) & 0xff) as u8;
        }
    }
    let fmt = drishti_linux::pixels::PixelFormat {
        bits_per_pixel: pf.bits_per_pixel,
        red_mask: visual.red_mask,
        green_mask: visual.green_mask,
        blue_mask: visual.blue_mask,
        lsb_first: true,
    };
    let rgb = to_rgb(&row, width, 1, stride, fmt).expect("the server's own layout converts");
    assert_eq!(
        rgb,
        vec![0, 255, 0, 255, 0, 0, 0, 0, 255, 255, 255, 255],
        "depth {depth}, {}-bit pixels, stride {stride}",
        pf.bits_per_pixel
    );
    // And the raw server image, not a hand-built row.
    let img = screen
        .get_image(ImageFormat::Z_PIXMAP, screen.setup().roots[0].root, 0, 0, 4, 1, !0)
        .unwrap()
        .reply()
        .unwrap();
    assert_eq!(img.depth, depth);
    assert!(to_rgb(&img.data, 4, 1, drishti_linux::pixels::x11_stride(4, pf.bits_per_pixel, pf.scanline_pad), fmt).is_ok());
}
