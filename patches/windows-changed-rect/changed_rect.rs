// PROPOSED - not compiled here, and not wired into the build.
//
// The Windows client currently sends `changed_rect: None`
// (clients/core/src/session.rs). This is the missing piece: compare the new
// frame with the previous one on 32 px blocks and report the bounding box of
// the blocks that moved, in frame pixels.
//
// The brain already consumes it: brain/loop.py `_small_change` treats a frame
// whose rectangle covers less than `replan_min_area` of the frame as "nothing
// that matters moved", and re-plans when a window appeared or closed. The
// Python twin of this algorithm, with its tests, is src/drishti/changed_rect.py.
//
// Verify with: cargo test -p freefall-client-core

pub const BLOCK: usize = 32;
pub const CELL_THRESHOLD: u8 = 6;

#[derive(Default)]
pub struct ChangedRect {
    previous: Option<Vec<u8>>,
    size: (usize, usize),
}

impl ChangedRect {
    /// `rgba` is BGRA, `w`x`h`. Returns None when there is no previous frame of
    /// the same size (the capture region moved), Some(vec![]) when nothing moved.
    pub fn update(&mut self, rgba: &[u8], w: usize, h: usize) -> Option<Vec<i32>> {
        let stride = w * 4;
        if rgba.len() < stride * h || w < 2 || h < 2 {
            return None;
        }
        let previous = match (&self.previous, self.size) {
            (Some(prev), (pw, ph)) if (pw, ph) == (w, h) => prev,
            _ => {
                self.previous = Some(rgba.to_vec());
                self.size = (w, h);
                return None;
            }
        };
        let bx = (w + BLOCK - 1) / BLOCK;
        let by = (h + BLOCK - 1) / BLOCK;
        let mut min_x = bx;
        let mut min_y = by;
        let mut max_x = 0usize;
        let mut max_y = 0usize;
        let mut any = false;
        for by_i in 0..by {
            for bx_i in 0..bx {
                let mut total: u32 = 0;
                let mut count: u32 = 0;
                let y_end = ((by_i + 1) * BLOCK).min(h);
                let x_end = ((bx_i + 1) * BLOCK).min(w);
                for y in (by_i * BLOCK)..y_end {
                    let row = y * stride;
                    for x in (bx_i * BLOCK)..x_end {
                        let i = row + x * 4;
                        // Luma from BGR; alpha is ignored.
                        let now = (rgba[i] as u32 * 29 + rgba[i + 1] as u32 * 150 + rgba[i + 2] as u32 * 77) >> 8;
                        let was = (previous[i] as u32 * 29 + previous[i + 1] as u32 * 150 + previous[i + 2] as u32 * 77) >> 8;
                        total += now.abs_diff(was);
                        count += 1;
                    }
                }
                if count > 0 && (total / count) as u8 >= CELL_THRESHOLD {
                    any = true;
                    min_x = min_x.min(bx_i);
                    max_x = max_x.max(bx_i);
                    min_y = min_y.min(by_i);
                    max_y = max_y.max(by_i);
                }
            }
        }
        self.previous = Some(rgba.to_vec());
        self.size = (w, h);
        if !any {
            return Some(Vec::new());
        }
        let x0 = (min_x * BLOCK) as i32;
        let y0 = (min_y * BLOCK) as i32;
        let x1 = (((max_x + 1) * BLOCK).min(w)) as i32;
        let y1 = (((max_y + 1) * BLOCK).min(h)) as i32;
        Some(vec![x0, y0, x1 - x0, y1 - y0])
    }
}
