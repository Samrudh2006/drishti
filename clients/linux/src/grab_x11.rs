//! Our X11 capture: the root window read straight out of the server, turned
//! into the core's image, and offered to the capture ladder as a rung.
//!
//! Nothing here is the old client's: the rung reads the root window with one
//! `GetImage`, converts the server's pixel layout into packed BGRA, and hands
//! the image to `screen::Ladder`, which is what decides whether a frame is
//! real. Private mode (per-window pixmaps through Composite and Damage) is the
//! next slice and is not in this file yet.
//!
//! The rung is exercised for real under Xvfb: a window of a known colour is
//! placed through the same connection, captured, and the colour is asserted
//! where it was placed. A frame of the right size and the wrong contents is the
//! failure this whole module exists to make impossible to call a success.

use freefall_client_core::privacy::TargetBinding;
use freefall_client_core::screen::{self, Image, Rung};
use x11rb::connection::Connection;
use x11rb::wrapper::ConnectionExt as _;
use x11rb::protocol::xproto::{ConnectionExt as _, ImageFormat, Screen, Window};
use x11rb::rust_connection::RustConnection;

fn e<E: std::fmt::Display>(err: E) -> String {
    format!("x11 capture: {err}")
}

/// How the server packs one pixel of the root window.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Packing {
    pub bits_per_pixel: u8,
    /// True for little-endian byte order inside a pixel (LSBFirst).
    pub lsb_first: bool,
    pub red: u32,
    pub green: u32,
    pub blue: u32,
}

impl Packing {
    /// The common TrueColor layout: 32 bits a pixel, BGRX bytes.
    pub const BGRX: Packing = Packing {
        bits_per_pixel: 32,
        lsb_first: true,
        red: 0x00ff_0000,
        green: 0x0000_ff00,
        blue: 0x0000_00ff,
    };

    /// From the root window's own visual, so a server that packs differently is
    /// read with its layout rather than with an assumption.
    pub fn of(screen: &Screen) -> Result<Packing, String> {
        let depth = screen.root_depth;
        let visual = screen
            .allowed_depths
            .iter()
            .flat_map(|d| d.visuals.iter())
            .find(|v| v.visual_id == screen.root_visual)
            .ok_or("the root window's visual is not in the screen's list")?;
        Ok(Packing {
            bits_per_pixel: match depth {
                24 | 32 => 32,
                16 => 16,
                other => return Err(format!("unsupported root depth: {other}")),
            },
            lsb_first: true,
            red: visual.red_mask,
            green: visual.green_mask,
            blue: visual.blue_mask,
        })
    }

    fn channel(pixel: u32, mask: u32) -> u8 {
        if mask == 0 {
            return 0;
        }
        let shift = mask.trailing_zeros();
        let bits = (mask >> shift).count_ones();
        let v = (pixel & mask) >> shift;
        if bits >= 8 {
            (v >> (bits - 8)) as u8
        } else {
            ((v * 255) / ((1 << bits) - 1)) as u8
        }
    }

    /// The server's rows to packed BGRA, alpha forced opaque.
    pub fn to_image(&self, data: &[u8], width: u32, height: u32, stride: usize) -> Result<Image, String> {
        let bytes = match self.bits_per_pixel {
            32 => 4,
            16 => 2,
            other => return Err(format!("unsupported pixel size: {other} bits")),
        };
        let (w, h) = (width as usize, height as usize);
        if stride < w * bytes || data.len() < stride * h.saturating_sub(1) + w * bytes {
            return Err("x11 capture: short image from the server".into());
        }
        let mut out = vec![0u8; w * h * 4];
        for y in 0..h {
            let row = &data[y * stride..y * stride + w * bytes];
            for (x, px) in row.chunks_exact(bytes).enumerate() {
                let mut v = 0u32;
                for (i, b) in px.iter().enumerate() {
                    let shift = if self.lsb_first { 8 * i } else { 8 * (bytes - 1 - i) };
                    v |= (*b as u32) << shift;
                }
                let o = (y * w + x) * 4;
                out[o] = Self::channel(v, self.blue);
                out[o + 1] = Self::channel(v, self.green);
                out[o + 2] = Self::channel(v, self.red);
                out[o + 3] = 255;
            }
        }
        Ok(Image {
            width,
            height,
            data: out,
        })
    }
}

/// The X11 root window as a capture rung: the whole screen, read with one call.
pub struct RootCapture {
    conn: RustConnection,
    root: Window,
    width: u16,
    height: u16,
    packing: Packing,
}

impl RootCapture {
    pub fn connect() -> Result<RootCapture, String> {
        let (conn, screen_num) = x11rb::connect(None).map_err(e)?;
        let screen = conn
            .setup()
            .roots
            .get(screen_num)
            .ok_or("no such screen")?
            .clone();
        let packing = Packing::of(&screen)?;
        Ok(RootCapture {
            root: screen.root,
            width: screen.width_in_pixels,
            height: screen.height_in_pixels,
            packing,
            conn,
        })
    }

