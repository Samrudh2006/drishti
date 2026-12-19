//! The envelope: one JSON object per text frame, `{type, id, session, ts, data}`.
//!
//! Every frame goes through here, so the checks that matter happen once: the
//! frame is within [`crate::frame::MAX_TEXT_BYTES`], it is one object with no
//! field the envelope does not define (a misspelt `sesion` used to be dropped in
//! silence), its `type` is in the registry, and its `data` decodes into the
//! payload that event names.
//!
//! Two shapes of the same envelope: a client frame may leave `id` and `session`
//! out, and a brain frame always fills both, which is what
//! [`encode_brain`] enforces.

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::brain::BrainEvent;
use crate::client::ClientEvent;
use crate::error::{Code, ProtocolError};
use crate::event::{Direction, Event};
use crate::frame::MAX_TEXT_BYTES;

/// One frame's envelope.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Envelope {
    #[serde(rename = "type")]
    pub kind: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub session: Option<String>,
    #[serde(default)]
    pub ts: f64,
    pub data: Value,
}

impl Envelope {
    /// Parse one text frame into an envelope.
    pub fn decode(text: &str) -> Result<Envelope, ProtocolError> {
        if text.len() > MAX_TEXT_BYTES {
            return Err(ProtocolError::new(
                Code::TextTooLarge,
                format!("{} bytes, the limit is {MAX_TEXT_BYTES}", text.len()),
            ));
        }
        serde_json::from_str(text).map_err(|e| ProtocolError::from_json(&e, Code::BadEnvelope, "envelope"))
    }

    /// The event this envelope names.
    pub fn event(&self) -> Result<Event, ProtocolError> {
        Event::parse(&self.kind)
            .ok_or_else(|| ProtocolError::new(Code::UnknownEvent, format!("no event named {}", self.kind)))
    }

    /// The event this envelope names, when it travels `direction`.
    pub fn event_in(&self, direction: Direction) -> Result<Event, ProtocolError> {
        let event = self.event()?;
        if event.direction() != direction {
            return Err(ProtocolError::new(
                Code::WrongDirection,
                format!("{} goes {}", self.kind, event.direction().as_str()),
            ));
        }
        Ok(event)
    }

    /// The envelope as one text frame.
    pub fn encode(&self) -> Result<String, ProtocolError> {
        serde_json::to_string(self).map_err(|e| ProtocolError::from_json(&e, Code::BadEnvelope, "envelope"))
    }
}

/// One client frame: its envelope's fields and the decoded event.
#[derive(Debug, Clone, PartialEq)]
pub struct Incoming {
    pub id: Option<String>,
    pub session: Option<String>,
    pub ts: f64,
    pub event: ClientEvent,
}

impl Incoming {
    /// Parse one client text frame.
    pub fn parse(text: &str) -> Result<Incoming, ProtocolError> {
        let envelope = Envelope::decode(text)?;
        envelope.event_in(Direction::ClientToBrain)?;
        let event = ClientEvent::decode(&envelope.kind, envelope.data)?;
        Ok(Incoming {
            id: envelope.id,
            session: envelope.session,
            ts: envelope.ts,
            event,
        })
    }
}

impl BrainEvent {
    /// Parse one brain text frame.
    pub fn parse(text: &str) -> Result<BrainEvent, ProtocolError> {
        let envelope = Envelope::decode(text)?;
        envelope.event_in(Direction::BrainToClient)?;
        BrainEvent::decode(&envelope.kind, envelope.data)
    }
}

/// One client frame as JSON text. `id` is `evt_<n>` in hex.
pub fn encode(kind: &str, session: Option<&str>, ts: f64, id: u64, data: &impl Serialize) -> String {
    let envelope = Envelope {
        kind: kind.to_string(),
        id: Some(format!("evt_{id:016x}")),
        session: session.map(str::to_string),
        ts,
        data: serde_json::to_value(data).expect("payload serializes"),
    };
    envelope.encode().expect("envelope serializes")
}

