//! Drishti's client <-> brain wire contract, v1.
//!
//! One websocket per session at `ws://127.0.0.1:8765/v1/session`, one JSON
//! envelope per text frame, one media packet per binary frame. The document in
//! `protocol/drishti-protocol.v1.json` is the contract; this crate is its one
//! implementation on the Rust side, and `tests/spec.rs` holds the two together:
//! every payload the document defines has a type here, every property of that
//! payload is a field of the type, and a field the document does not name is
//! refused.
//!
//! What the crate owns, and why each piece is here rather than in a client:
//!
//! * [`event`] - the registry: one table of names and directions, which both
//!   dispatchers and the document are checked against.
//! * [`client`] and [`brain`] - one type per payload, used by both ends. A
//!   payload with two definitions is a payload one end can quietly shorten.
//! * [`envelope`] - the frame's JSON, its size limit, and the two dispatchers.
//! * [`frame`] - what a binary frame is (the media header) and how large either
//!   kind may get.
//! * [`version`] - which contract this end speaks, read from the endpoint and
//!   settled with a peer.
//! * [`handshake`] - what may be said before a session exists, and in what order.
//! * [`error`] - the closed set of refusal codes, so a peer can branch on one.
//!
//! Rules that hold everywhere:
//!
//! * `dry-run` is the default mode: plan every event, post nothing. A guide
//!   session never acts, whatever the brain sends.
//! * Unknown fields are refused, in both directions and in the envelope itself:
//!   a misspelt field is a field the other end never sees, and a silent drop is
//!   how a verdict ends up looking at a value that was never sent.
//! * An event name outside the registry is refused rather than ignored, because
//!   the two ends settled a version in the handshake and a name outside it is a
//!   disagreement, not a message to skip.

pub mod brain;
pub mod client;
pub mod common;
pub mod envelope;
pub mod error;
pub mod event;
pub mod frame;
pub mod handshake;
pub mod schema;
pub mod spec;
pub mod spec_types;
pub mod version;

pub use brain::{
    AxQuery, BrainEvent, ClockReport, Commands, ConfirmRequest, ConsentRequest, ErrorEvent, InkDraw, LabelUpdated,
    LiveActivity, LiveState, LiveTranscript, SafetyEvent, Say, SelectionRead, SelectionReplace, SessionCreated,
    TaskUpdated, WireCommand,
};
pub use client::{
    AnswerInsert, AxElement, AxElements, AxResult, ClientEvent, ClientState, CommandResult, CommandResults,
    ConfirmReply, ConsentReply, DrawEvent, FrameMeta, InputAudioEnd, InputNack, InputTextAppend, LiveStart, MemorySet,
    Routine, RoutinePlan, RoutineStep, RoutinesSet, SelectionReplaced, SelectionResult, SessionCreate, TaskAction,
};
pub use common::{
    AxFocus, Binding, Capture, Display, DisplayId, DrawBy, DrawKind, ElementRef, Empty, Fields, Image, InkShape, Mode,
    NackScope, Notes, Platform, Point, Rect, RoutineAction, SafetyOutcome, Size, Speaker, Target, TaskId,
};
pub use envelope::{Envelope, Incoming, encode, encode_brain};
pub use error::{CLIENT_ERRORS, CODES, ClientError, Code, ProtocolError, WireError};
pub use event::{ALL, BRAIN_TO_CLIENT, CLIENT_TO_BRAIN, Direction, Event, ev};
pub use version::{CURRENT, DEFAULT_BRAIN_URL, Endpoint, SESSION_PATH, SUPPORTED_MAJORS, Version};

/// The name the client crates use for [`Display`].
pub type DisplayInfo = Display;

/// What this crate's own clients implement. `live` and `voice.out` come later.
pub const CAPABILITIES: [&str; 2] = ["ax.query", "ax.elements"];

/// The capability a client advertises when it blacks the brain's vault list out
/// of its frames: `vault.redact`. The Windows client does; the Linux client
/// cannot name a window's executable yet and so does not claim it.
pub const VAULT_REDACT: &str = "vault.redact";

/// The platforms of [`Platform`], as the document lists them.
pub const PLATFORMS: [&str; 3] = [
    Platform::Macos.as_str(),
    Platform::Windows.as_str(),
    Platform::Linux.as_str(),
];

/// The platform a client binary declares, from the last word of its name:
/// `drishti-windows/0.1` is windows, `drishti-linux/0.1` is linux, and a name
/// that ends in neither is no platform at all.
///
/// The name is a fallback for a client that did not fill `platform` in
/// `session.create`, which is the field the brain actually plans for; the whole
/// name is never sent anywhere.
pub fn platform_of(client_name: &str) -> Option<Platform> {
    let base = client_name.split('/').next().unwrap_or_default();
    let word = base.rsplit('-').next().unwrap_or_default();
    Platform::parse(word)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_platform_comes_from_the_last_word_of_the_client_name() {
        assert_eq!(platform_of("drishti-windows/0.1"), Some(Platform::Windows));
        assert_eq!(platform_of("drishti-linux/0.1"), Some(Platform::Linux));
        assert_eq!(platform_of("drishti-macos/0.2"), Some(Platform::Macos));
        assert_eq!(platform_of("drishti-test/0.1"), None);
        assert_eq!(platform_of("drishti-windows-evil/0.1"), None);
        assert_eq!(platform_of(""), None);
        assert_eq!(PLATFORMS, ["macos", "windows", "linux"]);
    }
}
