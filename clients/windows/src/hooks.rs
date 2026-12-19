//! Low-level keyboard and mouse hook data to the core's user events, pure.
//!
//! `win::monitor` installs WH_KEYBOARD_LL and WH_MOUSE_LL on a thread of its
//! own, never swallows an event (always CallNextHookEx), and feeds these
//! conversions to the session: Esc twice stops everything, other user input
//! while the agent works takes over.
//!
//! The agent's own SendInput records carry `EVENT_TAG` in dwExtraInfo, so the
//! arbiter ignores them. Input injected by any other program carries another
//! tag and counts as the user's, which is the safe side. Background mode posts
//! window messages that never pass through these hooks.

use std::collections::BTreeSet;

use freefall_client_core::safety::{UserEvent, UserEventKind};

pub const WM_KEYDOWN: u32 = 0x0100;
pub const WM_KEYUP: u32 = 0x0101;
pub const WM_SYSKEYDOWN: u32 = 0x0104;
pub const WM_SYSKEYUP: u32 = 0x0105;
pub const WM_MOUSEMOVE: u32 = 0x0200;
pub const WM_LBUTTONDOWN: u32 = 0x0201;
pub const WM_LBUTTONUP: u32 = 0x0202;
pub const WM_RBUTTONDOWN: u32 = 0x0204;
pub const WM_RBUTTONUP: u32 = 0x0205;
pub const WM_MBUTTONDOWN: u32 = 0x0207;
pub const WM_MBUTTONUP: u32 = 0x0208;
pub const WM_MOUSEWHEEL: u32 = 0x020A;
pub const WM_XBUTTONDOWN: u32 = 0x020B;
pub const WM_XBUTTONUP: u32 = 0x020C;
pub const WM_MOUSEHWHEEL: u32 = 0x020E;
pub const VK_ESCAPE: u32 = 0x1B;

/// What a GetMessageW return value means for a message loop: a message to
/// dispatch (non-zero), WM_QUIT (0), or an error (-1). Treating -1 as a
/// message, as `BOOL::as_bool` does, spins the loop forever.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Pumped {
    Message,
    Quit,
    Failed,
}

pub fn pumped(get_message: i32) -> Pumped {
    match get_message {
        0 => Pumped::Quit,
        -1 => Pumped::Failed,
        _ => Pumped::Message,
    }
}

/// Which keys are down, so a held key can be told from a pressed one.
///
/// Windows sends WM_KEYDOWN again every auto-repeat interval while a key is
/// held, and nothing in KBDLLHOOKSTRUCT says so: the only sign of a repeat is
/// that the key was already down. Without this, holding Esc for a moment looks
/// like Esc pressed several times, and one held key stops the session. The
/// session's "Esc twice" means two presses, so the second event of a hold must
/// not reach it.
#[derive(Debug, Default)]
pub struct KeysDown {
    down: BTreeSet<u32>,
}

impl KeysDown {
    pub fn new() -> Self {
        KeysDown::default()
    }
    /// Record a key event; true when this is a repeat of a key already down.
    pub fn repeat(&mut self, vk: u32, down: bool) -> bool {
        if down {
            !self.down.insert(vk)
        } else {
            self.down.remove(&vk);
            false
        }
    }
    pub fn held(&self) -> usize {
        self.down.len()
    }
    /// Forget every key. Called when the hooks are lost: nothing is held in
    /// this process's view any more, and a stale entry would swallow the next
    /// real press.
    pub fn clear(&mut self) {
        self.down.clear();
    }
}

/// When the hook thread dies, Esc twice can no longer be seen: the session
/// stops as if the user pressed it (fail-safe), and the run ends.
pub fn hooks_lost(t: f64) -> [UserEvent; 2] {
    let esc = |t| UserEvent {
        kind: UserEventKind::KeyDown { escape: true },
        tag: 0,
        t,
    };
    [esc(t), esc(t + 0.01)]
}

/// KBDLLHOOKSTRUCT fields to an event. `extra` is dwExtraInfo, `repeat` comes
/// from [`KeysDown`]: an auto-repeat is not a press.
pub fn keyboard(wparam: u32, vk: u32, extra: usize, t: f64, repeat: bool) -> Option<UserEvent> {
    let kind = match wparam {
        WM_KEYDOWN | WM_SYSKEYDOWN if repeat => return None,
        WM_KEYDOWN | WM_SYSKEYDOWN => UserEventKind::KeyDown {
            escape: vk == VK_ESCAPE,
        },
        WM_KEYUP | WM_SYSKEYUP => UserEventKind::KeyUp,
        _ => return None,
    };
    Some(UserEvent {
        kind,
        tag: extra as i64,
        t,
    })
}

