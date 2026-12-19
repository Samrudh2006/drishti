//! The user's own input, watched without consuming it, for the core runner's
//! `RunHooks.user_events`.
//!
//! X11: XInput2 raw events on the root window, so every key, button and motion
//! arrives whatever window has focus. Events that came from an XTest device
//! are the agent's own, because drive mode posts through XTest; they carry
//! `EVENT_TAG` and the arbiter ignores them. That tag is the whole reason this
//! module exists in the shape it has: without it the client would read its own
//! typing as the user taking over.
//!
//! Wayland: a client cannot see global keys at all. The GlobalShortcuts portal
//! binds one stop shortcut that the user confirms in the compositor, and any
//! activation of it stops everything.
//!
//! The OS side runs on its own thread and sends here through a channel, so
//! nothing in this file touches X, D-Bus or a portal.

use std::sync::mpsc::{channel, Receiver, Sender, TryRecvError};
use std::time::Instant;

use freefall_client_core::safety::{UserEvent, UserEventKind, EVENT_TAG};

/// XInput2 raw event types (XI2.h). Only these five are watched; anything else
/// the device sends is dropped rather than guessed at.
pub const XI_RAW_KEY_PRESS: u16 = 13;
pub const XI_RAW_KEY_RELEASE: u16 = 14;
pub const XI_RAW_BUTTON_PRESS: u16 = 15;
pub const XI_RAW_BUTTON_RELEASE: u16 = 16;
pub const XI_RAW_MOTION: u16 = 17;

/// X core scroll "buttons": 4 up, 5 down, 6 left, 7 right.
const SCROLL_BUTTONS: std::ops::RangeInclusive<u32> = 4..=7;

/// One raw XI2 event as a user event, tagged with the device that sent it.
///
/// `escape` are the keycodes that carry the Escape keysym and `xtest` the XTest
/// slave device ids; both are read from the X connection before the first
/// event, because neither can be answered from the event itself.
pub fn from_raw(evtype: u16, detail: u32, sourceid: u16, escape: &[u32], xtest: &[u16], t: f64) -> Option<UserEvent> {
    let kind = match evtype {
        XI_RAW_KEY_PRESS => UserEventKind::KeyDown {
            escape: escape.contains(&detail),
        },
        XI_RAW_KEY_RELEASE => UserEventKind::KeyUp,
        // A scroll is one press carrying a count, so its release half is not a
        // second event; counting both would double every scroll the user makes.
        XI_RAW_BUTTON_PRESS | XI_RAW_BUTTON_RELEASE if SCROLL_BUTTONS.contains(&detail) => {
            if evtype == XI_RAW_BUTTON_RELEASE {
                return None;
            }
            UserEventKind::Scroll
        }
        XI_RAW_BUTTON_PRESS => UserEventKind::MouseDown,
        XI_RAW_BUTTON_RELEASE => UserEventKind::MouseUp,
        XI_RAW_MOTION => UserEventKind::MouseMove,
        _ => return None,
    };
    let tag = if xtest.contains(&sourceid) { EVENT_TAG } else { 0 };
    Some(UserEvent { kind, tag, t })
}

/// XTest devices are named "Virtual core XTEST pointer" / "... keyboard".
pub fn is_xtest_device(name: &str) -> bool {
    name.contains("XTEST")
}

/// Shortcut id bound through the GlobalShortcuts portal.
pub const STOP_SHORTCUT_ID: &str = "freefall-stop";
pub const STOP_SHORTCUT_TRIGGER: &str = "LOGO+Escape";

/// What the OS side sends to the session.
#[derive(Debug, Clone, PartialEq)]
pub enum Signal {
    /// A key, button or pointer event. Esc twice and user takeover are the
    /// core arbiter's call, not this thread's.
    User(UserEvent),
    /// The stop shortcut: stop everything at once.
    Stop,
}

