//! Captured pixels to the frame that is sent, and the question the capture
//! backends never used to ask: is this frame real?
//!
//! Everything here is pure and runs on any OS. The OS backends (Windows
//! Graphics Capture on Windows, X11 and the ScreenCast portal on Linux) hand
//! raw rows in and take a packed image or 24-bit rows out; the crop, the
//! Private-mode composite, the downscale, the dead-frame test and the ladder
//! that walks down to a working capture rung are all decided here.
//!
//! A capture call that returns black has succeeded as far as its caller can
//! tell, and an agent working from a black frame clicks on nothing, forever,
//! while reporting that it is looking at the screen. So no frame leaves this
//! module without passing [`dead`], and a rung that returns one is demoted.

/// Packed 8-bit BGRA, `width * 4` bytes per row.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Image {
    pub width: u32,
    pub height: u32,
    pub data: Vec<u8>,
}

/// Frames wider than this are scaled down before encoding (the brain refuses
/// frames over 16 MP, and models see less detail than this anyway).
pub const MAX_WIDTH: u32 = 1920;

impl Image {
    pub fn black(width: u32, height: u32) -> Image {
        let mut data = vec![0u8; width as usize * height as usize * 4];
        // Every pixel is four bytes, so the slice hands back whole pixels and
        // there is no remainder to drop: `as_chunks` says that in the type.
        let (pixels, _) = data.as_chunks_mut::<4>();
        for px in pixels {
            px[3] = 255;
        }
        Image { width, height, data }
    }

    /// Rows of a mapped staging texture or an X11 image (`row_pitch` bytes
    /// apart, padded) to a packed image.
    pub fn from_rows(width: u32, height: u32, row_pitch: usize, src: &[u8]) -> Result<Image, String> {
        let row = width as usize * 4;
        if row_pitch < row || src.len() < row_pitch * (height as usize).saturating_sub(1) + row {
            return Err("capture: short texture readback".into());
        }
        let mut data = Vec::with_capacity(row * height as usize);
        for y in 0..height as usize {
            data.extend_from_slice(&src[y * row_pitch..y * row_pitch + row]);
        }
        Ok(Image { width, height, data })
    }

    fn px(&self, x: u32, y: u32) -> &[u8] {
        let i = (y as usize * self.width as usize + x as usize) * 4;
        &self.data[i..i + 4]
    }

    /// BT.601 luma of one pixel, 0-255.
    fn luma(&self, x: u32, y: u32) -> u8 {
        let p = self.px(x, y);
        ((p[2] as u32 * 77 + p[1] as u32 * 150 + p[0] as u32 * 29) >> 8) as u8
    }
}

fn clamp_rect(r: [f64; 4], w: u32, h: u32) -> Option<[u32; 4]> {
    let x0 = r[0].floor().max(0.0) as i64;
    let y0 = r[1].floor().max(0.0) as i64;
    let x1 = ((r[0] + r[2]).ceil() as i64).min(w as i64);
    let y1 = ((r[1] + r[3]).ceil() as i64).min(h as i64);
    (x1 > x0 && y1 > y0).then_some([x0 as u32, y0 as u32, (x1 - x0) as u32, (y1 - y0) as u32])
}

/// The part of `src` (whose top-left pixel is at global `origin`) inside
/// `region` (global pixels).
pub fn crop(src: &Image, origin: [f64; 2], region: [f64; 4]) -> Result<Image, String> {
    let local = [region[0] - origin[0], region[1] - origin[1], region[2], region[3]];
    let [x, y, w, h] = clamp_rect(local, src.width, src.height).ok_or("capture: region outside the display")?;
    let mut data = Vec::with_capacity(w as usize * h as usize * 4);
    for row in y..y + h {
        let start = (row as usize * src.width as usize + x as usize) * 4;
        data.extend_from_slice(&src.data[start..start + w as usize * 4]);
    }
    Ok(Image {
        width: w,
        height: h,
        data,
    })
}

