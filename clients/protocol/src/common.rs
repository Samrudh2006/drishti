//! The small types both directions share: the enumerations the document fixes,
//! and the shapes that appear inside more than one payload.
//!
//! One definition each. The wire spells these as strings and numbers; the types
//! here are how both ends read them, so a value the document does not list is a
//! refusal at the edge rather than a surprise three layers in.

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

/// A display's number, as the OS names it.
pub type DisplayId = u32;

/// `[x, y, w, h]`, in pixels.
pub type Rect = [i64; 4];

/// `[w, h]`, in pixels.
pub type Size = [u32; 2];

/// What the client may do with input in this session. `dry-run` is the default:
/// plan every event, post nothing.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq, Default)]
#[serde(rename_all = "kebab-case")]
pub enum Mode {
    #[default]
    DryRun,
    /// Act on the bound target app only, without the user's pointer.
    Background,
    /// Post real input; needs explicit drive consent.
    Drive,
    /// Explain, point and draw; never act.
    Guide,
}

impl Mode {
    pub fn as_str(self) -> &'static str {
        match self {
            Mode::DryRun => "dry-run",
            Mode::Background => "background",
            Mode::Drive => "drive",
            Mode::Guide => "guide",
        }
    }

    pub fn parse(s: &str) -> Option<Mode> {
        match s {
            "dry-run" => Some(Mode::DryRun),
            "background" => Some(Mode::Background),
            "drive" => Some(Mode::Drive),
            "guide" => Some(Mode::Guide),
            _ => None,
        }
    }

    /// Modes where nothing is ever posted to an app.
    pub fn posts_nothing(self) -> bool {
        matches!(self, Mode::DryRun | Mode::Guide)
    }
}

/// The keyboard the planner writes for: ctrl shortcuts on windows and linux,
/// cmd on macOS.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Platform {
    Macos,
    Windows,
    Linux,
}

impl Platform {
    pub const fn as_str(self) -> &'static str {
        match self {
            Platform::Macos => "macos",
            Platform::Windows => "windows",
            Platform::Linux => "linux",
        }
    }

    pub fn parse(s: &str) -> Option<Platform> {
        match s {
            "macos" => Some(Platform::Macos),
            "windows" => Some(Platform::Windows),
            "linux" => Some(Platform::Linux),
            _ => None,
        }
    }
}

/// What is captured: the whole display, or one app instance.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Capture {
    Screen,
    App,
}

/// Why a client refused input.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum NackScope {
    UserInput,
    Escape,
    Permission,
}

/// The safety gate's answer to a line.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum SafetyOutcome {
    Allow,
    Confirm,
    Block,
}

/// What happened to the drawings on screen.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum DrawKind {
    Cleared,
    Dismissed,
    Moved,
    Paused,
    Resumed,
}

/// Who caused a drawing event.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum DrawBy {
    User,
    Client,
}

/// What a saved routine step does.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum RoutineAction {
    Press,
    Focus,
    Type,
    Plan,
}

/// The shape of one drawing.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum InkShape {
    Circle,
    Rect,
    Arrow,
    Line,
    Text,
    Clear,
}

/// Who is speaking in a live transcript.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum Speaker {
    User,
    Agent,
}

/// A task id: the brain's own integer, or a string a client echoes back.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(untagged)]
pub enum TaskId {
    Int(i64),
    Str(String),
}

/// `task.updated.notes`: one note, or a list of them. The document allows both.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(untagged)]
pub enum Notes {
    Lines(Vec<String>),
    One(String),
}

/// One display, as the client reports it.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Display {
    pub id: DisplayId,
    pub width_pt: f64,
    pub height_pt: f64,
    pub scale: f64,
    pub origin: [f64; 2],
}

/// A point in the session's pixel space.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Point {
    pub x: f64,
    pub y: f64,
}

/// Where a command acts, in pixels of a frame.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Target {
    pub x: f64,
    pub y: f64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub display: Option<DisplayId>,
}

/// One row of an element table, by table name and number.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ElementRef {
    pub table: String,
    pub n: u32,
}

/// A region of a frame the brain cut for a `copy` line.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Image {
    /// base64 PNG
    pub png: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub width: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub height: Option<u32>,
}