/// The portal reports every shortcut activation by id; only ours is a stop.
pub fn shortcut_activated(id: &str) -> Option<Signal> {
    (id == STOP_SHORTCUT_ID).then_some(Signal::Stop)
}

/// The stop shortcut counts only when the compositor says which keys trigger
/// it (`trigger_description` from BindShortcuts). A binding the user never
/// confirmed, or one with no keys, is no way to stop the agent.
pub fn bound_trigger(shortcuts: &[(String, String)]) -> Result<String, String> {
    shortcuts
        .iter()
        .find_map(|(id, trigger)| {
            (id == STOP_SHORTCUT_ID && !trigger.trim().is_empty()).then(|| trigger.trim().to_string())
        })
        .ok_or_else(|| "the compositor bound no keys to the stop shortcut".into())
}

/// Two Escape presses at the same instant: the core arbiter's "Esc twice",
/// which is how a stop reaches the session through `RunHooks.user_events`.
pub fn stop_events(t: f64) -> [UserEvent; 2] {
    let escape = UserEvent {
        kind: UserEventKind::KeyDown { escape: true },
        tag: 0,
        t,
    };
    [escape; 2]
}

/// Where a monitor's events come from, which is also what it can report.
#[derive(Debug)]
enum Link {
    /// The OS side is running on its own thread.
    Thread(Receiver<Signal>),
    /// No OS side: nothing can arrive, and - the reason this is a variant and
    /// not an empty channel - nothing can be reported as having died either.
    Silent,
}

/// The session's end of the monitor thread.
///
/// A thread that dies (lost X connection, portal closed) is reported as a stop,
/// because otherwise the user would have no way left to stop the agent. That
/// report happens once: repeating it would keep killing plans the user already
/// stopped.
#[derive(Debug)]
pub struct ChannelMonitor {
    link: Link,
    start: Instant,
    ended: bool,
}

impl ChannelMonitor {
    pub fn new() -> (ChannelMonitor, Sender<Signal>) {
        let (tx, rx) = channel();
        (
            ChannelMonitor {
                link: Link::Thread(rx),
                start: Instant::now(),
                ended: false,
            },
            tx,
        )
    }

    /// A monitor with no OS side, for the modes that post nothing (dry-run,
    /// Guide) when no real monitor could start.
    pub fn idle() -> ChannelMonitor {
        ChannelMonitor {
            link: Link::Silent,
            start: Instant::now(),
            ended: false,
        }
    }

    fn elapsed(&self) -> f64 {
        self.start.elapsed().as_secs_f64()
    }