/// The frame with every rectangle in `rects` (global pixels) filled with
/// opaque black. `origin` is where the frame's first pixel sits, which is the
/// plan's region; a rectangle outside the frame is clamped to it, so a window
/// hanging off the edge blackens only the part on the display.
///
/// This is the vault blackout. It runs after the dead-frame test, because a
/// frame that is black because everything on it was redacted is not a broken
/// capture, and before the encoder, because the pixels must not exist.
pub fn blackout(src: &Image, origin: [f64; 4], rects: &[[f64; 4]]) -> Image {
    if rects.is_empty() {
        return src.clone();
    }
    let mut out = src.clone();
    let width = out.width as usize;
    for r in rects {
        let local = [r[0] - origin[0], r[1] - origin[1], r[2], r[3]];
        let Some([x, y, w, h]) = clamp_rect(local, out.width, out.height) else {
            continue;
        };
        for row in y..y + h {
            let start = (row as usize * width + x as usize) * 4;
            let end = start + w as usize * 4;
            for px in out.data[start..end].as_chunks_mut::<4>().0 {
                px[0] = 0;
                px[1] = 0;
                px[2] = 0;
                px[3] = 255;
            }
        }
    }
    out
}

/// One captured window of the target: its pixels and where they sit
/// (global pixels, top-left), and the parts of it the plan keeps.
pub struct Layer<'a> {
    pub image: &'a Image,
    pub origin: [f64; 2],
    pub keep: [f64; 4],
}

/// Private mode: a black frame of `region`, with each layer's own pixels
/// painted inside its `keep` rect, bottom layer first. Pixels from anything
/// but these per-window captures never enter it.
pub fn composite(region: [f64; 4], layers: &[Layer]) -> Image {
    let w = region[2].round().max(1.0) as u32;
    let h = region[3].round().max(1.0) as u32;
    let mut out = Image::black(w, h);
    for l in layers {
        let local = [l.keep[0] - region[0], l.keep[1] - region[1], l.keep[2], l.keep[3]];
        let Some([x, y, kw, kh]) = clamp_rect(local, w, h) else {
            continue;
        };
        // Find contiguous source columns, then reuse each span across rows.
        let src_x = |ox: u32| region[0] + ox as f64 - l.origin[0];
        let mut ox = x;
        while ox < x + kw {
            let gx = src_x(ox);
            if !(0.0..l.image.width as f64).contains(&gx) {
                ox += 1;
                continue;
            }
            let sx = gx as u32;
            // Usually one run. With fractional origins the global-to-window
            // calculation can repeat or skip a column at a rounding boundary.
            let limit = (x + kw - ox).min(l.image.width - sx);
            let len = (1..limit).find(|&i| src_x(ox + i) as u32 != sx + i).unwrap_or(limit);
            let bytes = len as usize * 4;
            for oy in y..y + kh {
                let gy = region[1] + oy as f64 - l.origin[1];
                if !(0.0..l.image.height as f64).contains(&gy) {
                    continue;
                }
                let s = (gy as usize * l.image.width as usize + sx as usize) * 4;
                let d = (oy as usize * w as usize + ox as usize) * 4;
                let src = &l.image.data[s..s + bytes];
                let dst = &mut out.data[d..d + bytes];
                // Both spans start and end on a pixel boundary, so this is whole
                // pixels on each side and the lengths are equal by construction.
                let (to, _) = dst.as_chunks_mut::<4>();
                let (from, _) = src.as_chunks::<4>();
                for (to, from) in to.iter_mut().zip(from) {
                    to[..3].copy_from_slice(&from[..3]); // keep the frame opaque
                }
            }
            ox += len;
        }
    }
    out
}

