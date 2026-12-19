//! The client's side of the wire: every event a client sends, and every field of
//! each one's payload.
//!
//! One type per payload in the document, carrying every property it defines. The
//! types are the same ones the brain decodes with - a contract with two
//! definitions of a payload is a contract where one side can drop a field the
//! other never learns about, and that is the failure this module exists to make
//! impossible. `tests/spec.rs` walks the document and holds each type to its
//! properties.

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::common::*;
use crate::error::{Code, ProtocolError};
use crate::event::{Event, ev};

// ------------------------------------------------------------------ payloads

/// `session.create`: what this client is, what it can do, and what it may do.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct SessionCreate {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub client: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub displays: Option<Vec<Display>>,
    pub modes: Vec<Mode>,
    pub mode: Mode,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub input_backend: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub target_app: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub capabilities: Option<Vec<String>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub drive_consent: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub capture: Option<Capture>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub confirmations: Option<bool>,
    /// The keyboard the planner writes for. Absent: the brain assumes its own OS.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub platform: Option<Platform>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub app_notes: Option<bool>,
}

impl SessionCreate {
    /// A session for `client` in `mode`, with nothing else claimed yet.
    pub fn new(client: impl Into<String>, mode: Mode) -> SessionCreate {
        SessionCreate {
            client: Some(client.into()),
            displays: None,
            modes: vec![mode],
            mode,
            input_backend: None,
            target_app: None,
            capabilities: None,
            drive_consent: None,
            capture: None,
            confirmations: None,
            platform: None,
            app_notes: None,
        }
    }

    /// Whether the session claims a capability the brain may then use.
    pub fn has(&self, capability: &str) -> bool {
        self.capabilities
            .as_ref()
            .is_some_and(|c| c.iter().any(|x| x == capability))
    }
}

/// `input.text.append`: one instruction, typed or spoken.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct InputTextAppend {
    pub text: String,
    /// The explicit Run button: the text names a routine, never a new prompt.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub routine_only: Option<bool>,
    /// A History replay: the task starts with origin model, never remembered.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub replay: Option<bool>,
}

/// `input.audio.end`: the client's own media position at the release. Both
/// fields are optional: the bare `{}` form of this event is the same statement
/// without them.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Default)]
#[serde(deny_unknown_fields)]
pub struct InputAudioEnd {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub seq: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub speech_end: Option<f64>,
}

/// One line's outcome.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct CommandResult {
    pub cmd_id: String,
    pub ok: bool,
    /// Client clock when the OS event was posted.
    pub at: f64,
    /// Client clock when this client began to carry the line out.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub started: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub observed: Option<Fields>,
}

/// `computer.command.results`: one batch, in the order the lines ran.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct CommandResults {
    pub results: Vec<CommandResult>,
}

/// `computer.input.nack`: these lines will never run.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct InputNack {
    pub scope: NackScope,
    pub cmd_ids: Vec<String>,
    pub released: Vec<String>,
}

/// `task.activate`, `task.dismiss` and `task.finish` share one payload.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct TaskAction {
    pub task_id: TaskId,
}

/// `consent.reply`: the answer to a disclosure question.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ConsentReply {
    pub consent_id: String,
    pub approved: bool,
    /// This client could not show the lines, so the person was never asked.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub unavailable: Option<bool>,
}

/// `confirm.reply`: the answer to a confirmation.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ConfirmReply {
    pub confirm_id: String,
    pub approved: bool,
    /// The desktop client could not show its confirmation window.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub unavailable: Option<bool>,
}

/// `client.state`: what the client holds, and where the pointer is.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct ClientState {
    pub held: Vec<String>,
    /// The target's name when it is frontmost, else null: never another app's name.
    pub frontmost_app: Option<String>,
    pub pointer: Point,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub drive_consent: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ax_focus: Option<AxFocus>,
}

/// `media.frame.meta`: the header of the frame the binary packets complete.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct FrameMeta {
    pub seq: u32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub width: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub height: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub display: Option<DisplayId>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub scale: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub changed_rect: Option<Vec<i64>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub region: Option<[f64; 4]>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub windows: Option<u32>,
    /// When the pixels were captured, on the same clock as `ts` and never later.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub captured: Option<f64>,
}

