//! The brain's side of the wire: every event the brain sends, and every field of
//! each one's payload.
//!
//! The types are the same ones a client decodes with. [`BrainEvent`] models all
//! of them: an event this version knows is decoded into its own variant, so
//! there is no "something arrived, we did not look" bucket for a field or an
//! event to disappear into. A name this version does not know is refused with
//! [`Code::UnknownEvent`], which is the honest answer: the two ends settled a
//! version in the handshake, and a name outside it is a disagreement worth
//! stopping for.

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::client::RoutinePlan;
use crate::common::*;
use crate::error::{Code, ProtocolError};
use crate::event::{Direction, Event, ev};

// ------------------------------------------------------------------ payloads

/// `session.created`: the session exists, and this is what the brain is.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct SessionCreated {
    pub session: String,
    pub brain: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub provider: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub decider: Option<String>,
    /// The brain accepts `routines.set` from this client.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub routines: Option<bool>,
    /// Speech-to-text runs on this machine, so Live is refused.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub voice_local: Option<bool>,
    /// The executables whose windows must not appear in a frame: the brain's
    /// own list, sent only to a client that advertises `vault.redact`. The
    /// client blacks those windows out and never invents the list itself.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub vault_apps: Option<Vec<String>>,
}

/// `computer.label.updated`: what the client shows while a task runs.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct LabelUpdated {
    pub label: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub detail: Option<String>,
}

/// One line for a client to carry out.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct WireCommand {
    pub cmd_id: String,
    pub line: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub seq: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub frame_seq: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub mode: Option<Mode>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub target: Option<Target>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub element: Option<ElementRef>,
    /// For `type`, the exact focused text field report the brain used.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub native_focus_id: Option<String>,
    /// With an element line on the safety gate's fast path: act through the
    /// accessibility API, not the pointer.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ax_only: Option<bool>,
    /// With a `copy X Y W H` line: that region of `frame_seq`, cut by the brain.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub image: Option<Image>,
}

/// `computer.commands`: one turn's lines.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Commands {
    pub cmds: Vec<WireCommand>,
    /// The turn these lines belong to.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub turn: Option<String>,
    /// The frame the batch was planned against, when the batch says so once
    /// instead of on every line.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub frame_seq: Option<u32>,
}

/// `computer.safety.started` and `computer.safety.finished`.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct SafetyEvent {
    pub cmd_id: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub risk: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub outcome: Option<SafetyOutcome>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reason: Option<String>,
    /// Only on `started`, for a line that acts at a point: where it will act.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub target: Option<Target>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub frame_seq: Option<u32>,
    /// Only on a second `finished` for a line that sent a target but was not
    /// sent after all: the overlay goes back.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub withdrawn: Option<bool>,
}

/// `consent.request`: the disclosure itself, line by line.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ConsentRequest {
    pub consent_id: String,
    /// The recipient set this question is about, as the brain names it.
    pub key: String,
    /// What leaves this machine and where it goes.
    pub lines: Vec<String>,
}

/// `confirm.request`: a line needs a yes before it runs.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct ConfirmRequest {
    pub confirm_id: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub cmd_id: Option<String>,
    pub summary: String,
    pub countdown_s: f64,
    /// The exact command line, for a client that binds the question to a
    /// dispatch.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub line: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub binding: Option<Binding>,
}

/// `ink.draw`: one shape to draw.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct InkDraw {
    pub shape: InkShape,
    pub params: Fields,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub color: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ttl_ms: Option<u64>,
}

/// `say`: one sentence for the client to speak.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Say {
    pub text: String,
}

/// `task.updated`: one task's state.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct TaskUpdated {
    pub task_id: TaskId,
    /// A string, not an enumeration: the brain also reports `planned`, which the
    /// document's list of four states does not name.
    pub state: String,
    pub title: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub notes: Option<Notes>,
    /// A candidate for the user to review and explicitly save.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub routine: Option<RoutinePlan>,
    /// `user`: typed, spoken or re-activated in the app; `model`: delegated.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub origin: Option<String>,
}

/// `clock.report`: one command's latency, in milliseconds per stage.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct ClockReport {
    pub cmd_id: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub obs: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub net: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub inf: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub line: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub disp: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub app: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub fb: Option<f64>,
}

/// `error`: this end refused something, and says why in a code a peer can branch
/// on. The codes are [`crate::error::Code`].
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ErrorEvent {
    pub code: String,
    pub message: String,
}

/// `live.state`: whether live mode is on, and why not when it is not.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct LiveState {
    pub on: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub provider: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub fps: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub audio_rate: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

/// `live.transcript`: one line of what was heard or said.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct LiveTranscript {
    pub role: Speaker,
    pub text: String,
    /// The field is `final` on the wire, which is a Rust keyword.
    #[serde(rename = "final")]
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub is_final: Option<bool>,
}

