//! Did the action do anything? The difference between "the call returned" and
//! "the effect was seen".
//!
//! A posting call that returns success says Windows accepted a record. It says
//! nothing about whether the click landed on the control, whether the field took
//! the text, or whether the app was busy and dropped it. So every posting line
//! takes a reading of what the target shows before it posts and after, and the
//! result carries what changed. Three answers, and the difference between them
//! is the point:
//!
//! * [`Effect::Changed`] - one named thing differs: focus, caret or the focused
//!   field's text. This is the only answer that counts as an observed effect.
//! * [`Effect::Unchanged`] - the reading was taken and nothing differs. That is
//!   not a failure on its own (a click on a control that does not move focus
//!   changes nothing either), so it is reported and the brain decides.
//! * [`Effect::Unobservable`] - this backend cannot read the target, with the
//!   reason. A backend that says nothing is never counted as an effect: the
//!   tally keeps it apart so the number cannot flatter us.
//!
//! [`Tally`] is where the number lives: attempted, posted, observed, unchanged,
//! unobservable and refused, printed as one line so a run says how much of what
//! it did was seen rather than assumed.

use serde_json::{Value, json};

/// A reading of the target that an input backend can take cheaply: which window
/// has focus, where the caret is, and the text of the focused field when it can
/// be read without touching a password field.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Observed {
    /// The focused window, as the OS names it (a handle on Windows).
    pub focus: Option<u64>,
    /// The caret's rectangle, `[x, y, w, h]`, when there is one.
    pub caret: Option<[i64; 4]>,
    /// The focused field's text. Never read from a password field.
    pub value: Option<String>,
}

/// What a posting line did to the target.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Effect {
    /// Something named changed.
    Changed(&'static str),
    /// The reading was taken and nothing differs.
    Unchanged(&'static str),
    /// This backend cannot see the target, and says why.
    Unobservable(&'static str),
}

impl Effect {
    pub fn as_str(&self) -> &'static str {
        match self {
            Effect::Changed(_) => "changed",
            Effect::Unchanged(_) => "unchanged",
            Effect::Unobservable(_) => "unobservable",
        }
    }

    /// The thing that changed, or the reason nothing could be said.
    pub fn why(&self) -> &'static str {
        match self {
            Effect::Changed(what) | Effect::Unchanged(what) | Effect::Unobservable(what) => what,
        }
    }

    pub fn observed(&self) -> bool {
        matches!(self, Effect::Changed(_))
    }

    /// The `observed` object a command result carries: the same three fields the
    /// brain reads, and nothing it has to infer.
    pub fn payload(&self) -> Value {
        json!({ "effect": self.as_str(), "why": self.why() })
    }
}

/// Compare two readings of the target.
///
/// The order is fixed - focus, then caret, then the field's text - so a line
/// that changed two things names the first, and two runs of the same action name
/// the same thing.
pub fn compare(before: &Observed, after: &Observed) -> Effect {
    if before.focus != after.focus {
        return Effect::Changed("focus");
    }
    if before.caret != after.caret {
        return Effect::Changed("caret");
    }
    if before.value != after.value {
        return Effect::Changed("value");
    }
    Effect::Unchanged("focus, caret and value all read the same")
}

/// What one session attempted, and how much of it was seen.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub struct Tally {
    /// Lines that wanted to post something.
    pub attempted: u64,
    /// Lines whose post returned without an error.
    pub posted: u64,
    /// Lines whose effect was observed.
    pub changed: u64,
    /// Lines whose reading was taken and showed nothing different.
    pub unchanged: u64,
    /// Lines whose effect this backend cannot see.
    pub unobservable: u64,
    /// Lines refused before anything was posted.
    pub refused: u64,
}

impl Tally {
    pub fn record(&mut self, effect: &Effect) {
        match effect {
            Effect::Changed(_) => self.changed += 1,
            Effect::Unchanged(_) => self.unchanged += 1,
            Effect::Unobservable(_) => self.unobservable += 1,
        }
    }

    /// One line, for the client's own report: what it tried, what it posted,
    /// and how much of it it actually saw.
    pub fn line(&self) -> String {
        format!(
            "actions: {} attempted, {} posted, {} refused; of the posted, {} with the effect \
             observed, {} with nothing changed, {} unobservable",
            self.attempted, self.posted, self.refused, self.changed, self.unchanged, self.unobservable
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn reading(focus: u64, caret: [i64; 4], value: &str) -> Observed {
        Observed {
            focus: Some(focus),
            caret: Some(caret),
            value: Some(value.into()),
        }
    }

    #[test]
    fn the_first_thing_that_changed_is_the_one_named() {
        let base = reading(1, [0, 0, 1, 1], "");
        assert_eq!(
            compare(&base, &base),
            Effect::Unchanged("focus, caret and value all read the same")
        );
        assert_eq!(compare(&base, &reading(2, [0, 0, 1, 1], "")), Effect::Changed("focus"));
        assert_eq!(compare(&base, &reading(1, [5, 0, 1, 1], "")), Effect::Changed("caret"));
        assert_eq!(
            compare(&base, &reading(1, [0, 0, 1, 1], "hello")),
            Effect::Changed("value")
        );
        // Two changes name the first in the fixed order, not an arbitrary one.
        assert_eq!(
            compare(&base, &reading(2, [5, 0, 1, 1], "hello")),
            Effect::Changed("focus")
        );
    }

    #[test]
    fn a_missing_reading_is_not_an_effect() {
        let effect = Effect::Unobservable("this backend cannot read the target");
        assert!(!effect.observed());
        assert_eq!(effect.as_str(), "unobservable");
        assert_eq!(
            effect.payload(),
            json!({"effect": "unobservable", "why": "this backend cannot read the target"})
        );
    }

    #[test]
    fn the_tally_counts_each_answer_once_and_says_it_in_one_line() {
        let mut t = Tally {
            attempted: 5,
            posted: 4,
            refused: 1,
            ..Tally::default()
        };
        for effect in [
            Effect::Changed("focus"),
            Effect::Changed("value"),
            Effect::Unchanged("focus, caret and value all read the same"),
            Effect::Unobservable("no reader"),
        ] {
            t.record(&effect);
        }
        assert_eq!((t.changed, t.unchanged, t.unobservable), (2, 1, 1));
        assert_eq!(t.changed + t.unchanged + t.unobservable, t.posted);
        let line = t.line();
        assert!(line.starts_with("actions: 5 attempted, 4 posted, 1 refused;"), "{line}");
        assert!(line.contains("2 with the effect observed"), "{line}");
    }
}
