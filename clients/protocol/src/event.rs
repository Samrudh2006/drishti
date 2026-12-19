//! The event registry: every event name, which way it travels, and nothing else.
//!
//! One table. The names used to live in three places at once - a module of
//! string constants, two arrays, and a `match` in each dispatcher - so a name
//! could be added to one and missed in another, and the document could name an
//! event neither knew. Here [`ALL`] is the table, [`Event::name`] is the only
//! spelling of a name, and the two direction arrays are derived from it. The
//! tests hold each variant to its name, hold the arrays to the table, and hold
//! the table to the document.

/// One event name.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Event {
    // client -> brain
    SessionCreate,
    InputTextAppend,
    InputAudioEnd,
    CommandResults,
    InputNack,
    TaskActivate,
    TaskDismiss,
    TaskFinish,
    ConsentReply,
    ConfirmReply,
    ClientState,
    FrameMeta,
    LiveStart,
    LiveStop,
    AxResult,
    AxElements,
    MemorySet,
    RoutinesSet,
    AnswerInsert,
    DrawEvent,
    SelectionResult,
    SelectionReplaced,
    // brain -> client
    SessionCreated,
    LabelUpdated,
    Commands,
    SafetyStarted,
    SafetyFinished,
    ConsentRequest,
    ConfirmRequest,
    InkDraw,
    Say,
    TaskUpdated,
    ClockReport,
    Error,
    LiveState,
    LiveTranscript,
    LiveActivity,
    AxQuery,
    SelectionRead,
    SelectionReplace,
}

/// Which way an event travels.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum Direction {
    ClientToBrain,
    BrainToClient,
}

impl Direction {
    pub fn as_str(self) -> &'static str {
        match self {
            Direction::ClientToBrain => "client-to-brain",
            Direction::BrainToClient => "brain-to-client",
        }
    }

    /// The other end's direction.
    pub fn other(self) -> Direction {
        match self {
            Direction::ClientToBrain => Direction::BrainToClient,
            Direction::BrainToClient => Direction::ClientToBrain,
        }
    }
}

impl Event {
    /// The name on the wire.
    pub fn name(self) -> &'static str {
        match self {
            Event::SessionCreate => ev::SESSION_CREATE,
            Event::InputTextAppend => ev::INPUT_TEXT_APPEND,
            Event::InputAudioEnd => ev::INPUT_AUDIO_END,
            Event::CommandResults => ev::COMMAND_RESULTS,
            Event::InputNack => ev::INPUT_NACK,
            Event::TaskActivate => ev::TASK_ACTIVATE,
            Event::TaskDismiss => ev::TASK_DISMISS,
            Event::TaskFinish => ev::TASK_FINISH,
            Event::ConsentReply => ev::CONSENT_REPLY,
            Event::ConfirmReply => ev::CONFIRM_REPLY,
            Event::ClientState => ev::CLIENT_STATE,
            Event::FrameMeta => ev::FRAME_META,
            Event::LiveStart => ev::LIVE_START,
            Event::LiveStop => ev::LIVE_STOP,
            Event::AxResult => ev::AX_RESULT,
            Event::AxElements => ev::AX_ELEMENTS,
            Event::MemorySet => ev::MEMORY_SET,
            Event::RoutinesSet => ev::ROUTINES_SET,
            Event::AnswerInsert => ev::ANSWER_INSERT,
            Event::DrawEvent => ev::DRAW_EVENT,
            Event::SelectionResult => ev::SELECTION_RESULT,
            Event::SelectionReplaced => ev::SELECTION_REPLACED,
            Event::SessionCreated => ev::SESSION_CREATED,
            Event::LabelUpdated => ev::LABEL_UPDATED,
            Event::Commands => ev::COMMANDS,
            Event::SafetyStarted => ev::SAFETY_STARTED,
            Event::SafetyFinished => ev::SAFETY_FINISHED,
            Event::ConsentRequest => ev::CONSENT_REQUEST,
            Event::ConfirmRequest => ev::CONFIRM_REQUEST,
            Event::InkDraw => ev::INK_DRAW,
            Event::Say => ev::SAY,
            Event::TaskUpdated => ev::TASK_UPDATED,
            Event::ClockReport => ev::CLOCK_REPORT,
            Event::Error => ev::ERROR,
            Event::LiveState => ev::LIVE_STATE,
            Event::LiveTranscript => ev::LIVE_TRANSCRIPT,
            Event::LiveActivity => ev::LIVE_ACTIVITY,
            Event::AxQuery => ev::AX_QUERY,
            Event::SelectionRead => ev::SELECTION_READ,
            Event::SelectionReplace => ev::SELECTION_REPLACE,
        }
    }

    /// The event a wire name names, or `None`.
    pub fn parse(name: &str) -> Option<Event> {
        ALL.iter().copied().find(|e| e.name() == name)
    }

    pub fn direction(self) -> Direction {
        match self {
            Event::SessionCreate
            | Event::InputTextAppend
            | Event::InputAudioEnd
            | Event::CommandResults
            | Event::InputNack
            | Event::TaskActivate
            | Event::TaskDismiss
            | Event::TaskFinish
            | Event::ConsentReply
            | Event::ConfirmReply
            | Event::ClientState
            | Event::FrameMeta
            | Event::LiveStart
            | Event::LiveStop
            | Event::AxResult
            | Event::AxElements
            | Event::MemorySet
            | Event::RoutinesSet
            | Event::AnswerInsert
            | Event::DrawEvent
            | Event::SelectionResult
            | Event::SelectionReplaced => Direction::ClientToBrain,
            _ => Direction::BrainToClient,
        }
    }

    /// The two events of the handshake, which are the only ones allowed before a
    /// session exists.
    pub fn is_handshake(self) -> bool {
        matches!(self, Event::SessionCreate | Event::SessionCreated)
    }
}