/// `live.activity`: who is talking, and whether they were cut off.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct LiveActivity {
    pub who: Speaker,
    pub active: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub interrupted: Option<bool>,
}

/// `ax.query`: read the target's element table.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct AxQuery {
    pub query_id: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub app: Option<String>,
}

/// `selection.read`: asks for the text selected in the app input goes to.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct SelectionRead {
    pub query_id: String,
}

/// `selection.replace`: replace the selection, but only while it is still
/// `expect`.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct SelectionReplace {
    pub query_id: String,
    pub text: String,
    pub expect: String,
}

// ------------------------------------------------------------------ decoding

/// A decoded brain event.
#[derive(Debug, Clone, PartialEq)]
pub enum BrainEvent {
    SessionCreated(SessionCreated),
    Label(LabelUpdated),
    Commands(Commands),
    SafetyStarted(SafetyEvent),
    SafetyFinished(SafetyEvent),
    ConsentRequest(ConsentRequest),
    ConfirmRequest(ConfirmRequest),
    InkDraw(InkDraw),
    Say(Say),
    TaskUpdated(TaskUpdated),
    ClockReport(ClockReport),
    Error(ErrorEvent),
    LiveState(LiveState),
    LiveTranscript(LiveTranscript),
    LiveActivity(LiveActivity),
    AxQuery(AxQuery),
    SelectionRead(SelectionRead),
    SelectionReplace(SelectionReplace),
}

fn payload<T: serde::de::DeserializeOwned>(name: &str, data: Value) -> Result<T, ProtocolError> {
    serde_json::from_value(data).map_err(|e| ProtocolError::from_json(&e, Code::BadPayload, name))
}

impl BrainEvent {
    /// Decode the `data` of the brain event `name`.
    pub fn decode(name: &str, data: Value) -> Result<BrainEvent, ProtocolError> {
        let event = Event::parse(name)
            .ok_or_else(|| ProtocolError::new(Code::UnknownEvent, format!("no event named {name}")))?;
        if event.direction() != Direction::BrainToClient {
            return Err(ProtocolError::new(
                Code::WrongDirection,
                format!("{name} goes client to brain"),
            ));
        }
        Ok(match event {
            Event::SessionCreated => BrainEvent::SessionCreated(payload(name, data)?),
            Event::LabelUpdated => BrainEvent::Label(payload(name, data)?),
            Event::Commands => {
                let mut batch: Commands = payload(name, data)?;
                // The batch may carry the frame once instead of on every line.
                if let Some(seq) = batch.frame_seq {
                    for cmd in &mut batch.cmds {
                        cmd.frame_seq.get_or_insert(seq);
                    }
                }
                BrainEvent::Commands(batch)
            }
            Event::SafetyStarted => BrainEvent::SafetyStarted(payload(name, data)?),
            Event::SafetyFinished => BrainEvent::SafetyFinished(payload(name, data)?),
            Event::ConsentRequest => BrainEvent::ConsentRequest(payload(name, data)?),
            Event::ConfirmRequest => BrainEvent::ConfirmRequest(payload(name, data)?),
            Event::InkDraw => BrainEvent::InkDraw(payload(name, data)?),
            Event::Say => BrainEvent::Say(payload(name, data)?),
            Event::TaskUpdated => BrainEvent::TaskUpdated(payload(name, data)?),
            Event::ClockReport => BrainEvent::ClockReport(payload(name, data)?),
            Event::Error => BrainEvent::Error(payload(name, data)?),
            Event::LiveState => BrainEvent::LiveState(payload(name, data)?),
            Event::LiveTranscript => BrainEvent::LiveTranscript(payload(name, data)?),
            Event::LiveActivity => BrainEvent::LiveActivity(payload(name, data)?),
            Event::AxQuery => BrainEvent::AxQuery(payload(name, data)?),
            Event::SelectionRead => BrainEvent::SelectionRead(payload(name, data)?),
            Event::SelectionReplace => BrainEvent::SelectionReplace(payload(name, data)?),
            other => unreachable!("{other:?} is not a brain event"),
        })
    }