/// `live.start`: turn live mode on. Spoken replies are opt-in.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct LiveStart {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub provider: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub speak: Option<bool>,
}

/// One row of an accessibility table. Role and names are untrusted app text.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq, Default)]
#[serde(deny_unknown_fields)]
pub struct AxElement {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub n: Option<u32>,
    pub role: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub title: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub label: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub placeholder: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub value: Option<String>,
    /// `Some(false)` for a disabled element; omitted when enabled.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub enabled: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub help: Option<String>,
    /// For an element with no name: its nearest named ancestor (not a window).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ancestor: Option<String>,
    /// The title and text of the dialog, sheet or alert the element sits in.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub dialog: Option<String>,
    pub x: i64,
    pub y: i64,
    pub w: i64,
    pub h: i64,
}

/// `ax.elements`: the table that arrives with a frame.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct AxElements {
    pub table: String,
    pub frame_seq: u32,
    pub frame: Size,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub elements: Option<Vec<AxElement>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub truncated: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub unchanged: Option<bool>,
}

/// `ax.result`: the table the brain asked for.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct AxResult {
    pub query_id: String,
    /// Written even when null: "no app" is an answer, and an absent key is not.
    pub app: Option<String>,
    pub elements: Vec<AxElement>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub windows: Option<Vec<Rect>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub frame: Option<Size>,
}

/// `memory.set`: the user's memory as the client holds it.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct MemorySet {
    pub text: String,
}

/// One step of a saved routine. Which fields an action needs is checked where
/// the brain builds the routine catalog, not here.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct RoutineStep {
    pub action: RoutineAction,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub role: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub label: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub word: Option<u32>,
}

/// What a routine does, in the words of the request it came from.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct RoutinePlan {
    pub request: String,
    pub target: String,
    pub steps: Vec<RoutineStep>,
}

/// One named routine.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Routine {
    pub name: String,
    pub plan: RoutinePlan,
}

/// `routines.set`: replaces the named plans in this session only.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct RoutinesSet {
    pub routines: Vec<Routine>,
}

/// `answer.insert`: the answer the brain composed, for the client to type.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct AnswerInsert {
    pub text: String,
}

/// `draw.event`: what happened to the drawings on screen.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct DrawEvent {
    pub kind: DrawKind,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ids: Option<Vec<String>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub by: Option<DrawBy>,
}

/// `selection.result`: what is selected right now, or null when nothing is.
///
/// `text` is required by the document and nullable, so it is written even when
/// it is null: an absent key is not the same answer as "nothing is selected".
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct SelectionResult {
    pub query_id: String,
    pub text: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub app: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub window: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reason: Option<String>,
}

/// `selection.replaced`: whether the text was replaced, and why not when it was
/// not.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct SelectionReplaced {
    pub query_id: String,
    pub ok: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reason: Option<String>,
}

// ------------------------------------------------------------------ decoding

/// A decoded client event.
#[derive(Debug, Clone, PartialEq)]
pub enum ClientEvent {
    SessionCreate(SessionCreate),
    InputTextAppend(InputTextAppend),
    InputAudioEnd(InputAudioEnd),
    CommandResults(CommandResults),
    InputNack(InputNack),
    TaskActivate(TaskAction),
    TaskDismiss(TaskAction),
    TaskFinish(TaskAction),
    ConsentReply(ConsentReply),
    ConfirmReply(ConfirmReply),
    ClientState(ClientState),
    FrameMeta(FrameMeta),
    LiveStart(LiveStart),
    LiveStop,
    AxResult(AxResult),
    AxElements(AxElements),
    MemorySet(MemorySet),
    RoutinesSet(RoutinesSet),
    AnswerInsert(AnswerInsert),
    DrawEvent(DrawEvent),
    SelectionResult(SelectionResult),
    SelectionReplaced(SelectionReplaced),
}

fn payload<T: serde::de::DeserializeOwned>(name: &str, data: Value) -> Result<T, ProtocolError> {
    serde_json::from_value(data).map_err(|e| ProtocolError::from_json(&e, Code::BadPayload, name))
}

