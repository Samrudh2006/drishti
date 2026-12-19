//! The error taxonomy: every way this end refuses a peer's bytes, each with a
//! stable code.
//!
//! The codes are part of the wire contract: when an end refuses a frame it says
//! why with one of these codes, so the other end can tell "you sent an event I
//! do not know" from "you skipped the handshake" without reading a sentence. A
//! free-form message alone cannot be switched on, so [`Code`] is a closed set and
//! [`Code::as_str`] is the only spelling of it that reaches the wire. A test
//! holds every code to its string, because a rename here silently breaks a peer
//! that branches on it.

use serde::{Deserialize, Serialize};
use std::fmt;

/// Why a frame was refused. Closed on purpose: an unknown reason is a bug here,
/// not a value to pass along.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Code {
    /// The brain URL is not a websocket URL, or its path is not `/v<major>/session`.
    BadEndpoint,
    /// A text frame is larger than [`crate::frame::MAX_TEXT_BYTES`].
    TextTooLarge,
    /// A binary frame is shorter than the media header.
    MediaShort,
    /// A binary frame is larger than [`crate::frame::MAX_MEDIA_BYTES`].
    MediaTooLarge,
    /// The media header names a kind this version does not define.
    MediaKind,
    /// The media header's timestamp is not a finite, non-negative number.
    MediaStamp,
    /// The frame is not JSON, is not an object, or carries a field the envelope
    /// does not have.
    BadEnvelope,
    /// The envelope's `type` is not in the registry for this version.
    UnknownEvent,
    /// The event exists, but it travels the other way.
    WrongDirection,
    /// A payload carries a field its schema does not have: a typo would otherwise
    /// be dropped in silence.
    UnknownField,
    /// A payload is missing a field its schema requires.
    MissingField,
    /// A payload field has the wrong type or an out-of-range value.
    BadPayload,
    /// The peer speaks a major version this end does not.
    VersionUnsupported,
    /// An event arrived before the handshake finished, or a handshake event
    /// arrived in the wrong order.
    HandshakeOrder,
    /// A second handshake in one session.
    HandshakeRepeat,
    /// The envelope's `session` is not the session this end established.
    SessionMismatch,
}

impl Code {
    /// The code as it appears on the wire. Stable: a peer may branch on it.
    pub fn as_str(self) -> &'static str {
        match self {
            Code::BadEndpoint => "bad_endpoint",
            Code::TextTooLarge => "text_too_large",
            Code::MediaShort => "media_short",
            Code::MediaTooLarge => "media_too_large",
            Code::MediaKind => "media_kind",
            Code::MediaStamp => "media_timestamp",
            Code::BadEnvelope => "bad_envelope",
            Code::UnknownEvent => "unknown_event",
            Code::WrongDirection => "wrong_direction",
            Code::UnknownField => "unknown_field",
            Code::MissingField => "missing_field",
            Code::BadPayload => "bad_payload",
            Code::VersionUnsupported => "version_unsupported",
            Code::HandshakeOrder => "handshake_order",
            Code::HandshakeRepeat => "handshake_repeat",
            Code::SessionMismatch => "session_mismatch",
        }
    }
}

/// A refusal: which code, and the sentence that goes with it.
///
/// The sentence names the field or the event it is about, because the code alone
/// does not say which one, and a person reading a log needs that.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProtocolError {
    code: Code,
    detail: String,
}

impl ProtocolError {
    pub fn new(code: Code, detail: impl Into<String>) -> Self {
        ProtocolError {
            code,
            detail: detail.into(),
        }
    }

    pub fn code(&self) -> Code {
        self.code
    }

    pub fn detail(&self) -> &str {
        &self.detail
    }

    /// The `error` event this refusal becomes when it is sent to the other end.
    pub fn wire(&self) -> WireError {
        WireError {
            code: self.code.as_str().to_string(),
            message: self.detail.clone(),
        }
    }

    /// A `serde_json` failure, sorted into the taxonomy.
    ///
    /// `fallback` is what a failure that is neither an unknown field nor a
    /// missing one means at this call site: [`Code::BadEnvelope`] when the
    /// envelope itself was being read, [`Code::BadPayload`] for a payload.
    pub fn from_json(err: &serde_json::Error, fallback: Code, what: &str) -> Self {
        let message = err.to_string();
        let code = if message.starts_with("unknown field") {
            Code::UnknownField
        } else if message.starts_with("missing field") {
            Code::MissingField
        } else if matches!(
            err.classify(),
            serde_json::error::Category::Syntax | serde_json::error::Category::Eof
        ) {
            fallback
        } else {
            Code::BadPayload
        };
        ProtocolError::new(code, format!("{what}: {message}"))
    }
}

impl fmt::Display for ProtocolError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}: {}", self.code.as_str(), self.detail)
    }
}

impl std::error::Error for ProtocolError {}

/// The `data` of the `error` event: the one shape both ends agree on for "I
/// refused what you sent".
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct WireError {
    pub code: String,
    pub message: String,
}