    /// Events since the last call, for `RunHooks.user_events`. Never blocks.
    pub fn drain(&mut self) -> Vec<UserEvent> {
        let mut events = Vec::new();
        let mut disconnected = false;
        if let Link::Thread(rx) = &self.link {
            loop {
                match rx.try_recv() {
                    Ok(Signal::User(event)) => events.push(event),
                    Ok(Signal::Stop) => events.extend(stop_events(self.elapsed())),
                    Err(TryRecvError::Empty) => break,
                    Err(TryRecvError::Disconnected) => {
                        disconnected = true;
                        break;
                    }
                }
            }
        }
        if disconnected && !self.ended {
            self.ended = true;
            events.extend(stop_events(self.elapsed()));
        }
        events
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use freefall_client_core::safety::{Decision, InputArbiter};

    #[test]
    fn raw_events_map_and_xtest_is_tagged() {
        let escape = [9];
        let key = from_raw(XI_RAW_KEY_PRESS, 9, 3, &escape, &[4, 5], 1.0).unwrap();
        assert_eq!((key.kind, key.tag), (UserEventKind::KeyDown { escape: true }, 0));
        let ours = from_raw(XI_RAW_KEY_PRESS, 9, 5, &escape, &[4, 5], 1.0).unwrap();
        assert_eq!(ours.tag, EVENT_TAG, "the agent's own typing is tagged");
        assert_eq!(
            from_raw(XI_RAW_KEY_PRESS, 38, 3, &escape, &[], 1.0).unwrap().kind,
            UserEventKind::KeyDown { escape: false }
        );
        assert_eq!(
            from_raw(XI_RAW_BUTTON_PRESS, 1, 3, &escape, &[], 1.0).unwrap().kind,
            UserEventKind::MouseDown
        );
        assert_eq!(
            from_raw(XI_RAW_BUTTON_RELEASE, 1, 3, &escape, &[], 1.0).unwrap().kind,
            UserEventKind::MouseUp
        );
        assert_eq!(
            from_raw(XI_RAW_MOTION, 0, 3, &escape, &[], 1.0).unwrap().kind,
            UserEventKind::MouseMove
        );
        assert_eq!(
            from_raw(2, 0, 3, &escape, &[], 1.0),
            None,
            "an unwatched type is dropped"
        );
        assert!(is_xtest_device("Virtual core XTEST keyboard"));
        assert!(!is_xtest_device("AT Translated Set 2 keyboard"));
    }

    #[test]
    fn a_scroll_is_one_event_not_two() {
        for button in 4..=7 {
            assert_eq!(
                from_raw(XI_RAW_BUTTON_PRESS, button, 3, &[], &[], 1.0).unwrap().kind,
                UserEventKind::Scroll
            );
            assert_eq!(
                from_raw(XI_RAW_BUTTON_RELEASE, button, 3, &[], &[], 1.0),
                None,
                "the release half of scroll button {button} is not a second event"
            );
        }
    }

    fn kills(events: &[UserEvent], arbiter: &mut InputArbiter) -> bool {
        events.iter().any(|e| arbiter.observe(*e, true) == Decision::KillAll)
    }

    #[test]
    fn a_stop_or_a_dead_thread_is_esc_twice_to_the_core() {
        let (mut monitor, tx) = ChannelMonitor::new();
        assert!(monitor.drain().is_empty());
        let user = from_raw(XI_RAW_KEY_PRESS, 38, 3, &[9], &[], 0.1).unwrap();
        tx.send(Signal::User(user)).unwrap();
        assert_eq!(monitor.drain(), vec![user]);

        // A single real Esc earlier does not change what the stop does.
        let mut arbiter = InputArbiter::new();
        assert!(!kills(
            &[UserEvent {
                kind: UserEventKind::KeyDown { escape: true },
                tag: 0,
                t: 99.0
            }],
            &mut arbiter
        ));
        tx.send(shortcut_activated(STOP_SHORTCUT_ID).unwrap()).unwrap();
        assert!(
            kills(&monitor.drain(), &mut arbiter),
            "the stop shortcut stops everything"
        );
        assert_eq!(shortcut_activated("other"), None);

        drop(tx);
        assert!(
            kills(&monitor.drain(), &mut InputArbiter::new()),
            "a dead monitor stops everything"
        );
        assert!(monitor.drain().is_empty(), "a dead monitor is reported once");
    }

    #[test]
    fn an_idle_monitor_never_reports_a_stop() {
        let mut monitor = ChannelMonitor::idle();
        for _ in 0..5 {
            assert!(monitor.drain().is_empty(), "no disconnect, no Esc twice");
        }
    }

    #[test]
    fn the_stop_shortcut_needs_keys_the_compositor_bound() {
        let s = |id: &str, trigger: &str| (id.to_string(), trigger.to_string());
        assert_eq!(
            bound_trigger(&[s(STOP_SHORTCUT_ID, "Super+Escape")]),
            Ok("Super+Escape".into())
        );
        assert!(
            bound_trigger(&[s(STOP_SHORTCUT_ID, "  ")]).is_err(),
            "no keys is no stop"
        );
        assert!(
            bound_trigger(&[s("other", "Ctrl+Q")]).is_err(),
            "someone else's shortcut"
        );
        assert!(bound_trigger(&[]).is_err());
    }
}
