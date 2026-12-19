//! Frame pixels to global points, and a parsed line to the OS-neutral events
//! an input backend posts. Dry-run reports these as `observed.planned`.

use std::fmt;

use crate::lines::{Button, Line};

/// How the pixels of one frame map to global points.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Mapping {
    /// Area the frame shows, `[x, y, w, h]` in global points.
    pub region: [f64; 4],
    /// `[width, height]` of the frame in pixels.
    pub frame: [u32; 2],
}

impl Mapping {
    pub fn to_global(&self, px: i64, py: i64) -> Result<(f64, f64), String> {
        let [w, h] = self.frame;
        if px < 0 || py < 0 || px >= w as i64 || py >= h as i64 {
            return Err("bad_command: point outside the frame".into());
        }
        let sx = self.region[2] / w as f64;
        let sy = self.region[3] / h as f64;
        Ok((
            self.region[0] + (px as f64 + 0.5) * sx,
            self.region[1] + (py as f64 + 0.5) * sy,
        ))
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum PlannedEvent {
    MouseMove {
        x: f64,
        y: f64,
    },
    MouseDown {
        button: Button,
    },
    MouseUp {
        button: Button,
    },
    Scroll {
        dx: i64,
        dy: i64,
    },
    KeyDown {
        key: String,
    },
    KeyUp {
        key: String,
    },
    /// Text typed as Unicode (no clipboard, no layout dependence).
    Unicode {
        text: String,
    },
    Sleep {
        ms: u64,
    },
}

impl fmt::Display for PlannedEvent {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let b = |b: &Button| match b {
            Button::Left => "left",
            Button::Right => "right",
            Button::Middle => "middle",
        };
        match self {
            PlannedEvent::MouseMove { x, y } => write!(f, "mouse_move {x:.1} {y:.1}"),
            PlannedEvent::MouseDown { button } => write!(f, "mouse_down {}", b(button)),
            PlannedEvent::MouseUp { button } => write!(f, "mouse_up {}", b(button)),
            PlannedEvent::Scroll { dx, dy } => write!(f, "scroll {dx} {dy}"),
            PlannedEvent::KeyDown { key } => write!(f, "key_down {key}"),
            PlannedEvent::KeyUp { key } => write!(f, "key_up {key}"),
            PlannedEvent::Unicode { text } => write!(f, "unicode {} chars", text.chars().count()),
            PlannedEvent::Sleep { ms } => write!(f, "sleep {ms}"),
        }
    }
}

/// What the agent holds down after the events it posted (drive mode): keys
/// pressed and not released (`hold control`), and mouse buttons. Input
/// backends keep one, leave these out of the "user holds a modifier" check,
/// and let go of all of them on Esc twice, takeover, a failed post and exit.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Held {
    keys: Vec<String>,
    buttons: Vec<Button>,
    /// Where the last posted move went, and where the first held button went
    /// down (global points): a stop lets go there.
    pointer: Option<(f64, f64)>,
    pressed_at: Option<(f64, f64)>,
}

/// `hold mouse right` parses to the key `mouse_right`: that button.
pub fn mouse_button(key: &str) -> Option<Button> {
    match key {
        "mouse_left" => Some(Button::Left),
        "mouse_right" => Some(Button::Right),
        "mouse_middle" => Some(Button::Middle),
        _ => None,
    }
}

fn button_name(b: Button) -> &'static str {
    match b {
        Button::Left => "mouse_left",
        Button::Right => "mouse_right",
        Button::Middle => "mouse_middle",
    }
}