impl ClientEvent {
    /// Decode the `data` of the client event `name`.
    ///
    /// A name the brain sends, or one no version defines, is refused with the
    /// code that says which: a client event arriving at a client is a bug in the
    /// caller, not a payload problem.
    pub fn decode(name: &str, data: Value) -> Result<ClientEvent, ProtocolError> {
        let event = Event::parse(name)
            .ok_or_else(|| ProtocolError::new(Code::UnknownEvent, format!("no event named {name}")))?;
        if event.direction() != crate::event::Direction::ClientToBrain {
            return Err(ProtocolError::new(
                Code::WrongDirection,
                format!("{name} goes brain to client"),
            ));
        }
        Ok(match event {
            Event::SessionCreate => ClientEvent::SessionCreate(payload(name, data)?),
            Event::InputTextAppend => ClientEvent::InputTextAppend(payload(name, data)?),
            Event::InputAudioEnd => ClientEvent::InputAudioEnd(payload(name, data)?),
            Event::CommandResults => ClientEvent::CommandResults(payload(name, data)?),
            Event::InputNack => ClientEvent::InputNack(payload(name, data)?),
            Event::TaskActivate => ClientEvent::TaskActivate(payload(name, data)?),
            Event::TaskDismiss => ClientEvent::TaskDismiss(payload(name, data)?),
            Event::TaskFinish => ClientEvent::TaskFinish(payload(name, data)?),
            Event::ConsentReply => ClientEvent::ConsentReply(payload(name, data)?),
            Event::ConfirmReply => ClientEvent::ConfirmReply(payload(name, data)?),
            Event::ClientState => ClientEvent::ClientState(payload(name, data)?),
            Event::FrameMeta => ClientEvent::FrameMeta(payload(name, data)?),
            Event::LiveStart => ClientEvent::LiveStart(payload(name, data)?),
            Event::LiveStop => ClientEvent::LiveStop,
            Event::AxResult => ClientEvent::AxResult(payload(name, data)?),
            Event::AxElements => ClientEvent::AxElements(payload(name, data)?),
            Event::MemorySet => ClientEvent::MemorySet(payload(name, data)?),
            Event::RoutinesSet => ClientEvent::RoutinesSet(payload(name, data)?),
            Event::AnswerInsert => ClientEvent::AnswerInsert(payload(name, data)?),
            Event::DrawEvent => ClientEvent::DrawEvent(payload(name, data)?),
            Event::SelectionResult => ClientEvent::SelectionResult(payload(name, data)?),
            Event::SelectionReplaced => ClientEvent::SelectionReplaced(payload(name, data)?),
            other => unreachable!("{other:?} is not a client event"),
        })
    }