/// Scale down to at most `max_width` wide (box filter), keeping the aspect.
pub fn downscale(src: Image, max_width: u32) -> Image {
    if src.width <= max_width {
        return src;
    }
    let w = max_width;
    let h = ((src.height as u64 * w as u64) / src.width as u64).max(1) as u32;
    let mut data = vec![0u8; w as usize * h as usize * 4];
    for y in 0..h {
        let y0 = y as u64 * src.height as u64 / h as u64;
        let y1 = ((y as u64 + 1) * src.height as u64 / h as u64).max(y0 + 1);
        for x in 0..w {
            let x0 = x as u64 * src.width as u64 / w as u64;
            let x1 = ((x as u64 + 1) * src.width as u64 / w as u64).max(x0 + 1);
            let mut acc = [0u64; 4];
            for sy in y0..y1 {
                for sx in x0..x1 {
                    let p = src.px(sx as u32, sy as u32);
                    for c in 0..4 {
                        acc[c] += p[c] as u64;
                    }
                }
            }
            let n = (y1 - y0) * (x1 - x0);
            let i = (y as usize * w as usize + x as usize) * 4;
            for c in 0..4 {
                data[i + c] = (acc[c] / n) as u8;
            }
        }
    }
    Image {
        width: w,
        height: h,
        data,
    }
}

/// The 24-bit BGR rows a JPEG encoder takes, and their stride.
pub fn to_bgr24(img: &Image) -> (usize, Vec<u8>) {
    let stride = img.width as usize * 3;
    let mut rows = Vec::with_capacity(stride * img.height as usize);
    let (pixels, _) = img.data.as_chunks::<4>();
    for px in pixels {
        rows.extend_from_slice(&[px[2], px[1], px[0]]);
    }
    (stride, rows)
}

// ---------------------------------------------------------------- dead frames

/// A frame is dead when it is dark on average *and* almost entirely black.
/// Both, not either: a dark-mode window has a low average and must not be
/// thrown away; a real black frame is black everywhere.
pub const DEAD_MEAN: f32 = 3.0;
pub const DEAD_FRACTION: f32 = 0.995;
/// Luma at or below this counts as black for the fraction above.
pub const NEAR_BLACK: u8 = 8;

/// What made a frame unusable.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Dead {
    pub mean: f32,
    pub near_black: f32,
}

impl Dead {
    pub fn why(&self) -> String {
        format!("dead frame (mean luma {:.1}, {:.1}% near black)", self.mean, self.near_black * 100.0)
    }
}

/// None when the frame is usable; the measurements when it is dead. Every
/// pixel is read: a sample of a screen that is black in the corner and real in
/// the middle is exactly the frame this must not throw away.
pub fn dead(img: &Image) -> Option<Dead> {
    if img.width == 0 || img.height == 0 || img.data.is_empty() {
        return Some(Dead {
            mean: 0.0,
            near_black: 1.0,
        });
    }
    let mut total: u64 = 0;
    let mut black: u64 = 0;
    let mut count: u64 = 0;
    for y in 0..img.height {
        for x in 0..img.width {
            let l = img.luma(x, y);
            total += l as u64;
            if l <= NEAR_BLACK {
                black += 1;
            }
            count += 1;
        }
    }
    let mean = total as f32 / count as f32;
    let near_black = black as f32 / count as f32;
    (mean <= DEAD_MEAN && near_black >= DEAD_FRACTION).then_some(Dead { mean, near_black })
}

// ------------------------------------------------------------------ the ladder

/// One way to read pixels off a screen. A rung reports itself unavailable
/// (skipped without an attempt), or answers with an image or the reason it
/// could not.
pub trait Rung {
    fn name(&self) -> &'static str;
    fn available(&self) -> bool;
    fn grab(&mut self) -> Result<Image, String>;
}