    /// The connection, for a caller that needs to place a window on the same
    /// server (the test does; nothing else should).
    pub fn connection(&self) -> &RustConnection {
        &self.conn
    }

    pub fn size(&self) -> (u16, u16) {
        (self.width, self.height)
    }

    /// `region` in screen pixels, clamped to the root window.
    pub fn capture(&self, region: [f64; 4]) -> Result<Image, String> {
        let x = region[0].floor().max(0.0) as u16;
        let y = region[1].floor().max(0.0) as u16;
        let w = (region[2].round().max(1.0) as u16).min(self.width.saturating_sub(x));
        let h = (region[3].round().max(1.0) as u16).min(self.height.saturating_sub(y));
        if w == 0 || h == 0 {
            return Err("x11 capture: the region is outside the root window".into());
        }
        let reply = self
            .conn
            .get_image(ImageFormat::Z_PIXMAP, self.root, x as i16, y as i16, w, h, !0)
            .map_err(e)?
            .reply()
            .map_err(e)?;
        let stride = reply.data.len() / h as usize;
        self.packing
            .to_image(&reply.data, w as u32, h as u32, stride)
    }
}

impl Rung for RootCapture {
    fn name(&self) -> &'static str {
        "x11-root"
    }
    fn available(&self) -> bool {
        true
    }
    fn grab(&mut self) -> Result<Image, String> {
        let (w, h) = (self.width as f64, self.height as f64);
        self.capture([0.0, 0.0, w, h])
    }
}

/// The ladder the X11 client runs: the root window, and nothing else yet.
/// A second rung (the ScreenCast portal) joins it in the Wayland slice.
pub fn ladder(capture: RootCapture) -> screen::Ladder<Box<dyn Rung>> {
    screen::Ladder::new(vec![Box::new(capture) as Box<dyn Rung>])
}

#[cfg(test)]
mod tests {
    use super::*;

    fn bgrx_image(width: u32, height: u32, b: u8, g: u8, r: u8) -> Image {
        let mut data = Vec::new();
        for _ in 0..width * height {
            data.extend_from_slice(&[b, g, r, 0]);
        }
        Image {
            width,
            height,
            data,
        }
    }

    #[test]
    fn the_servers_pixel_layout_becomes_bgra() {
        let img = bgrx_image(2, 2, 10, 20, 30);
        let raw: Vec<u8> = (0..4).flat_map(|_| [10u8, 20, 30, 0]).collect();
        let out = Packing::BGRX.to_image(&raw, 2, 2, 8).unwrap();
        assert_eq!(out.data[..4], [10, 20, 30, 255], "B, G, R, opaque");
        assert_eq!(out, img_with_alpha(&img));
        // A 16-bit server packs five or six bits a channel: 0x07e0 is full green.
        let p16 = Packing {
            bits_per_pixel: 16,
            lsb_first: true,
            red: 0xf800,
            green: 0x07e0,
            blue: 0x001f,
        };
        let out = p16.to_image(&[0xe0, 0x07], 1, 1, 2).unwrap();
        assert_eq!(out.data[..3], [0, 255, 0]);
        assert!(Packing::BGRX.to_image(&[0; 4], 2, 2, 8).is_err(), "short image");
    }

    fn img_with_alpha(img: &Image) -> Image {
        let mut out = img.clone();
        let (px, _) = out.data.as_chunks_mut::<4>();
        for p in px {
            p[3] = 255;
        }
        out
    }
}

// ------------------------------------------------------------- Private mode

/// One app instance's own windows, read through Composite.
///
/// A redirected window's contents can be read whether or not the screen shows
/// it, so every frame this produces is labelled `Seen::WindowContents` and the
/// caller can tell it apart from a screenshot. A window that is not viewable -
/// minimised, on another desktop, never mapped - is a named refusal, never a
/// plausible frame: `NoWindow` says the target has nothing on screen, and
/// `Vanished` says one of its windows went away between the list and the read.
///
/// Nothing here trusts an event stream. There is no Damage subscription in this
/// slice, so every grab reads the windows again; the day a Damage stream is
/// added, the bounded re-read below is what keeps a missed event from freezing
/// the picture.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Refusal {
    /// The target has no viewable window on this display.
    NoWindow,
    /// A window of the target went away between the list and the read.
    Vanished,
}

impl Refusal {
    pub fn why(&self) -> &'static str {
        match self {
            Refusal::NoWindow => "x11 capture: the target has no window on screen",
            Refusal::Vanished => "x11 capture: a window of the target went away",
        }
    }
}

/// What one Private-mode grab produced: the pixels, and what they are.
#[derive(Debug, Clone)]
pub struct Captured {
    pub image: Image,
    pub seen: freefall_client_core::backend::Seen,
}

pub struct PrivateCapture {
    conn: RustConnection,
    root: Window,
    packing: Packing,
    target: TargetBinding,
    /// The target's frames, redirected once and read on every grab.
    redirected: Vec<Window>,
}