/// The focused element of the target app: what Space or Return would press.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct AxFocus {
    pub role: String,
    pub title: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub context: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub is_password: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub native_focus: Option<bool>,
    /// Opaque identity of the client's verified writable text field.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub native_focus_id: Option<String>,
    /// The last command the client had run when it read this focus.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub after_cmd: Option<String>,
}

/// The window, element and identity a confirmation is bound to, so the answer
/// cannot land on a different one than the question was about.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Binding {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub point: Option<[i64; 2]>,
    pub window: String,
    pub role: String,
    pub name: String,
    pub bounds: Rect,
    pub runtime_id: Vec<i64>,
    pub focus_id: Vec<i64>,
}

/// A payload with no fields: `live.stop`, and the bare form of
/// `input.audio.end`.
#[derive(Serialize, Deserialize, Debug, Clone, Copy, PartialEq, Eq, Default)]
#[serde(deny_unknown_fields)]
pub struct Empty {}

/// Any object payload, for a caller that only needs the bytes.
pub type Fields = Map<String, Value>;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_enumerations_spell_their_wire_values() {
        for mode in [Mode::DryRun, Mode::Background, Mode::Drive, Mode::Guide] {
            assert_eq!(serde_json::to_value(mode).unwrap(), serde_json::json!(mode.as_str()));
            assert_eq!(Mode::parse(mode.as_str()), Some(mode));
        }
        assert_eq!(Mode::default(), Mode::DryRun);
        assert!(Mode::Guide.posts_nothing() && Mode::DryRun.posts_nothing());
        assert!(!Mode::Background.posts_nothing() && !Mode::Drive.posts_nothing());
        for p in [Platform::Macos, Platform::Windows, Platform::Linux] {
            assert_eq!(serde_json::to_value(p).unwrap(), serde_json::json!(p.as_str()));
            assert_eq!(Platform::parse(p.as_str()), Some(p));
        }
        assert_eq!(Platform::parse("Windows"), None);
        assert_eq!(
            serde_json::to_value(NackScope::UserInput).unwrap(),
            serde_json::json!("user-input")
        );
        assert_eq!(
            serde_json::to_value(SafetyOutcome::Confirm).unwrap(),
            serde_json::json!("confirm")
        );
        assert_eq!(
            serde_json::to_value(DrawKind::Resumed).unwrap(),
            serde_json::json!("resumed")
        );
        assert_eq!(
            serde_json::to_value(RoutineAction::Plan).unwrap(),
            serde_json::json!("plan")
        );
        assert_eq!(serde_json::to_value(InkShape::Text).unwrap(), serde_json::json!("text"));
        assert_eq!(
            serde_json::to_value(Speaker::Agent).unwrap(),
            serde_json::json!("agent")
        );
        assert_eq!(serde_json::to_value(Capture::App).unwrap(), serde_json::json!("app"));
        assert_eq!(
            serde_json::to_value(DrawBy::Client).unwrap(),
            serde_json::json!("client")
        );
    }

    #[test]
    fn a_task_id_is_an_integer_or_a_string() {
        assert_eq!(
            serde_json::from_value::<TaskId>(serde_json::json!(7)).unwrap(),
            TaskId::Int(7)
        );
        assert_eq!(
            serde_json::from_value::<TaskId>(serde_json::json!("7")).unwrap(),
            TaskId::Str("7".into())
        );
        assert!(serde_json::from_value::<TaskId>(serde_json::json!(1.5)).is_err());
    }

    #[test]
    fn notes_are_a_line_or_a_list() {
        assert_eq!(
            serde_json::from_value::<Notes>(serde_json::json!("one")).unwrap(),
            Notes::One("one".into())
        );
        assert_eq!(
            serde_json::from_value::<Notes>(serde_json::json!(["a", "b"])).unwrap(),
            Notes::Lines(vec!["a".into(), "b".into()])
        );
    }

    #[test]
    fn an_empty_payload_takes_nothing_else() {
        assert_eq!(
            serde_json::from_value::<Empty>(serde_json::json!({})).unwrap(),
            Empty {}
        );
        assert!(serde_json::from_value::<Empty>(serde_json::json!({"x": 1})).is_err());
    }
}