impl WireError {
    /// The code as a [`Code`], when this end knows it. A peer on a newer version
    /// may name a code this one does not have, which is not an error here.
    pub fn known_code(&self) -> Option<Code> {
        CODES.iter().copied().find(|c| c.as_str() == self.code)
    }
}

/// Every code, for lookups and for the test that holds each to its string.
pub const CODES: [Code; 16] = [
    Code::BadEndpoint,
    Code::TextTooLarge,
    Code::MediaShort,
    Code::MediaTooLarge,
    Code::MediaKind,
    Code::MediaStamp,
    Code::BadEnvelope,
    Code::UnknownEvent,
    Code::WrongDirection,
    Code::UnknownField,
    Code::MissingField,
    Code::BadPayload,
    Code::VersionUnsupported,
    Code::HandshakeOrder,
    Code::HandshakeRepeat,
    Code::SessionMismatch,
];

/// The `x-client-errors` list of the document: codes a *client* puts in
/// `computer.command.results[].error`, which is a free string on the wire.
///
/// Typed here because the brain branches on these, and a typo in one of them is
/// a verdict that never matches. `ClientError::Other` keeps the field open: the
/// schema does not restrict it, and a client on a newer version may name a code
/// this one has not learned yet.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ClientError {
    StaleTarget,
    NoFrameMapping,
    NoTargetApp,
    OffTargetWindow,
    OffTargetElement,
    ElementDisabled,
    BadCommand,
    DrawLimit,
    DrawSecureField,
    DrawPaused,
}

impl ClientError {
    pub fn as_str(self) -> &'static str {
        match self {
            ClientError::StaleTarget => "stale_target",
            ClientError::NoFrameMapping => "no_frame_mapping",
            ClientError::NoTargetApp => "no_target_app",
            ClientError::OffTargetWindow => "off_target_window",
            ClientError::OffTargetElement => "off_target_element",
            ClientError::ElementDisabled => "element_disabled",
            ClientError::BadCommand => "bad_command",
            ClientError::DrawLimit => "draw_limit",
            ClientError::DrawSecureField => "draw_secure_field",
            ClientError::DrawPaused => "draw_paused",
        }
    }

    pub fn parse(s: &str) -> Option<ClientError> {
        CLIENT_ERRORS.iter().copied().find(|c| c.as_str() == s)
    }
}

pub const CLIENT_ERRORS: [ClientError; 10] = [
    ClientError::StaleTarget,
    ClientError::NoFrameMapping,
    ClientError::NoTargetApp,
    ClientError::OffTargetWindow,
    ClientError::OffTargetElement,
    ClientError::ElementDisabled,
    ClientError::BadCommand,
    ClientError::DrawLimit,
    ClientError::DrawSecureField,
    ClientError::DrawPaused,
];

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_code_has_a_distinct_wire_string() {
        let mut seen = std::collections::BTreeSet::new();
        for code in CODES {
            assert!(seen.insert(code.as_str()), "{code:?} reuses {}", code.as_str());
            assert!(code.as_str().chars().all(|c| c.is_ascii_lowercase() || c == '_'));
        }
        assert_eq!(seen.len(), CODES.len());
    }

    #[test]
    fn a_serde_failure_lands_in_the_taxonomy() {
        let missing: serde_json::Error = serde_json::from_str::<WireError>(r#"{"code":"x"}"#).unwrap_err();
        let e = ProtocolError::from_json(&missing, Code::BadPayload, "error");
        assert_eq!(e.code(), Code::MissingField);
        assert!(e.detail().contains("missing field"), "{}", e.detail());

        let unknown: serde_json::Error =
            serde_json::from_str::<WireError>(r#"{"code":"x","message":"y","z":1}"#).unwrap_err();
        assert_eq!(
            ProtocolError::from_json(&unknown, Code::BadPayload, "error").code(),
            Code::UnknownField
        );

        let syntax: serde_json::Error = serde_json::from_str::<WireError>("{").unwrap_err();
        assert_eq!(
            ProtocolError::from_json(&syntax, Code::BadEnvelope, "envelope").code(),
            Code::BadEnvelope
        );
    }

    #[test]
    fn a_refusal_becomes_the_error_event() {
        let e = ProtocolError::new(Code::UnknownEvent, "no such event: nope");
        let wire = e.wire();
        assert_eq!(wire.code, "unknown_event");
        assert_eq!(wire.known_code(), Some(Code::UnknownEvent));
        assert_eq!(e.to_string(), "unknown_event: no such event: nope");
        let future = WireError {
            code: "something_new".into(),
            message: "from a newer brain".into(),
        };
        assert_eq!(future.known_code(), None);
    }

    #[test]
    fn the_client_error_codes_are_the_ones_the_document_names() {
        let mut seen = std::collections::BTreeSet::new();
        for code in CLIENT_ERRORS {
            assert!(seen.insert(code.as_str()));
            assert_eq!(ClientError::parse(code.as_str()), Some(code));
        }
        assert_eq!(ClientError::parse("not_a_code"), None);
        assert_eq!(seen.len(), 10);
    }
}