/// Every event, in the order they are documented.
pub const ALL: [Event; 40] = [
    Event::SessionCreate,
    Event::InputTextAppend,
    Event::InputAudioEnd,
    Event::CommandResults,
    Event::InputNack,
    Event::TaskActivate,
    Event::TaskDismiss,
    Event::TaskFinish,
    Event::ConsentReply,
    Event::ConfirmReply,
    Event::ClientState,
    Event::FrameMeta,
    Event::LiveStart,
    Event::LiveStop,
    Event::AxResult,
    Event::AxElements,
    Event::MemorySet,
    Event::RoutinesSet,
    Event::AnswerInsert,
    Event::DrawEvent,
    Event::SelectionResult,
    Event::SelectionReplaced,
    Event::SessionCreated,
    Event::LabelUpdated,
    Event::Commands,
    Event::SafetyStarted,
    Event::SafetyFinished,
    Event::ConsentRequest,
    Event::ConfirmRequest,
    Event::InkDraw,
    Event::Say,
    Event::TaskUpdated,
    Event::ClockReport,
    Event::Error,
    Event::LiveState,
    Event::LiveTranscript,
    Event::LiveActivity,
    Event::AxQuery,
    Event::SelectionRead,
    Event::SelectionReplace,
];

/// The event names a client sends, in registry order.
pub const CLIENT_TO_BRAIN: [&str; 22] = [
    ev::SESSION_CREATE,
    ev::INPUT_TEXT_APPEND,
    ev::INPUT_AUDIO_END,
    ev::COMMAND_RESULTS,
    ev::INPUT_NACK,
    ev::TASK_ACTIVATE,
    ev::TASK_DISMISS,
    ev::TASK_FINISH,
    ev::CONSENT_REPLY,
    ev::CONFIRM_REPLY,
    ev::CLIENT_STATE,
    ev::FRAME_META,
    ev::LIVE_START,
    ev::LIVE_STOP,
    ev::AX_RESULT,
    ev::AX_ELEMENTS,
    ev::MEMORY_SET,
    ev::ROUTINES_SET,
    ev::ANSWER_INSERT,
    ev::DRAW_EVENT,
    ev::SELECTION_RESULT,
    ev::SELECTION_REPLACED,
];

/// The event names the brain sends, in registry order.
pub const BRAIN_TO_CLIENT: [&str; 18] = [
    ev::SESSION_CREATED,
    ev::LABEL_UPDATED,
    ev::COMMANDS,
    ev::SAFETY_STARTED,
    ev::SAFETY_FINISHED,
    ev::CONSENT_REQUEST,
    ev::CONFIRM_REQUEST,
    ev::INK_DRAW,
    ev::SAY,
    ev::TASK_UPDATED,
    ev::CLOCK_REPORT,
    ev::ERROR,
    ev::LIVE_STATE,
    ev::LIVE_TRANSCRIPT,
    ev::LIVE_ACTIVITY,
    ev::AX_QUERY,
    ev::SELECTION_READ,
    ev::SELECTION_REPLACE,
];