impl Held {
    /// One event that went out (all of its OS records were accepted).
    pub fn apply(&mut self, e: &PlannedEvent) {
        match e {
            PlannedEvent::KeyDown { key } if !self.keys.contains(key) => self.keys.push(key.clone()),
            PlannedEvent::KeyUp { key } => self.keys.retain(|k| k != key),
            PlannedEvent::MouseMove { x, y } => self.pointer = Some((*x, *y)),
            PlannedEvent::MouseDown { button } if !self.buttons.contains(button) => {
                if self.buttons.is_empty() {
                    self.pressed_at = self.pointer;
                }
                self.buttons.push(*button)
            }
            PlannedEvent::MouseUp { button } => {
                self.buttons.retain(|b| b != button);
                if self.buttons.is_empty() {
                    self.pressed_at = None;
                }
            }
            _ => {}
        }
    }
    pub fn is_empty(&self) -> bool {
        self.keys.is_empty() && self.buttons.is_empty()
    }
    pub fn keys(&self) -> &[String] {
        &self.keys
    }
    /// Names for `computer.input.nack` `released` and `client.state` `held`
    /// (the macOS client's names: keys, then mouse_left and friends).
    pub fn names(&self) -> Vec<String> {
        self.keys
            .iter()
            .cloned()
            .chain(self.buttons.iter().map(|b| button_name(*b).to_string()))
            .collect()
    }
    /// Events that let go of everything: buttons up first, then keys up in
    /// the reverse order they went down.
    pub fn release_events(&self) -> Vec<PlannedEvent> {
        self.buttons
            .iter()
            .map(|b| PlannedEvent::MouseUp { button: *b })
            .chain(self.keys.iter().rev().map(|k| PlannedEvent::KeyUp { key: k.clone() }))
            .collect()
    }
    /// What a stop (Esc twice, takeover, a failed post, exit) lets go with:
    /// a held button first moves back to where it went down, since a button
    /// fires where it is released, then everything goes up as in
    /// `release_events`. A `release all` line uses `release_events`: it ends
    /// a drag where the pointer is.
    pub fn let_go_events(&self) -> Vec<PlannedEvent> {
        let back = match self.pressed_at {
            Some((x, y)) if !self.buttons.is_empty() => Some(PlannedEvent::MouseMove { x, y }),
            _ => None,
        };
        back.into_iter().chain(self.release_events()).collect()
    }
    pub fn clear(&mut self) {
        self.keys.clear();
        self.buttons.clear();
        self.pressed_at = None;
    }
    /// The keys this believes it holds and the desktop says are up, by name.
    ///
    /// A hold can end without the agent knowing: the user presses the key the
    /// agent is holding, or a keyboard layout switch drops it. Every later
    /// keystroke then goes out without its modifier - `ctrl+s` becomes `s` -
    /// which is the wrong thing typed rather than an error, so a caller asks
    /// this before it posts and refuses by name when the answer is not empty.
    pub fn lost(&self, is_down: &dyn Fn(&str) -> bool) -> Vec<String> {
        self.keys.iter().filter(|k| !is_down(k)).cloned().collect()
    }
}

/// What a line plans: input events to post, or the reason it posts none here.
///
/// A `Vec` alone could not tell these apart. Element lines and `release all`
/// returned an empty vector, which reads exactly like a line that legitimately
/// planned nothing, so a caller could not tell "this goes through
/// accessibility" from "this planned nothing and I should not post". The enum
/// makes the difference part of the type: `Input` always carries at least one
/// event, and everything else says where it went instead.
#[derive(Debug, Clone, PartialEq)]
pub enum Plan {
    /// Events to post, in order. Never empty.
    Input(Vec<PlannedEvent>),
    /// This line posts no input: it is handled somewhere else, and the text
    /// says where.
    Elsewhere(&'static str),
}

impl Plan {
    /// The events to post, or an empty slice for a line that posts none.
    pub fn events(&self) -> &[PlannedEvent] {
        match self {
            Plan::Input(events) => events,
            Plan::Elsewhere(_) => &[],
        }
    }
    /// Where a line that posts no input went, or `None` for one that posts.
    pub fn elsewhere(&self) -> Option<&'static str> {
        match self {
            Plan::Elsewhere(why) => Some(why),
            Plan::Input(_) => None,
        }
    }
}