/// MSLLHOOKSTRUCT fields to an event. `extra` is dwExtraInfo.
pub fn mouse(wparam: u32, extra: usize, t: f64) -> Option<UserEvent> {
    let kind = match wparam {
        WM_MOUSEMOVE => UserEventKind::MouseMove,
        WM_LBUTTONDOWN | WM_RBUTTONDOWN | WM_MBUTTONDOWN | WM_XBUTTONDOWN => UserEventKind::MouseDown,
        WM_LBUTTONUP | WM_RBUTTONUP | WM_MBUTTONUP | WM_XBUTTONUP => UserEventKind::MouseUp,
        WM_MOUSEWHEEL | WM_MOUSEHWHEEL => UserEventKind::Scroll,
        _ => return None,
    };
    Some(UserEvent {
        kind,
        tag: extra as i64,
        t,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::keys::EXTRA_INFO;
    use freefall_client_core::safety::{Decision, InputArbiter};

    #[test]
    fn user_escape_twice_kills_and_agent_input_is_ignored() {
        let mut a = InputArbiter::new();
        let esc = |t| keyboard(WM_KEYDOWN, VK_ESCAPE, 0, t, false).unwrap();
        assert_eq!(a.observe(esc(0.0), true), Decision::Interrupt);
        assert_eq!(a.observe(esc(0.4), true), Decision::KillAll);
        // The agent's own Esc (tagged) never counts toward Esc twice.
        let mut a = InputArbiter::new();
        let ours = |t| keyboard(WM_KEYDOWN, VK_ESCAPE, EXTRA_INFO, t, false).unwrap();
        assert_eq!(a.observe(ours(0.0), true), Decision::Ignore);
        assert_eq!(a.observe(ours(0.1), true), Decision::Ignore);
        assert!(!a.kill.stopped());
    }

    #[test]
    fn a_held_escape_is_one_press_not_two() {
        let mut keys = KeysDown::new();
        let mut a = InputArbiter::new();
        // Down, then the auto-repeats Windows sends while it is held.
        let mut events = Vec::new();
        for t in [0.0, 0.03, 0.06, 0.09, 0.12] {
            let repeat = keys.repeat(VK_ESCAPE, true);
            if let Some(e) = keyboard(WM_KEYDOWN, VK_ESCAPE, 0, t, repeat) {
                events.push(a.observe(e, true));
            }
        }
        assert_eq!(events, [Decision::Interrupt], "a held Esc interrupts once and does not kill");
        assert!(!a.kill.stopped());
        // Release, press again: that is the second press, and it kills.
        keys.repeat(VK_ESCAPE, false);
        assert_eq!(keyboard(WM_KEYUP, VK_ESCAPE, 0, 0.5, false).unwrap().kind, UserEventKind::KeyUp);
        let repeat = keys.repeat(VK_ESCAPE, true);
        let second = keyboard(WM_KEYDOWN, VK_ESCAPE, 0, 0.6, repeat).unwrap();
        assert_eq!(a.observe(second, true), Decision::KillAll);
        assert_eq!(keys.held(), 1, "the second press is still down until it is released");
        keys.clear();
        assert_eq!(keys.held(), 0);
    }

    #[test]
    fn a_failed_message_loop_stops_instead_of_spinning() {
        assert_eq!(pumped(1), Pumped::Message);
        assert_eq!(pumped(0), Pumped::Quit);
        assert_eq!(pumped(-1), Pumped::Failed, "-1 is an error, not a message");
        let mut a = InputArbiter::new();
        let d: Vec<Decision> = hooks_lost(5.0).into_iter().map(|e| a.observe(e, false)).collect();
        assert_eq!(d.last(), Some(&Decision::KillAll), "losing the hooks stops the session");
    }

    #[test]
    fn user_clicks_take_over_and_unknown_messages_are_skipped() {
        let mut a = InputArbiter::new();
        assert_eq!(
            a.observe(mouse(WM_LBUTTONDOWN, 0, 1.0).unwrap(), true),
            Decision::Interrupt
        );
        assert_eq!(
            a.observe(mouse(WM_LBUTTONDOWN, EXTRA_INFO, 1.1).unwrap(), true),
            Decision::Ignore
        );
        assert_eq!(
            keyboard(WM_SYSKEYDOWN, 0x12, 0, 0.0, false).unwrap().kind,
            UserEventKind::KeyDown { escape: false }
        );
        assert_eq!(mouse(WM_MOUSEHWHEEL, 0, 0.0).unwrap().kind, UserEventKind::Scroll);
        assert!(mouse(0x0999, 0, 0.0).is_none());
        assert!(keyboard(0x0999, VK_ESCAPE, 0, 0.0, false).is_none());
    }
}