/// One brain frame as JSON text: `id`, `session` and `ts` are all filled, and a
/// name outside the brain's half of the registry is refused.
pub fn encode_brain(
    kind: &str,
    id: &str,
    session: &str,
    ts: f64,
    data: &impl Serialize,
) -> Result<String, ProtocolError> {
    let event =
        Event::parse(kind).ok_or_else(|| ProtocolError::new(Code::UnknownEvent, format!("no event named {kind}")))?;
    if event.direction() != Direction::BrainToClient {
        return Err(ProtocolError::new(
            Code::WrongDirection,
            format!("{kind} goes client to brain"),
        ));
    }
    let envelope = Envelope {
        kind: kind.to_string(),
        id: Some(id.to_string()),
        session: Some(session.to_string()),
        ts,
        data: serde_json::to_value(data).map_err(|e| ProtocolError::from_json(&e, Code::BadPayload, kind))?,
    };
    envelope.encode()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::event::ev;
    use serde_json::json;

    #[test]
    fn a_client_frame_parses_with_and_without_its_id() {
        let text = r#"{"type":"input.text.append","id":"evt_1","session":null,"ts":1.5,"data":{"text":"hi"}}"#;
        let inc = Incoming::parse(text).unwrap();
        assert_eq!(inc.id.as_deref(), Some("evt_1"));
        assert_eq!(inc.ts, 1.5);
        assert!(matches!(inc.event, ClientEvent::InputTextAppend(ref t) if t.text == "hi"));

        let bare = Incoming::parse(r#"{"type":"live.stop","data":{}}"#).unwrap();
        assert_eq!(bare.id, None);
        assert_eq!(bare.event, ClientEvent::LiveStop);
    }

    #[test]
    fn a_brain_frame_always_carries_id_session_and_ts() {
        let out = encode_brain(ev::SAY, "evt_2", "s1", 2.0, &json!({"text": "hi"})).unwrap();
        let v: Value = serde_json::from_str(&out).unwrap();
        assert_eq!(v["id"], "evt_2");
        assert_eq!(v["session"], "s1");
        assert_eq!(v["ts"], 2.0);
        assert_eq!(v["data"], json!({"text": "hi"}));
        for kind in crate::event::BRAIN_TO_CLIENT {
            assert!(encode_brain(kind, "i", "s", 0.0, &json!({})).is_ok(), "{kind}");
        }
        assert_eq!(
            encode_brain(ev::SESSION_CREATE, "i", "s", 0.0, &json!({}))
                .unwrap_err()
                .code(),
            Code::WrongDirection
        );
        assert_eq!(
            encode_brain("nope", "i", "s", 0.0, &json!({})).unwrap_err().code(),
            Code::UnknownEvent
        );
    }

    #[test]
    fn the_envelope_is_strict_about_its_own_fields() {
        assert_eq!(
            Envelope::decode(r#"{"type":"say","data":{},"sesion":"s"}"#)
                .unwrap_err()
                .code(),
            Code::UnknownField
        );
        assert_eq!(
            Envelope::decode(r#"{"type":"say"}"#).unwrap_err().code(),
            Code::MissingField
        );
        assert_eq!(Envelope::decode("{").unwrap_err().code(), Code::BadEnvelope);
        assert_eq!(
            Envelope::decode(r#"{"type":"nope","data":{}}"#)
                .unwrap()
                .event()
                .unwrap_err()
                .code(),
            Code::UnknownEvent
        );
        // A brain event at a client, and the other way round.
        assert_eq!(
            Incoming::parse(r#"{"type":"say","data":{"text":"x"}}"#)
                .unwrap_err()
                .code(),
            Code::WrongDirection
        );
        assert_eq!(
            BrainEvent::parse(r#"{"type":"live.stop","data":{}}"#)
                .unwrap_err()
                .code(),
            Code::WrongDirection
        );
    }

    #[test]
    fn a_frame_over_the_limit_is_refused_before_it_is_parsed() {
        let big = " ".repeat(MAX_TEXT_BYTES + 1);
        assert_eq!(Envelope::decode(&big).unwrap_err().code(), Code::TextTooLarge);
    }
}