    /// The event name on the wire.
    pub fn kind(&self) -> &'static str {
        match self {
            ClientEvent::SessionCreate(_) => ev::SESSION_CREATE,
            ClientEvent::InputTextAppend(_) => ev::INPUT_TEXT_APPEND,
            ClientEvent::InputAudioEnd(_) => ev::INPUT_AUDIO_END,
            ClientEvent::CommandResults(_) => ev::COMMAND_RESULTS,
            ClientEvent::InputNack(_) => ev::INPUT_NACK,
            ClientEvent::TaskActivate(_) => ev::TASK_ACTIVATE,
            ClientEvent::TaskDismiss(_) => ev::TASK_DISMISS,
            ClientEvent::TaskFinish(_) => ev::TASK_FINISH,
            ClientEvent::ConsentReply(_) => ev::CONSENT_REPLY,
            ClientEvent::ConfirmReply(_) => ev::CONFIRM_REPLY,
            ClientEvent::ClientState(_) => ev::CLIENT_STATE,
            ClientEvent::FrameMeta(_) => ev::FRAME_META,
            ClientEvent::LiveStart(_) => ev::LIVE_START,
            ClientEvent::LiveStop => ev::LIVE_STOP,
            ClientEvent::AxResult(_) => ev::AX_RESULT,
            ClientEvent::AxElements(_) => ev::AX_ELEMENTS,
            ClientEvent::MemorySet(_) => ev::MEMORY_SET,
            ClientEvent::RoutinesSet(_) => ev::ROUTINES_SET,
            ClientEvent::AnswerInsert(_) => ev::ANSWER_INSERT,
            ClientEvent::DrawEvent(_) => ev::DRAW_EVENT,
            ClientEvent::SelectionResult(_) => ev::SELECTION_RESULT,
            ClientEvent::SelectionReplaced(_) => ev::SELECTION_REPLACED,
        }
    }

    /// The event's `data`, as it goes on the wire.
    pub fn data(&self) -> Value {
        match self {
            ClientEvent::SessionCreate(p) => json!(p),
            ClientEvent::InputTextAppend(p) => json!(p),
            ClientEvent::InputAudioEnd(p) => json!(p),
            ClientEvent::CommandResults(p) => json!(p),
            ClientEvent::InputNack(p) => json!(p),
            ClientEvent::TaskActivate(p) | ClientEvent::TaskDismiss(p) | ClientEvent::TaskFinish(p) => {
                json!(p)
            }
            ClientEvent::ConsentReply(p) => json!(p),
            ClientEvent::ConfirmReply(p) => json!(p),
            ClientEvent::ClientState(p) => json!(p),
            ClientEvent::FrameMeta(p) => json!(p),
            ClientEvent::LiveStart(p) => json!(p),
            ClientEvent::LiveStop => json!({}),
            ClientEvent::AxResult(p) => json!(p),
            ClientEvent::AxElements(p) => json!(p),
            ClientEvent::MemorySet(p) => json!(p),
            ClientEvent::RoutinesSet(p) => json!(p),
            ClientEvent::AnswerInsert(p) => json!(p),
            ClientEvent::DrawEvent(p) => json!(p),
            ClientEvent::SelectionResult(p) => json!(p),
            ClientEvent::SelectionReplaced(p) => json!(p),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_client_event_decodes_and_re_encodes_to_itself() {
        let create = ClientEvent::SessionCreate(SessionCreate::new("drishti-linux/0.1", Mode::Background));
        let again = ClientEvent::decode(create.kind(), create.data()).unwrap();
        assert_eq!(again, create);
        assert_eq!(
            ClientEvent::decode(ev::LIVE_STOP, json!({})).unwrap(),
            ClientEvent::LiveStop
        );
        // The bare form of input.audio.end and the form with a position are both
        // this event, and both are one type here.
        assert_eq!(
            ClientEvent::decode(ev::INPUT_AUDIO_END, json!({})).unwrap(),
            ClientEvent::InputAudioEnd(InputAudioEnd::default())
        );
        match ClientEvent::decode(ev::INPUT_AUDIO_END, json!({"seq": 4, "speech_end": 1.5})).unwrap() {
            ClientEvent::InputAudioEnd(a) => {
                assert_eq!(a.seq, Some(4));
                assert_eq!(a.speech_end, Some(1.5));
            }
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn a_brain_event_at_a_client_and_a_stranger_are_both_refused() {
        assert_eq!(
            ClientEvent::decode(ev::SAY, json!({"text": "hi"})).unwrap_err().code(),
            Code::WrongDirection
        );
        assert_eq!(
            ClientEvent::decode("no.such.event", json!({})).unwrap_err().code(),
            Code::UnknownEvent
        );
    }

    #[test]
    fn a_payload_problem_names_itself() {
        let unknown = ClientEvent::decode(ev::CONFIRM_REPLY, json!({"confirm_id": "1", "approved": true, "x": 1}));
        assert_eq!(unknown.unwrap_err().code(), Code::UnknownField);
        let missing = ClientEvent::decode(ev::CONFIRM_REPLY, json!({"approved": true}));
        assert_eq!(missing.unwrap_err().code(), Code::MissingField);
        let wrong = ClientEvent::decode(ev::CONFIRM_REPLY, json!({"confirm_id": 1, "approved": true}));
        assert_eq!(wrong.unwrap_err().code(), Code::BadPayload);
    }

    #[test]
    fn the_capability_helper_reads_the_list() {
        let mut s = SessionCreate::new("c", Mode::DryRun);
        assert!(!s.has("ax.elements"));
        s.capabilities = Some(vec!["ax.query".into()]);
        assert!(s.has("ax.query") && !s.has("ax.elements"));
    }
}
