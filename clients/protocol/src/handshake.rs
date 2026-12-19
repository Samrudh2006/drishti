//! The handshake: what may be said before a session exists, and in which order.
//!
//! A session starts with one exchange. The client sends `session.create`; the
//! brain answers `session.created` with the session's id. Nothing else belongs in
//! that window, and after it the session's id is fixed.
//!
//! Both ends used to accept any event at any time: a `computer.commands` before
//! the session existed was parsed as happily as one after it, and a second
//! `session.create` was just another event. That is a class of bug that shows up
//! as "the client did the wrong thing once, early, and never again", so the order
//! is a state machine here rather than a convention in three call sites. The
//! refusals name themselves: [`Code::HandshakeOrder`], [`Code::HandshakeRepeat`],
//! [`Code::SessionMismatch`].
//!
//! The rules are on the frame's event name and session, not on its payload, so a
//! frame is refused for being in the wrong place before anything decodes it.

use crate::brain::BrainEvent;
use crate::envelope::{Envelope, Incoming};
use crate::error::{Code, ProtocolError};
use crate::event::Event;
use crate::version::{Version, negotiate};

/// Which end this handshake belongs to.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Role {
    Client,
    Brain,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum State {
    /// Nothing has been said yet.
    Start,
    /// The client has created the session; the brain has not answered.
    Created,
    /// Both ends agree on the session.
    Open,
}

/// One end's view of the handshake.
#[derive(Debug, Clone, PartialEq)]
pub struct Handshake {
    role: Role,
    state: State,
    version: Version,
    session: Option<String>,
}

impl Handshake {
    /// The brain's side: waits for `session.create`, at the version its endpoint
    /// declared.
    pub fn brain(version: Version) -> Handshake {
        Handshake {
            role: Role::Brain,
            state: State::Start,
            version,
            session: None,
        }
    }

    /// The client's side: waits for `session.created`.
    pub fn client(version: Version) -> Handshake {
        Handshake {
            role: Role::Client,
            state: State::Start,
            version,
            session: None,
        }
    }

    pub fn role(&self) -> Role {
        self.role
    }

    /// The version both ends settled on. Fixed when the handshake opens.
    pub fn version(&self) -> Version {
        self.version
    }

    pub fn is_open(&self) -> bool {
        self.state == State::Open
    }

    /// The session's id, once both ends agree on it.
    pub fn session(&self) -> Option<&str> {
        self.session.as_deref()
    }

    /// The brain records the session it announced, which opens the session on its
    /// side: from here on, a frame that names another session is refused.
    pub fn named(&mut self, session: &str) -> Result<(), ProtocolError> {
        if session.is_empty() {
            return Err(ProtocolError::new(Code::BadPayload, "a session needs a name"));
        }
        if self.state != State::Created {
            return Err(ProtocolError::new(
                Code::HandshakeOrder,
                "the brain names a session only after session.create",
            ));
        }
        self.session = Some(session.to_string());
        self.state = State::Open;
        Ok(())
    }

    /// The brain accepts one client frame.
    pub fn accept_client(&mut self, incoming: &Incoming) -> Result<(), ProtocolError> {
        self.accept_client_frame(incoming.event.kind(), incoming.session.as_deref())
    }

    /// The brain's rule, on the frame's event name and session alone.
    ///
    /// Before the session exists the only event allowed is `session.create`, and
    /// it is allowed once. After it, a frame that names a different session is
    /// refused: one socket carries one session.
    pub fn accept_client_frame(&mut self, kind: &str, session: Option<&str>) -> Result<(), ProtocolError> {
        if self.role != Role::Brain {
            return Err(ProtocolError::new(
                Code::HandshakeOrder,
                "a client handshake does not accept client frames",
            ));
        }
        match self.state {
            State::Start => {
                if kind != Event::SessionCreate.name() {
                    return Err(ProtocolError::new(
                        Code::HandshakeOrder,
                        format!("{kind} arrived before session.create; the handshake comes first"),
                    ));
                }
                self.state = State::Created;
                Ok(())
            }
            State::Created | State::Open => {
                if kind == Event::SessionCreate.name() {
                    return Err(ProtocolError::new(
                        Code::HandshakeRepeat,
                        "session.create arrived twice in one session",
                    ));
                }
                self.check_session(session)
            }
        }
    }