/// A rung behind a box, so a ladder can hold rungs of different types.
impl Rung for Box<dyn Rung> {
    fn name(&self) -> &'static str {
        (**self).name()
    }
    fn available(&self) -> bool {
        (**self).available()
    }
    fn grab(&mut self) -> Result<Image, String> {
        (**self).grab()
    }
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct RungStats {
    pub attempts: u32,
    pub errors: u32,
    pub dead: u32,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Stats {
    pub rungs: Vec<RungStats>,
    /// Times a grab moved down to a lower rung.
    pub demotions: u32,
    /// Times the top rung was tried again after good frames below it.
    pub reprobes: u32,
    pub frames: u32,
}

/// Walks the rungs in order from the one that served the last frame, and
/// never returns a dead frame. A rung that raises or answers black is
/// recorded and the next one is tried in the same grab. After
/// `reprobe_after` good frames on a lower rung the top rung is tried once
/// more, because the conditions that killed it are usually temporary: a
/// window came back to the front, the display woke, the driver reset
/// finished. If no rung produces a usable frame, the error names every
/// reason.
pub struct Ladder<R: Rung> {
    rungs: Vec<R>,
    at: usize,
    good: u32,
    reprobe_after: u32,
    stats: Stats,
}

impl<R: Rung> Ladder<R> {
    pub fn new(rungs: Vec<R>) -> Ladder<R> {
        let stats = Stats {
            rungs: vec![RungStats::default(); rungs.len()],
            ..Default::default()
        };
        Ladder {
            rungs,
            at: 0,
            good: 0,
            reprobe_after: 60,
            stats,
        }
    }

    /// Good frames on a lower rung before the top rung is tried again.
    pub fn with_reprobe(mut self, after: u32) -> Ladder<R> {
        self.reprobe_after = after.max(1);
        self
    }

    /// The rung that served the last frame.
    pub fn current(&self) -> &'static str {
        self.rungs[self.at].name()
    }

    pub fn stats(&self) -> &Stats {
        &self.stats
    }

    pub fn grab(&mut self) -> Result<Image, String> {
        let n = self.rungs.len();
        if n == 0 {
            return Err("capture: no capture rung".into());
        }
        let mut reasons: Vec<String> = Vec::new();
        for i in (0..n).map(|k| (self.at + k) % n) {
            if !self.rungs[i].available() {
                reasons.push(format!("{}: unavailable", self.rungs[i].name()));
                continue;
            }
            self.stats.rungs[i].attempts += 1;
            match self.rungs[i].grab() {
                Ok(img) => match dead(&img) {
                    Some(d) => {
                        self.stats.rungs[i].dead += 1;
                        reasons.push(format!("{}: {}", self.rungs[i].name(), d.why()));
                        continue;
                    }
                    None => {
                        if i != self.at {
                            self.stats.demotions += 1;
                        }
                        self.at = i;
                        self.good += 1;
                        self.stats.frames += 1;
                        if self.at > 0 && self.good >= self.reprobe_after {
                            // Back to the top: the conditions that killed it are
                            // usually temporary.
                            self.at = 0;
                            self.good = 0;
                            self.stats.reprobes += 1;
                        }
                        return Ok(img);
                    }
                },
                Err(e) => {
                    self.stats.rungs[i].errors += 1;
                    reasons.push(format!("{}: {e}", self.rungs[i].name()));
                }
            }
        }
        Err(format!("capture: no rung produced a frame ({})", reasons.join("; ")))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn solid(w: u32, h: u32, b: u8, g: u8, r: u8) -> Image {
        let mut data = Vec::with_capacity((w * h * 4) as usize);
        for _ in 0..w * h {
            data.extend_from_slice(&[b, g, r, 255]);
        }
        Image { width: w, height: h, data }
    }

    fn white() -> Image {
        solid(16, 12, 255, 255, 255)
    }

    #[test]
    fn a_black_frame_is_dead_and_a_dark_window_is_not() {
        let black = solid(32, 24, 0, 0, 0);
        let d = dead(&black).expect("all black");
        assert_eq!((d.mean, d.near_black), (0.0, 1.0));
        // A dark-mode window: low average, but not black everywhere.
        let mut dark = solid(32, 24, 20, 20, 20);
        for i in (0..dark.data.len()).step_by(4).take(40) {
            dark.data[i] = 200;
            dark.data[i + 1] = 200;
            dark.data[i + 2] = 200;
        }
        assert!(dead(&dark).is_none(), "a dark window is a window");
        assert!(dead(&white()).is_none());
        // Dark and almost entirely black: dead. Both conditions, not either.
        // Luma 2 everywhere: dark on average and black everywhere, both.
        let near = solid(32, 24, 2, 2, 2);
        assert!(dead(&near).is_some());
        // Luma 4 everywhere: black everywhere, but not dark enough on average.
        assert!(dead(&solid(32, 24, 4, 4, 4)).is_none());
        assert!(dead(&Image { width: 0, height: 0, data: Vec::new() }).is_some());
    }

    #[test]
    fn a_frame_that_is_black_in_the_corner_and_real_in_the_middle_is_kept() {
        let mut img = solid(40, 40, 0, 0, 0);
        for y in 10..30 {
            for x in 10..30 {
                let i = (y as usize * 40 + x as usize) * 4;
                img.data[i..i + 4].copy_from_slice(&[200, 200, 200, 255]);
            }
        }
        assert!(dead(&img).is_none());
    }

    #[test]
    fn crop_and_downscale_keep_the_pixels_and_the_aspect() {
        let mut img = solid(8, 4, 10, 20, 30);
        // A marker pixel at (2, 1) that must survive the crop.
        let i = (8 + 2) * 4; // row 1, column 2 of an 8-wide image
        img.data[i..i + 4].copy_from_slice(&[1, 2, 3, 255]);
        let cut = crop(&img, [0.0, 0.0], [2.0, 1.0, 2.0, 1.0]).unwrap();
        assert_eq!((cut.width, cut.height), (2, 1));
        assert_eq!(&cut.data[..3], &[1, 2, 3]);
        assert!(crop(&img, [0.0, 0.0], [100.0, 100.0, 4.0, 4.0]).is_err());
        let small = downscale(solid(3840, 2160, 90, 90, 90), MAX_WIDTH);
        assert_eq!((small.width, small.height), (1920, 1080));
        let (pixels, _) = small.data.as_chunks::<4>();
        assert!(pixels.iter().all(|p| p[..3] == [90, 90, 90]));
        let (stride, rows) = to_bgr24(&solid(3, 2, 1, 2, 3));
        assert_eq!((stride, rows.len()), (9, 18));
        assert_eq!(&rows[..3], &[3, 2, 1]);
    }

    #[test]
    fn private_mode_composites_only_the_kept_rects() {
        let window = solid(10, 10, 0, 0, 255); // red
        let region = [0.0, 0.0, 20.0, 20.0];
        let img = composite(
            region,
            &[Layer {
                image: &window,
                origin: [0.0, 0.0],
                keep: [0.0, 0.0, 10.0, 10.0],
            }],
        );
        assert_eq!((img.width, img.height), (20, 20));
        assert_eq!(&img.data[..3], &[0, 0, 255], "kept window");
        let outside = (5 * 20 + 15) * 4;
        assert_eq!(&img.data[outside..outside + 3], &[0, 0, 0], "everything else is black");
        assert_eq!(img.data[outside + 3], 255, "and opaque");
    }

    struct Script {
        name: &'static str,
        available: bool,
        answers: Vec<Result<Image, String>>,
        given: usize,
    }

    impl Script {
        fn new(name: &'static str, answers: Vec<Result<Image, String>>) -> Script {
            Script { name, available: true, answers, given: 0 }
        }
    }

    impl Rung for Script {
        fn name(&self) -> &'static str {
            self.name
        }
        fn available(&self) -> bool {
            self.available
        }
        fn grab(&mut self) -> Result<Image, String> {
            let answer = self
                .answers
                .get(self.given)
                .cloned()
                .unwrap_or_else(|| self.answers.last().cloned().unwrap_or(Err("no answer".into())));
            self.given += 1;
            answer
        }
    }

    #[test]
    fn the_ladder_never_returns_a_dead_frame() {
        let black = solid(16, 12, 0, 0, 0);
        let mut ladder = Ladder::new(vec![
            Script::new("top", vec![Ok(black)]),
            Script::new("next", vec![Ok(white())]),
        ]);
        let img = ladder.grab().unwrap();
        assert_eq!(img, white());
        let stats = ladder.stats();
        assert_eq!((stats.rungs[0].attempts, stats.rungs[0].dead), (1, 1));
        assert_eq!((stats.rungs[1].attempts, stats.demotions), (1, 1));
        assert_eq!(ladder.current(), "next");
        // The rung that served is tried first next time, and the dead one is
        // not asked again while the good one keeps working.
        ladder.grab().unwrap();
        assert_eq!(ladder.stats().rungs[0].attempts, 1);
        assert_eq!(ladder.stats().rungs[1].attempts, 2);
    }

    #[test]
    fn a_rung_that_is_unavailable_is_skipped_without_an_attempt() {
        let mut gone = Script::new("dxgi", vec![Ok(white())]);
        gone.available = false;
        let mut ladder = Ladder::new(vec![gone, Script::new("bitblt", vec![Ok(white())])]);
        ladder.grab().unwrap();
        assert_eq!(ladder.stats().rungs[0].attempts, 0);
        assert_eq!(ladder.current(), "bitblt");
    }

    #[test]
    fn every_rung_failing_names_each_reason() {
        let mut ladder = Ladder::new(vec![
            Script::new("dxgi", vec![Err("device lost".into())]),
            Script::new("bitblt", vec![Ok(solid(8, 8, 0, 0, 0))]),
        ]);
        let err = ladder.grab().unwrap_err();
        assert!(err.contains("dxgi: device lost"), "{err}");
        assert!(err.contains("bitblt: dead frame"), "{err}");
        assert_eq!(ladder.stats().rungs[0].errors, 1);
        assert_eq!(ladder.stats().rungs[1].dead, 1);
    }

    #[test]
    fn the_top_rung_is_tried_again_after_good_frames_below_it() {
        let mut ladder = Ladder::new(vec![
            Script::new("top", vec![Err("busy".into()), Ok(white())]),
            Script::new("next", vec![Ok(white())]),
        ])
        .with_reprobe(2);
        ladder.grab().unwrap(); // top fails, next serves
        assert_eq!(ladder.current(), "next");
        ladder.grab().unwrap(); // next again; two good frames reached
        assert_eq!(ladder.stats().reprobes, 1);
        ladder.grab().unwrap(); // the top is tried first again, and works
        assert_eq!(ladder.stats().rungs[0].attempts, 2);
        assert_eq!(ladder.current(), "top");
    }

    fn pixel(img: &Image, x: u32, y: u32) -> [u8; 4] {
        let i = (y as usize * img.width as usize + x as usize) * 4;
        [img.data[i], img.data[i + 1], img.data[i + 2], img.data[i + 3]]
    }

    #[test]
    fn a_blackout_paints_exactly_the_rects_it_is_given() {
        // A 16x12 white frame whose top-left pixel is at (100, 200) on screen.
        let img = solid(16, 12, 255, 255, 255);
        let out = blackout(&img, [100.0, 200.0, 16.0, 12.0], &[[104.0, 204.0, 4.0, 4.0]]);
        assert_eq!(pixel(&out, 4, 4), [0, 0, 0, 255], "its first pixel, at local 4,4");
        assert_eq!(pixel(&out, 7, 7), [0, 0, 0, 255], "its last pixel, at local 7,7");
        assert_eq!(pixel(&out, 3, 3), [255, 255, 255, 255], "one pixel before it");
        assert_eq!(pixel(&out, 8, 8), [255, 255, 255, 255], "one pixel past its far edge");
        // Nothing to redact is the frame itself, unchanged.
        assert_eq!(blackout(&img, [100.0, 200.0, 16.0, 12.0], &[]), img);
        // A window hanging off the display blacks only the part on it, from
        // either edge.
        let past = blackout(&img, [100.0, 200.0, 16.0, 12.0], &[[110.0, 200.0, 100.0, 12.0]]);
        assert_eq!(pixel(&past, 15, 5), [0, 0, 0, 255], "the part past the right edge");
        assert_eq!(pixel(&past, 9, 5), [255, 255, 255, 255], "the part before it");
        let before = blackout(&img, [100.0, 200.0, 16.0, 12.0], &[[90.0, 200.0, 15.0, 12.0]]);
        assert_eq!(pixel(&before, 0, 0), [0, 0, 0, 255], "the part inside the left edge");
        assert_eq!(pixel(&before, 5, 0), [255, 255, 255, 255], "the part after it");
    }
}