/// The wire names, so a call site can name an event without going through
/// [`Event`]. Each is the string [`Event::name`] returns.
pub mod ev {
    // client -> brain
    pub const SESSION_CREATE: &str = "session.create";
    pub const INPUT_TEXT_APPEND: &str = "input.text.append";
    pub const INPUT_AUDIO_END: &str = "input.audio.end";
    pub const COMMAND_RESULTS: &str = "computer.command.results";
    pub const INPUT_NACK: &str = "computer.input.nack";
    pub const TASK_ACTIVATE: &str = "task.activate";
    pub const TASK_DISMISS: &str = "task.dismiss";
    pub const TASK_FINISH: &str = "task.finish";
    pub const CONSENT_REPLY: &str = "consent.reply";
    pub const CONFIRM_REPLY: &str = "confirm.reply";
    pub const CLIENT_STATE: &str = "client.state";
    pub const FRAME_META: &str = "media.frame.meta";
    pub const LIVE_START: &str = "live.start";
    pub const LIVE_STOP: &str = "live.stop";
    pub const AX_RESULT: &str = "ax.result";
    pub const AX_ELEMENTS: &str = "ax.elements";
    pub const MEMORY_SET: &str = "memory.set";
    pub const ROUTINES_SET: &str = "routines.set";
    pub const ANSWER_INSERT: &str = "answer.insert";
    pub const DRAW_EVENT: &str = "draw.event";
    pub const SELECTION_RESULT: &str = "selection.result";
    pub const SELECTION_REPLACED: &str = "selection.replaced";
    // brain -> client
    pub const SESSION_CREATED: &str = "session.created";
    pub const LABEL_UPDATED: &str = "computer.label.updated";
    pub const COMMANDS: &str = "computer.commands";
    pub const SAFETY_STARTED: &str = "computer.safety.started";
    pub const SAFETY_FINISHED: &str = "computer.safety.finished";
    pub const CONSENT_REQUEST: &str = "consent.request";
    pub const CONFIRM_REQUEST: &str = "confirm.request";
    pub const INK_DRAW: &str = "ink.draw";
    pub const SAY: &str = "say";
    pub const TASK_UPDATED: &str = "task.updated";
    pub const CLOCK_REPORT: &str = "clock.report";
    pub const ERROR: &str = "error";
    pub const LIVE_STATE: &str = "live.state";
    pub const LIVE_TRANSCRIPT: &str = "live.transcript";
    pub const LIVE_ACTIVITY: &str = "live.activity";
    pub const AX_QUERY: &str = "ax.query";
    pub const SELECTION_READ: &str = "selection.read";
    pub const SELECTION_REPLACE: &str = "selection.replace";
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeSet;

    #[test]
    fn every_event_has_one_name_and_parses_back_from_it() {
        let mut names = BTreeSet::new();
        for event in ALL {
            let name = event.name();
            assert!(names.insert(name), "{name} is used by two events");
            assert_eq!(Event::parse(name), Some(event));
        }
        assert_eq!(names.len(), ALL.len());
        assert_eq!(Event::parse("no.such.event"), None);
        assert_eq!(Event::parse("Session.Create"), None);
    }

    #[test]
    fn the_direction_arrays_are_the_table_split_in_two() {
        let from_table: Vec<&str> = ALL
            .iter()
            .filter(|e| e.direction() == Direction::ClientToBrain)
            .map(|e| e.name())
            .collect();
        assert_eq!(from_table, CLIENT_TO_BRAIN);
        let from_table: Vec<&str> = ALL
            .iter()
            .filter(|e| e.direction() == Direction::BrainToClient)
            .map(|e| e.name())
            .collect();
        assert_eq!(from_table, BRAIN_TO_CLIENT);
        assert_eq!(CLIENT_TO_BRAIN.len() + BRAIN_TO_CLIENT.len(), ALL.len());
        for name in CLIENT_TO_BRAIN {
            assert_eq!(Event::parse(name).unwrap().direction(), Direction::ClientToBrain);
            assert!(Event::parse(name).unwrap().direction().other() == Direction::BrainToClient);
        }
    }

    #[test]
    fn the_handshake_is_the_two_session_events() {
        let handshake: Vec<&str> = ALL.iter().filter(|e| e.is_handshake()).map(|e| e.name()).collect();
        assert_eq!(handshake, vec![ev::SESSION_CREATE, ev::SESSION_CREATED]);
    }
}
