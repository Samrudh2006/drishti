//! Planned events to Linux input operations, and the rule that keeps background
//! mode away from the pointer and the keyboard.
//!
//! Two backends post these operations - XTest on X11 and the RemoteDesktop
//! portal on Wayland - and they must agree on the sequence, so the sequence is
//! decided once here and both consume the same `Op` list.
//!
//! Background mode is the exception, and it is a refusal rather than a quiet
//! no-op: on Linux it acts only through AT-SPI on the bound target's elements
//! (`press #N`, `type #N`, `focus #N`). A plan that asks for a coordinate there
//! would move the user's real pointer while claiming to stay inside one app, so
//! it is refused with a message that names the commands that do work.

use freefall_client_core::backend::Input;
use freefall_client_core::lines::Button;
use freefall_client_core::plan::PlannedEvent;
use freefall_client_core::privacy::TargetBinding;
use freefall_client_core::protocol::Mode;

use crate::keysyms;

/// One thing a backend posts, in the order the plan asked for it.
#[derive(Debug, Clone, PartialEq)]
pub enum Op {
    /// Absolute pointer position in global points (X11 root pixels).
    Motion {
        x: f64,
        y: f64,
    },
    Button {
        button: Button,
        press: bool,
    },
    /// An X core scroll button (4 to 7), `count` press-and-release pairs.
    Scroll {
        x_button: u8,
        count: u32,
    },
    Key {
        keysym: u32,
        press: bool,
    },
    Sleep {
        ms: u64,
    },
}

/// A character as the two operations that type it.
fn typed(keysym: u32) -> [Op; 2] {
    [Op::Key { keysym, press: true }, Op::Key { keysym, press: false }]
}

/// The plan as operations, in plan order.
///
/// An error here is a plan the client cannot post at all - a key name Linux has
/// no keysym for, a control character in text - so nothing is posted rather
/// than the part before the bad event: half a plan is a screen in a state the
/// plan did not describe.
pub fn ops(events: &[PlannedEvent]) -> Result<Vec<Op>, String> {
    let mut out = Vec::new();
    for event in events {
        match event {
            PlannedEvent::MouseMove { x, y } => out.push(Op::Motion { x: *x, y: *y }),
            PlannedEvent::MouseDown { button } => out.push(Op::Button {
                button: *button,
                press: true,
            }),
            PlannedEvent::MouseUp { button } => out.push(Op::Button {
                button: *button,
                press: false,
            }),
            PlannedEvent::Scroll { dx, dy } => {
                for (x_button, count) in keysyms::scroll_buttons(*dx, *dy) {
                    out.push(Op::Scroll { x_button, count });
                }
            }
            PlannedEvent::KeyDown { key } => out.push(Op::Key {
                keysym: keysyms::keysym(key)?,
                press: true,
            }),
            PlannedEvent::KeyUp { key } => out.push(Op::Key {
                keysym: keysyms::keysym(key)?,
                press: false,
            }),
            PlannedEvent::Unicode { text } => {
                for c in text.chars() {
                    let keysym = keysyms::char_keysym(c).ok_or("bad_command: control character in text")?;
                    out.extend(typed(keysym));
                }
            }
            PlannedEvent::Sleep { ms } => out.push(Op::Sleep { ms: *ms }),
        }
    }
    Ok(out)
}

pub const BACKGROUND_REFUSAL: &str = "bad_command: background mode on Linux acts on elements only (press #N, type #N, focus #N); pointer and keys need drive mode";

/// The input side of every mode that posts nothing, and of a drive session that
/// was never given a backend: the refusal, not a silent success.
pub struct ElementsOnly;

impl Input for ElementsOnly {
    fn name(&self) -> &'static str {
        "at-spi"
    }

    fn post(
        &mut self,
        _events: &[PlannedEvent],
        mode: Mode,
        _target: Option<TargetBinding>,
    ) -> Result<&'static str, String> {
        match mode {
            Mode::Background => Err(BACKGROUND_REFUSAL.into()),
            Mode::Drive => Err("bad_command: drive mode was not set up for this session".into()),
            Mode::DryRun | Mode::Guide => Err("bad_command: this mode posts nothing".into()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_plan_becomes_operations_in_plan_order() {
        let events = vec![
            PlannedEvent::MouseMove { x: 10.5, y: 20.5 },
            PlannedEvent::MouseDown { button: Button::Left },
            PlannedEvent::MouseUp { button: Button::Left },
            PlannedEvent::Scroll { dx: 0, dy: 2 },
            PlannedEvent::KeyDown { key: "ctrl".into() },
            PlannedEvent::KeyUp { key: "ctrl".into() },
            PlannedEvent::Unicode { text: "é\n".into() },
            PlannedEvent::Sleep { ms: 5 },
        ];
        let ops = ops(&events).unwrap();
        assert_eq!(ops[0], Op::Motion { x: 10.5, y: 20.5 });
        assert_eq!(
            ops[1],
            Op::Button {
                button: Button::Left,
                press: true
            }
        );
        assert_eq!(
            ops[2],
            Op::Button {
                button: Button::Left,
                press: false
            }
        );
        assert_eq!(ops[3], Op::Scroll { x_button: 5, count: 2 });
        assert_eq!(
            ops[4],
            Op::Key {
                keysym: 0xffe3,
                press: true
            }
        );
        assert_eq!(
            ops[5],
            Op::Key {
                keysym: 0xffe3,
                press: false
            }
        );
        assert_eq!(
            &ops[6..10],
            &[
                Op::Key {
                    keysym: 0xe9,
                    press: true
                },
                Op::Key {
                    keysym: 0xe9,
                    press: false
                },
                Op::Key {
                    keysym: 0xff0d,
                    press: true
                },
                Op::Key {
                    keysym: 0xff0d,
                    press: false
                },
            ],
            "one character is a press and a release, in that order"
        );
        assert_eq!(ops[10], Op::Sleep { ms: 5 });
        assert_eq!(ops.len(), 11);
    }

    #[test]
    fn a_plan_that_cannot_be_posted_posts_nothing() {
        let half = vec![
            PlannedEvent::MouseMove { x: 1.0, y: 1.0 },
            PlannedEvent::KeyDown { key: "hyper".into() },
        ];
        assert!(ops(&half).is_err(), "an unpostable key fails the whole plan");
        assert!(ops(&[PlannedEvent::Unicode { text: "\u{7}".into() }]).is_err());
    }

    #[test]
    fn background_mode_refuses_coordinates_and_names_what_works() {
        let mut input = ElementsOnly;
        let refusal = input.post(&[PlannedEvent::MouseMove { x: 1.0, y: 1.0 }], Mode::Background, None);
        assert_eq!(refusal, Err(BACKGROUND_REFUSAL.into()));
        for command in ["press #N", "type #N", "focus #N"] {
            assert!(
                BACKGROUND_REFUSAL.contains(command),
                "the refusal has to name a command that works: {command}"
            );
        }
    }

    #[test]
    fn every_other_mode_says_why_it_posted_nothing() {
        let mut input = ElementsOnly;
        assert!(input.post(&[], Mode::Guide, None).is_err());
        assert!(input.post(&[], Mode::DryRun, None).is_err());
        assert!(input.post(&[], Mode::Drive, None).unwrap_err().contains("drive mode"));
        assert_eq!(input.name(), "at-spi");
    }
}