    /// The client accepts one brain frame.
    pub fn accept_brain(&mut self, envelope: &Envelope, event: &BrainEvent) -> Result<(), ProtocolError> {
        let named = match event {
            BrainEvent::SessionCreated(created) => Some(created.session.as_str()),
            _ => None,
        };
        self.accept_brain_frame(event.kind(), envelope.session.as_deref(), named)
    }

    /// The client's rule, on the frame's event name, session and the session
    /// `session.created` names.
    ///
    /// The first frame must be `session.created`, and it must name the session:
    /// an empty one is not a session this client can put on its frames.
    pub fn accept_brain_frame(
        &mut self,
        kind: &str,
        session: Option<&str>,
        named: Option<&str>,
    ) -> Result<(), ProtocolError> {
        if self.role != Role::Client {
            return Err(ProtocolError::new(
                Code::HandshakeOrder,
                "a brain handshake does not accept brain frames",
            ));
        }
        match self.state {
            State::Start => {
                if kind != Event::SessionCreated.name() {
                    return Err(ProtocolError::new(
                        Code::HandshakeOrder,
                        format!("{kind} arrived before session.created"),
                    ));
                }
                let name = named.unwrap_or_default();
                if name.is_empty() {
                    return Err(ProtocolError::new(Code::BadPayload, "session.created names no session"));
                }
                self.version = negotiate(self.version)?;
                self.session = Some(name.to_string());
                self.state = State::Open;
                Ok(())
            }
            State::Created => Err(ProtocolError::new(
                Code::HandshakeOrder,
                "the client has not finished its handshake",
            )),
            State::Open => {
                if kind == Event::SessionCreated.name() {
                    return Err(ProtocolError::new(
                        Code::HandshakeRepeat,
                        "session.created arrived twice in one session",
                    ));
                }
                self.check_session(session)
            }
        }
    }