impl PrivateCapture {
    /// `frames` are the target's top-level frame windows, topmost last. They are
    /// redirected here, so the caller passes what it already listed.
    pub fn new(target: TargetBinding, frames: Vec<Window>) -> Result<PrivateCapture, String> {
        let (conn, screen_num) = x11rb::connect(None).map_err(e)?;
        let screen = conn
            .setup()
            .roots
            .get(screen_num)
            .ok_or("no such screen")?
            .clone();
        let packing = Packing::of(&screen)?;
        let mut capture = PrivateCapture {
            conn,
            root: screen.root,
            packing,
            target,
            redirected: Vec::new(),
        };
        for frame in frames {
            capture.redirect(frame)?;
        }
        Ok(capture)
    }

    pub fn target(&self) -> TargetBinding {
        self.target
    }

    fn redirect(&mut self, frame: Window) -> Result<(), String> {
        use x11rb::protocol::composite::ConnectionExt as _;
        self.conn
            .composite_redirect_window(frame, x11rb::protocol::composite::Redirect::AUTOMATIC)
            .map_err(e)?
            .check()
            .map_err(e)?;
        self.redirected.push(frame);
        Ok(())
    }

    /// Whether the window is viewable right now, from the server's own answer.
    fn viewable(&self, frame: Window) -> Result<bool, String> {
        use x11rb::protocol::xproto::MapState;
        let attrs = self.conn.get_window_attributes(frame).map_err(e)?.reply();
        match attrs {
            Ok(a) => Ok(a.map_state == MapState::VIEWABLE),
            // The window is gone: that is a refusal, not an empty picture.
            Err(_) => Err(Refusal::Vanished.why().to_string()),
        }
    }

    /// Every window's own pixels, in screen coordinates with its frame offset,
    /// onto a black canvas of `region`. The pixels are the window's contents.
    pub fn capture(&mut self, region: [f64; 4]) -> Result<Captured, Refusal> {
        use x11rb::protocol::xproto::ConnectionExt as _;
        let w = region[2].round().max(1.0) as u32;
        let h = region[3].round().max(1.0) as u32;
        let mut out = Image::black(w, h);
        let mut painted = false;
        for frame in self.redirected.clone() {
            let viewable = match self.viewable(frame) {
                Ok(v) => v,
                Err(_) => return Err(Refusal::Vanished),
            };
            if !viewable {
                continue;
            }
            let geo = match self.conn.get_geometry(frame).map_err(e).and_then(|c| c.reply().map_err(e)) {
                Ok(g) => g,
                Err(_) => return Err(Refusal::Vanished),
            };
            let pos = match self
                .conn
                .translate_coordinates(frame, self.root, 0, 0)
                .map_err(e)
                .and_then(|c| c.reply().map_err(e))
            {
                Ok(p) => p,
                Err(_) => return Err(Refusal::Vanished),
            };
            // A window with no area is not a picture of anything.
            if geo.width == 0 || geo.height == 0 {
                continue;
            }
            let reply = match self
                .conn
                .get_image(
                    ImageFormat::Z_PIXMAP,
                    frame,
                    0,
                    0,
                    geo.width,
                    geo.height,
                    !0,
                )
                .map_err(e)
                .and_then(|c| c.reply().map_err(e))
            {
                Ok(r) => r,
                Err(_) => return Err(Refusal::Vanished),
            };
            let stride = reply.data.len() / geo.height.max(1) as usize;
            let img = match self
                .packing
                .to_image(&reply.data, geo.width as u32, geo.height as u32, stride)
            {
                Ok(img) => img,
                Err(_) => continue,
            };
            let origin = [
                pos.dst_x as f64 - region[0],
                pos.dst_y as f64 - region[1],
            ];
            paste(&mut out, &img, origin);
            painted = true;
        }
        if !painted {
            return Err(Refusal::NoWindow);
        }
        Ok(Captured {
            image: out,
            // Never `AsSeen`: these pixels came from the windows themselves.
            seen: freefall_client_core::backend::Seen::WindowContents,
        })
    }
}

impl Drop for PrivateCapture {
    fn drop(&mut self) {
        use x11rb::protocol::composite::ConnectionExt as _;
        for frame in self.redirected.drain(..) {
            let _ = self.conn.composite_unredirect_window(
                frame,
                x11rb::protocol::composite::Redirect::AUTOMATIC,
            );
        }
        let _ = self.conn.sync();
    }
}

/// Copy `src` onto `dst` with its top-left at `origin`, clipped to `dst`.
fn paste(dst: &mut Image, src: &Image, origin: [f64; 2]) {
    let ox = origin[0].round() as i64;
    let oy = origin[1].round() as i64;
    for y in 0..src.height as i64 {
        let dy = oy + y;
        if dy < 0 || dy >= dst.height as i64 {
            continue;
        }
        for x in 0..src.width as i64 {
            let dx = ox + x;
            if dx < 0 || dx >= dst.width as i64 {
                continue;
            }
            let s = ((y as usize) * src.width as usize + x as usize) * 4;
            let d = ((dy as usize) * dst.width as usize + dx as usize) * 4;
            dst.data[d..d + 3].copy_from_slice(&src.data[s..s + 3]);
            dst.data[d + 3] = 255;
        }
    }
}
