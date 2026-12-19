//! What the xdg-desktop-portal promises, as rules instead of calls: which
//! source a session asks for, where its answer will arrive, what a response
//! code means, and what a stream's bounds are. The D-Bus calls themselves are
//! in `portal_dbus`; this file is the part that can be tested on a machine with
//! no portal and no Wayland session at all.
//!
//! Three portals matter to a Wayland session:
//!
//! - ScreenCast. Full screen is a monitor source; Private mode is a window
//!   source, so the compositor streams that one window and nothing else. The
//!   user picks the source in the compositor's dialog - the client cannot pick
//!   for them, which is the point of asking the portal rather than the screen.
//! - RemoteDesktop, for drive mode: keyboard and pointer in the same session as
//!   the screencast, so absolute pointer positions map to the stream.
//! - GlobalShortcuts: the stop shortcut, which `monitor` owns.

use freefall_client_core::privacy::{TargetBinding, WindowInfo};

pub const DESTINATION: &str = "org.freedesktop.portal.Desktop";
pub const OBJECT: &str = "/org/freedesktop/portal/desktop";

/// ScreenCast source types, in the portal's numbering.
pub const SOURCE_MONITOR: u32 = 1;
pub const SOURCE_WINDOW: u32 = 2;

/// RemoteDesktop device types. A bitmask, so drive mode asks for both at once.
pub const DEVICE_KEYBOARD: u32 = 1;
pub const DEVICE_POINTER: u32 = 2;

/// ScreenCast cursor mode: drawn into the frames, so the model sees the pointer
/// it is about to click with.
pub const CURSOR_EMBEDDED: u32 = 2;

/// The source to ask for: the whole screen, or in Private mode one window, so
/// the compositor never streams anything the user did not pick.
pub fn source_type(private: bool) -> u32 {
    if private {
        SOURCE_WINDOW
    } else {
        SOURCE_MONITOR
    }
}

/// A sender's unique name as one path segment: the portal drops the leading
/// colon and reads dots as underscores.
fn sender_segment(unique_name: &str) -> String {
    unique_name.trim_start_matches(':').replace('.', "_")
}

/// Where a portal request answers: the sender's unique name, then the handle
/// token the caller chose. Both are the caller's to know, so a client can
/// subscribe before it makes the call and cannot miss the answer.
pub fn request_path(unique_name: &str, token: &str) -> String {
    format!("{OBJECT}/request/{}/{token}", sender_segment(unique_name))
}

/// A Request.Response code. 0 is the user's yes, 1 their no, and anything else
/// is the portal failing; a cancellation is the user's decision rather than an
/// error to retry, so it says so.
pub fn response(code: u32) -> Result<(), String> {
    match code {
        0 => Ok(()),
        1 => Err("the user cancelled the portal dialog".into()),
        _ => Err("the portal request failed".into()),
    }
}

/// One PipeWire stream the portal started.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Stream {
    pub node: u32,
    /// Where the stream sits in the compositor's logical space. A monitor
    /// source has one; a window source is the window.
    pub position: Option<[i32; 2]>,
    pub size: Option<[i32; 2]>,
    pub source_type: Option<u32>,
}

impl Stream {
    /// The size in logical points: what the compositor said, or the frame's own
    /// size when it said nothing. A frame is in pixels and the compositor's
    /// space is in points, which are the same number only at scale 1; the frame
    /// is therefore the fallback, not the answer.
    fn size(&self, frame: Option<[u32; 2]>) -> Option<[i32; 2]> {
        match (self.size, frame) {
            (Some(size), _) => Some(size),
            (None, Some(frame)) => Some([frame[0] as i32, frame[1] as i32]),
            (None, None) => None,
        }
    }