/// Events for a pixel line. Element lines go through accessibility instead.
pub fn plan(line: &Line, map: &Mapping) -> Result<Plan, String> {
    use PlannedEvent::*;
    let at = |x, y| map.to_global(x, y).map(|(x, y)| MouseMove { x, y });
    let click = |button: Button, n: u32| (0..n).flat_map(move |_| [MouseDown { button }, MouseUp { button }]);
    let events: Vec<PlannedEvent> = match line {
        Line::Move { x, y } => vec![at(*x, *y)?],
        Line::Click { x, y, button, count } => std::iter::once(at(*x, *y)?).chain(click(*button, *count)).collect(),
        Line::Double { x, y } => std::iter::once(at(*x, *y)?).chain(click(Button::Left, 2)).collect(),
        Line::Drag { x1, y1, x2, y2 } => vec![
            at(*x1, *y1)?,
            MouseDown { button: Button::Left },
            at(*x2, *y2)?,
            MouseUp { button: Button::Left },
        ],
        Line::Scroll { x, y, dx, dy } => vec![at(*x, *y)?, Scroll { dx: *dx, dy: *dy }],
        Line::Type { text } => vec![Unicode { text: text.clone() }],
        Line::Press { keys } => keys
            .iter()
            .map(|k| KeyDown { key: k.clone() })
            .chain(keys.iter().rev().map(|k| KeyUp { key: k.clone() }))
            .collect(),
        Line::Hold { key } => vec![match mouse_button(key) {
            Some(button) => MouseDown { button },
            None => KeyDown { key: key.clone() },
        }],
        // `release all` lets go of what the input backend holds (session).
        Line::Release { key } if key == "all" => {
            return Ok(Plan::Elsewhere("the session releases what it holds"));
        }
        Line::Release { key } => vec![match mouse_button(key) {
            Some(button) => MouseUp { button },
            None => KeyUp { key: key.clone() },
        }],
        Line::Wait { ms } => vec![Sleep { ms: *ms }],
        Line::PressElement { .. } => return Ok(Plan::Elsewhere("an element line goes through accessibility")),
        Line::TypeElement { .. } => return Ok(Plan::Elsewhere("an element line goes through accessibility")),
        Line::FocusElement { .. } => return Ok(Plan::Elsewhere("an element line goes through accessibility")),
        Line::Open { .. } => return Ok(Plan::Elsewhere("opening a target is the session's job")),
        Line::NoInput { .. } => return Ok(Plan::Elsewhere("the line asks for no input")),
    };
    debug_assert!(!events.is_empty(), "an input plan is never empty: {line:?}");
    Ok(Plan::Input(events))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::lines::parse;

    const MAP: Mapping = Mapping {
        region: [100.0, 50.0, 640.0, 400.0],
        frame: [1280, 800],
    };

    fn events(line: &str) -> Vec<PlannedEvent> {
        plan(&parse(line).unwrap(), &MAP).unwrap().events().to_vec()
    }

    #[test]
    fn maps_frame_pixels_into_the_region() {
        assert_eq!(MAP.to_global(0, 0).unwrap(), (100.25, 50.25));
        assert_eq!(MAP.to_global(1279, 799).unwrap(), (739.75, 449.75));
        assert!(MAP.to_global(1280, 0).is_err());
        assert!(MAP.to_global(-1, 0).is_err());
    }

    #[test]
    fn a_stop_lets_go_where_the_button_went_down() {
        let mut h = Held::default();
        for line in ["move 10 72", "hold mouse", "move 70 74"] {
            for e in events(line) {
                h.apply(&e);
            }
        }
        let back = MAP.to_global(10, 72).unwrap();
        assert_eq!(
            h.let_go_events(),
            [
                PlannedEvent::MouseMove { x: back.0, y: back.1 },
                PlannedEvent::MouseUp { button: Button::Left }
            ]
        );
        // A `release all` line ends the drag where the pointer is.
        assert_eq!(h.release_events(), [PlannedEvent::MouseUp { button: Button::Left }]);
        h.apply(&PlannedEvent::MouseUp { button: Button::Left });
        assert!(h.let_go_events().is_empty());
    }

    #[test]
    fn plans_clicks_combos_and_text() {
        let click: Vec<String> = events("click 640 360").iter().map(ToString::to_string).collect();
        assert_eq!(click, ["mouse_move 420.2 230.2", "mouse_down left", "mouse_up left"]);
        let combo: Vec<String> = events("press cmd+shift+t").iter().map(ToString::to_string).collect();
        assert_eq!(
            combo,
            [
                "key_down cmd",
                "key_down shift",
                "key_down t",
                "key_up t",
                "key_up shift",
                "key_up cmd"
            ]
        );
        // The plan never carries typed text into logs, only its length.
        let typed: Vec<String> = events(r#"type "secret words""#).iter().map(ToString::to_string).collect();
        assert_eq!(typed, ["unicode 12 chars"]);
        assert!(plan(&parse("click 5000 5").unwrap(), &MAP).is_err());
    }

    #[test]
    fn held_tracks_holds_and_releases_in_reverse() {
        let mut h = Held::default();
        for line in [
            "hold control",
            "hold shift",
            "press a",
            "hold mouse",
            "hold mouse right",
            "release mouse right",
        ] {
            for e in events(line) {
                h.apply(&e);
            }
        }
        assert_eq!(h.names(), ["control", "shift", "mouse_left"]);
        assert!(
            plan(&parse("release all").unwrap(), &MAP)
                .unwrap()
                .events()
                .is_empty(),
            "the session releases all"
        );
        assert_eq!(
            h.release_events(),
            vec![
                PlannedEvent::MouseUp { button: Button::Left },
                PlannedEvent::KeyUp { key: "shift".into() },
                PlannedEvent::KeyUp { key: "control".into() },
            ]
        );
        h.apply(&PlannedEvent::KeyUp { key: "control".into() });
        assert_eq!(h.keys(), ["shift"]);
        h.clear();
        assert!(h.is_empty() && h.release_events().is_empty());
    }

    /// The four states a held key can be in, as properties: held and down,
    /// held and let go outside Freefall, a modifier released between the down
    /// and the up of the key it modifies, and two holds released out of order.
    #[test]
    fn a_held_key_that_the_desktop_says_is_up_is_named() {
        let mut h = Held::default();
        for e in events("hold control") {
            h.apply(&e);
        }
        assert!(h.lost(&|_| true).is_empty(), "held and down: nothing lost");
        assert_eq!(h.lost(&|k| k != "control"), ["control"]);
        // Two holds, one lost: only the lost one is named.
        for e in events("hold shift") {
            h.apply(&e);
        }
        assert_eq!(h.lost(&|k| k != "shift"), ["shift"], "only the one that is up");
    }

    #[test]
    fn a_modifier_released_between_the_down_and_up_of_its_key_is_a_lost_hold() {
        // hold control, press s, then the user lets go of control: the next
        // keystroke would be a plain s, which is the wrong command typed.
        let mut h = Held::default();
        for line in ["hold control", "press s"] {
            for e in events(line) {
                h.apply(&e);
            }
        }
        assert!(h.keys().contains(&"control".to_string()), "the agent still holds it");
        assert_eq!(
            h.lost(&|k| k != "control"),
            ["control"],
            "the desktop says control is up while the agent believes it holds it"
        );
    }

    #[test]
    fn holds_released_out_of_order_still_go_up_in_reverse() {
        // Pressed control then shift; released shift then control. The up
        // records are the reverse of the down order whatever the plan says,
        // so a chord never leaves a modifier stuck behind the key it modified.
        let mut h = Held::default();
        for line in ["hold control", "hold shift"] {
            for e in events(line) {
                h.apply(&e);
            }
        }
        assert_eq!(
            h.release_events(),
            [
                PlannedEvent::KeyUp { key: "shift".into() },
                PlannedEvent::KeyUp { key: "control".into() }
            ]
        );
        let mut h = Held::default();
        for line in ["hold control", "hold shift", "release shift", "release control"] {
            for e in events(line) {
                h.apply(&e);
            }
        }
        assert!(h.is_empty(), "released in the same order it was pressed: nothing held");
        assert!(h.release_events().is_empty());
    }

    /// Every line kind either plans input or says where it went instead.
    /// This is the test that makes a silent empty plan impossible: a new line
    /// kind that forgets to say either fails here rather than posting nothing.
    #[test]
    fn every_line_kind_says_what_it_plans() {
        let lines = [
            "move 10 10",
            "click 10 10",
            "double 10 10",
            "drag 10 10 20 20",
            "scroll 10 10 -3 5",
            r#"type "hi""#,
            "press cmd+a",
            "hold shift",
            "release shift",
            "release all",
            "wait 40",
            "press #3",
            r#"type #3 "hello""#,
            "focus #3",
            "say hello",
            "open Safari",
        ];
        let mut posted = 0;
        let mut elsewhere = 0;
        for line in lines {
            let parsed = parse(line).unwrap_or_else(|e| panic!("{line}: {e}"));
            let planned = plan(&parsed, &MAP).unwrap_or_else(|e| panic!("{line}: {e}"));
            match &planned {
                Plan::Input(events) => {
                    posted += 1;
                    assert!(!events.is_empty(), "{line} plans an empty input list");
                }
                Plan::Elsewhere(why) => {
                    elsewhere += 1;
                    assert!(!why.is_empty(), "{line} posts nothing and does not say where it went");
                }
            }
        }
        assert_eq!(posted + elsewhere, lines.len());
        assert!(posted >= 10 && elsewhere >= 4, "posted={posted} elsewhere={elsewhere}");
        // The two shapes a caller used to have to guess between, said out loud.
        assert_eq!(
            plan(&parse("release all").unwrap(), &MAP).unwrap().elsewhere(),
            Some("the session releases what it holds")
        );
        assert_eq!(
            plan(&parse("press #3").unwrap(), &MAP).unwrap().elsewhere(),
            Some("an element line goes through accessibility")
        );
        assert!(plan(&parse("click 10 10").unwrap(), &MAP).unwrap().elsewhere().is_none());
    }
}