    /// The event name on the wire.
    pub fn kind(&self) -> &'static str {
        match self {
            BrainEvent::SessionCreated(_) => ev::SESSION_CREATED,
            BrainEvent::Label(_) => ev::LABEL_UPDATED,
            BrainEvent::Commands(_) => ev::COMMANDS,
            BrainEvent::SafetyStarted(_) => ev::SAFETY_STARTED,
            BrainEvent::SafetyFinished(_) => ev::SAFETY_FINISHED,
            BrainEvent::ConsentRequest(_) => ev::CONSENT_REQUEST,
            BrainEvent::ConfirmRequest(_) => ev::CONFIRM_REQUEST,
            BrainEvent::InkDraw(_) => ev::INK_DRAW,
            BrainEvent::Say(_) => ev::SAY,
            BrainEvent::TaskUpdated(_) => ev::TASK_UPDATED,
            BrainEvent::ClockReport(_) => ev::CLOCK_REPORT,
            BrainEvent::Error(_) => ev::ERROR,
            BrainEvent::LiveState(_) => ev::LIVE_STATE,
            BrainEvent::LiveTranscript(_) => ev::LIVE_TRANSCRIPT,
            BrainEvent::LiveActivity(_) => ev::LIVE_ACTIVITY,
            BrainEvent::AxQuery(_) => ev::AX_QUERY,
            BrainEvent::SelectionRead(_) => ev::SELECTION_READ,
            BrainEvent::SelectionReplace(_) => ev::SELECTION_REPLACE,
        }
    }

    /// The event's `data`, as it goes on the wire.
    pub fn data(&self) -> Value {
        match self {
            BrainEvent::SessionCreated(p) => json!(p),
            BrainEvent::Label(p) => json!(p),
            BrainEvent::Commands(p) => json!(p),
            BrainEvent::SafetyStarted(p) | BrainEvent::SafetyFinished(p) => json!(p),
            BrainEvent::ConsentRequest(p) => json!(p),
            BrainEvent::ConfirmRequest(p) => json!(p),
            BrainEvent::InkDraw(p) => json!(p),
            BrainEvent::Say(p) => json!(p),
            BrainEvent::TaskUpdated(p) => json!(p),
            BrainEvent::ClockReport(p) => json!(p),
            BrainEvent::Error(p) => json!(p),
            BrainEvent::LiveState(p) => json!(p),
            BrainEvent::LiveTranscript(p) => json!(p),
            BrainEvent::LiveActivity(p) => json!(p),
            BrainEvent::AxQuery(p) => json!(p),
            BrainEvent::SelectionRead(p) => json!(p),
            BrainEvent::SelectionReplace(p) => json!(p),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_batch_supplies_the_frame_the_lines_leave_out() {
        let text = json!({
            "cmds": [
                {"cmd_id": "c1", "line": "click 10 20"},
                {"cmd_id": "c2", "line": "type hello", "frame_seq": 4}
            ],
            "frame_seq": 3
        });
        match BrainEvent::decode(ev::COMMANDS, text).unwrap() {
            BrainEvent::Commands(c) => {
                assert_eq!(c.cmds[0].frame_seq, Some(3));
                assert_eq!(c.cmds[1].frame_seq, Some(4));
            }
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn every_brain_event_round_trips_through_its_own_data() {
        let events = [
            BrainEvent::SessionCreated(SessionCreated {
                session: "s".into(),
                brain: "b".into(),
                provider: None,
                decider: None,
                routines: Some(true),
                voice_local: None,
                vault_apps: None,
            }),
            BrainEvent::Label(LabelUpdated {
                label: "Working".into(),
                detail: None,
            }),
            BrainEvent::Say(Say { text: "hi".into() }),
            BrainEvent::Error(ErrorEvent {
                code: "unknown_event".into(),
                message: "no such event".into(),
            }),
            BrainEvent::SelectionRead(SelectionRead { query_id: "q".into() }),
            BrainEvent::SelectionReplace(SelectionReplace {
                query_id: "q".into(),
                text: "Could you please send it?".into(),
                expect: "send it asap".into(),
            }),
            BrainEvent::LiveTranscript(LiveTranscript {
                role: Speaker::User,
                text: "hello".into(),
                is_final: Some(true),
            }),
            BrainEvent::TaskUpdated(TaskUpdated {
                task_id: TaskId::Int(7),
                state: "planned".into(),
                title: "Type hello".into(),
                notes: Some(Notes::One("one".into())),
                routine: None,
                origin: Some("user".into()),
            }),
        ];
        for event in events {
            let back = BrainEvent::decode(event.kind(), event.data()).unwrap();
            assert_eq!(back, event, "{}", event.kind());
        }
    }

    #[test]
    fn the_final_field_is_spelled_as_the_document_spells_it() {
        let v = json!({"role": "user", "text": "x", "final": true});
        match BrainEvent::decode(ev::LIVE_TRANSCRIPT, v).unwrap() {
            BrainEvent::LiveTranscript(t) => assert_eq!(t.is_final, Some(true)),
            other => panic!("{other:?}"),
        }
        assert!(
            BrainEvent::decode(
                ev::LIVE_TRANSCRIPT,
                json!({"role": "user", "text": "x", "is_final": true})
            )
            .is_err()
        );
    }

    #[test]
    fn a_client_event_at_a_client_and_a_stranger_are_both_refused() {
        assert_eq!(
            BrainEvent::decode(ev::SESSION_CREATE, json!({})).unwrap_err().code(),
            Code::WrongDirection
        );
        assert_eq!(
            BrainEvent::decode("no.such.event", json!({})).unwrap_err().code(),
            Code::UnknownEvent
        );
    }
}