    /// `[x, y, w, h]` in logical points, or nothing when the stream has no
    /// positive size: a zero width would make every click move by nothing.
    pub fn bounds(&self, frame: Option<[u32; 2]>) -> Option<[f64; 4]> {
        let [x, y] = self.position.unwrap_or([0, 0]);
        let [width, height] = self.size(frame)?;
        (width > 0 && height > 0).then_some([x as f64, y as f64, width as f64, height as f64])
    }
}

/// The window list a Wayland session can offer: in Private mode, the one window
/// the user picked for the target, filling the stream.
///
/// Wayland does not say which process owns that window, so the binding is the
/// user's pick and the rect is the whole stream. A monitor source is never a
/// Private-mode window, whatever the target says.
pub fn private_window(stream: &Stream, target: TargetBinding, frame: Option<[u32; 2]>) -> Vec<WindowInfo> {
    match (stream.source_type, stream.bounds(frame)) {
        (Some(SOURCE_WINDOW), Some(bounds)) => vec![WindowInfo {
            owner: target,
            rect: [0.0, 0.0, bounds[2], bounds[3]],
            on_screen: true,
        }],
        _ => Vec::new(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn monitor() -> Stream {
        Stream {
            node: 40,
            position: Some([1920, 0]),
            size: Some([2560, 1440]),
            source_type: Some(SOURCE_MONITOR),
        }
    }

    fn window() -> Stream {
        Stream {
            node: 41,
            position: None,
            size: None,
            source_type: Some(SOURCE_WINDOW),
        }
    }

    #[test]
    fn a_request_answers_on_a_path_the_caller_can_build_first() {
        assert_eq!(
            request_path(":1.42", "ff_1"),
            "/org/freedesktop/portal/desktop/request/1_42/ff_1"
        );
        assert_eq!(
            request_path("1.42", "ff_1"),
            "/org/freedesktop/portal/desktop/request/1_42/ff_1",
            "a name without its colon is the same sender"
        );
    }

    #[test]
    fn a_response_code_says_which_answer_it_was() {
        assert!(response(0).is_ok());
        assert!(
            response(1).unwrap_err().contains("cancelled"),
            "the user's no is not a failure"
        );
        assert!(response(2).is_err());
        assert!(response(9).is_err());
    }

    #[test]
    fn private_mode_asks_for_one_window_and_full_screen_for_a_monitor() {
        assert_eq!(source_type(true), SOURCE_WINDOW);
        assert_eq!(source_type(false), SOURCE_MONITOR);
        assert_eq!(
            DEVICE_KEYBOARD | DEVICE_POINTER,
            3,
            "drive mode asks for both devices at once"
        );
    }

    #[test]
    fn bounds_come_from_the_compositor_or_from_the_frame() {
        assert_eq!(monitor().bounds(None), Some([1920.0, 0.0, 2560.0, 1440.0]));
        assert_eq!(
            monitor().bounds(Some([800, 600])),
            Some([1920.0, 0.0, 2560.0, 1440.0]),
            "a size the compositor gave wins over the frame"
        );
        assert_eq!(window().bounds(None), None, "no size and no frame is no bounds");
        assert_eq!(window().bounds(Some([800, 600])), Some([0.0, 0.0, 800.0, 600.0]));
    }

    #[test]
    fn a_stream_with_no_area_has_no_bounds() {
        let empty = Stream {
            size: Some([0, 1440]),
            ..monitor()
        };
        assert_eq!(empty.bounds(None), None, "a zero width is not a size");
        assert!(private_window(&empty, TargetBinding { pid: 5, start_time: 6 }, None).is_empty());
    }

    #[test]
    fn only_a_window_stream_is_a_private_window() {
        let target = TargetBinding { pid: 5, start_time: 6 };
        assert!(
            private_window(&monitor(), target, None).is_empty(),
            "a monitor stream is never a Private-mode window"
        );
        assert_eq!(
            private_window(&window(), target, Some([800, 600])),
            vec![WindowInfo {
                owner: target,
                rect: [0.0, 0.0, 800.0, 600.0],
                on_screen: true
            }]
        );
    }
}