    /// After the handshake: a frame that names a session must name this one.
    fn check_session(&self, session: Option<&str>) -> Result<(), ProtocolError> {
        match (session, self.session.as_deref()) {
            (Some(named), Some(open)) if named != open => Err(ProtocolError::new(
                Code::SessionMismatch,
                format!("frame names session {named}, this one is {open}"),
            )),
            _ => Ok(()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::client::ClientEvent;
    use crate::event::{ALL, Direction};
    use crate::version::CURRENT;
    use serde_json::json;

    fn incoming(kind: &str, data: serde_json::Value, session: Option<&str>) -> Incoming {
        Incoming {
            id: Some("evt_1".into()),
            session: session.map(str::to_string),
            ts: 1.0,
            event: ClientEvent::decode(kind, data).unwrap(),
        }
    }

    fn created(session: &str) -> (Envelope, BrainEvent) {
        let event = BrainEvent::decode(
            "session.created",
            json!({"session": session, "brain": "drishti-brain/0.1"}),
        )
        .unwrap();
        let envelope = Envelope::decode(
            &json!({"type": "session.created", "id": "e", "session": session, "ts": 1.0, "data": {}}).to_string(),
        )
        .unwrap();
        (envelope, event)
    }

    #[test]
    fn the_happy_path_opens_both_ends_on_one_session() {
        let mut brain = Handshake::brain(CURRENT);
        let create = incoming("session.create", json!({"modes": ["dry-run"], "mode": "dry-run"}), None);
        assert!(brain.accept_client(&create).is_ok());
        assert!(!brain.is_open(), "the session opens when the brain names it");
        assert!(brain.named("s_1").is_ok());
        assert!(brain.is_open());
        assert_eq!(brain.session(), Some("s_1"));
        assert!(
            brain
                .accept_client(&incoming("live.stop", json!({}), Some("s_1")))
                .is_ok()
        );

        let mut client = Handshake::client(CURRENT);
        let (envelope, event) = created("s_1");
        assert!(client.accept_brain(&envelope, &event).is_ok());
        assert!(client.is_open());
        assert_eq!(client.session(), Some("s_1"));
    }

    #[test]
    fn nothing_but_the_handshake_is_allowed_before_it() {
        for event in ALL.iter().filter(|e| e.direction() == Direction::ClientToBrain) {
            if *event == Event::SessionCreate {
                continue;
            }
            let mut brain = Handshake::brain(CURRENT);
            let err = brain.accept_client_frame(event.name(), None).unwrap_err();
            assert_eq!(err.code(), Code::HandshakeOrder, "{}", event.name());
        }
        for event in ALL.iter().filter(|e| e.direction() == Direction::BrainToClient) {
            if *event == Event::SessionCreated {
                continue;
            }
            let mut client = Handshake::client(CURRENT);
            let err = client.accept_brain_frame(event.name(), Some("s"), None).unwrap_err();
            assert_eq!(err.code(), Code::HandshakeOrder, "{}", event.name());
        }
    }

    #[test]
    fn a_second_handshake_is_refused_and_a_foreign_session_is_refused() {
        let mut brain = Handshake::brain(CURRENT);
        let create = incoming("session.create", json!({"modes": [], "mode": "dry-run"}), None);
        assert!(brain.accept_client(&create).is_ok());
        assert!(brain.named("s_1").is_ok());
        assert_eq!(brain.accept_client(&create).unwrap_err().code(), Code::HandshakeRepeat);
        assert_eq!(
            brain
                .accept_client(&incoming("live.stop", json!({}), Some("other")))
                .unwrap_err()
                .code(),
            Code::SessionMismatch
        );

        let mut client = Handshake::client(CURRENT);
        let (envelope, event) = created("s_1");
        assert!(client.accept_brain(&envelope, &event).is_ok());
        assert_eq!(
            client.accept_brain(&envelope, &event).unwrap_err().code(),
            Code::HandshakeRepeat
        );
        let other = Envelope::decode(
            &json!({"type": "say", "id": "e", "session": "s_2", "ts": 1.0, "data": {"text": "x"}}).to_string(),
        )
        .unwrap();
        let say = BrainEvent::decode("say", json!({"text": "x"})).unwrap();
        assert_eq!(
            client.accept_brain(&other, &say).unwrap_err().code(),
            Code::SessionMismatch
        );
    }

    #[test]
    fn a_session_created_without_a_session_is_refused() {
        let mut client = Handshake::client(CURRENT);
        let event = BrainEvent::decode("session.created", json!({"session": "", "brain": "b"})).unwrap();
        let envelope = Envelope::decode(
            &json!({"type": "session.created", "id": "e", "session": "s", "ts": 1.0, "data": {}}).to_string(),
        )
        .unwrap();
        assert_eq!(
            client.accept_brain(&envelope, &event).unwrap_err().code(),
            Code::BadPayload
        );
        let mut brain = Handshake::brain(CURRENT);
        assert_eq!(brain.named("").unwrap_err().code(), Code::BadPayload);
        assert_eq!(brain.named("s_1").unwrap_err().code(), Code::HandshakeOrder);
    }

    #[test]
    fn each_side_refuses_the_other_side_s_frames() {
        let mut brain = Handshake::brain(CURRENT);
        let (envelope, event) = created("s_1");
        assert_eq!(
            brain.accept_brain(&envelope, &event).unwrap_err().code(),
            Code::HandshakeOrder
        );
        let mut client = Handshake::client(CURRENT);
        let create = incoming("session.create", json!({"modes": [], "mode": "dry-run"}), None);
        assert_eq!(client.accept_client(&create).unwrap_err().code(), Code::HandshakeOrder);
    }
}
