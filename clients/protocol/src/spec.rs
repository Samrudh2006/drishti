//! The document, as data: every payload, its properties, its events and its
//! examples, in one table that [`crate::schema::document`] turns into JSON.
//!
//! This is the source of `protocol/drishti-protocol.v1.json`; nothing edits that
//! file by hand. `tests/spec.rs` holds three things together: this table, the
//! document it produces, and the types in this crate.

use crate::spec_types::{Def, Prop};

pub const ID: &str = "urn:drishti:protocol:v1";
pub const TITLE: &str = "Drishti client-brain protocol v1";
pub const DESCRIPTION: &str = "One WebSocket per session. Text frames carry one JSON envelope each and validate against this schema. Binary frames carry media (see x-media). Every client (macOS, Windows, Linux) and the brain are checked against this file by tests.";
pub const VERSION: u32 = 1;
pub const ENDPOINT_PATH: &str = "/v1/session";
pub const ENDPOINT_URL: &str = "ws://127.0.0.1:8765/v1/session";
pub const ENDPOINT_LISTEN: &str = "loopback only unless the user opts into a remote brain over wss://";
pub const MODES: &[&str] = &["dry-run", "background", "drive", "guide"];
pub const DEFAULT_MODE: &str = "dry-run";
pub const CAPABILITIES: &[&str] = &[
    "ax.query",
    "ax.elements",
    "live",
    "voice.out",
    "draw",
    "draw.visible",
    "routines",
    "selection.read",
    "selection.replace",
];
pub const CLIENT_ERRORS: &[&str] = &[
    "stale_target",
    "no_frame_mapping",
    "no_target_app",
    "off_target_window",
    "off_target_element",
    "element_disabled",
    "bad_command",
    "draw_limit",
    "draw_secure_field",
    "draw_paused",
];
pub const OBSERVED_VIA: &[&str] = &[
    "ax-press",
    "ax-focus",
    "ax-insert",
    "ax-value",
    "ax-confirm",
    "pid-events",
    "hid-events",
    "dry-run",
    "noop",
    "overlay",
];
/// `x-media`, verbatim: the header layout and the kinds.
pub const MEDIA: &str = "{\"header_struct\":\">BdI\",\"header_bytes\":13,\"header_fields\":[\"kind:uint8\",\"ts:float64\",\"seq:uint32\"],\"byte_order\":\"header big endian, PCM16 samples little endian\",\"kinds\":{\"1\":{\"name\":\"screen_frame\",\"direction\":\"client-to-brain\",\"payload\":\"JPEG\"},\"2\":{\"name\":\"audio_in\",\"direction\":\"client-to-brain\",\"payload\":\"PCM16 24 kHz mono\"},\"3\":{\"name\":\"voice_out\",\"direction\":\"brain-to-client\",\"payload\":\"PCM16 24 kHz mono\"}},\"frame_meta_event\":\"media.frame.meta\"}";
/// `x-draw`, verbatim: the drawing lines, options, limits and user controls.
pub const DRAW: &str = "{\"description\":\"Drawing on the user's screen: shapes, ink and the written answer card, sent as ordinary computer.commands lines (acknowledged with observed.via overlay, never posting input) in every mode, Guide included. The brain sends the lines below only to clients whose session.create capabilities include draw; without it only point and the four v1 lines (circle X Y R, arrow X1 Y1 X2 Y2, highlight X Y W H, clear) go out. draw.visible: the client lets its drawing layer into the frames it sends, so the model sees its own marks. Coordinates are frame pixels; #N is an element of the named table (WireCommand.element) and the drawing follows that element. The macOS client implements all of it.\",\"lines\":[\"box X Y W H [\\\"label\\\"] | box #N [\\\"label\\\"]   (highlight is the same shape)\",\"circle X Y R [\\\"label\\\"] | circle #N\",\"ellipse X Y W H [\\\"label\\\"] | ellipse #N\",\"line X1 Y1 X2 Y2\",\"arrow X1 Y1 X2 Y2 [\\\"label\\\"] | arrow #N [\\\"label\\\"]   (curved unless straight)\",\"stroke X1 Y1 X2 Y2 ...   (2-48 points, smoothed)\",\"step K X Y [\\\"label\\\"] | step K #N [\\\"label\\\"]   (numbered badge, K 1-99)\",\"label X Y \\\"text\\\" | label #N \\\"text\\\"   (1-120 chars, one line)\",\"card X Y \\\"text\\\" | card #N \\\"text\\\"   (glass card, up to 600 chars, \\\\n for lines)\",\"text X Y \\\"text\\\"\",\"pen X Y DX DY [DX DY ...] | marker X Y DX DY [...]   (ink drawn at a pace from X Y, 1-64 relative moves; marker is a highlighter)\",\"erase @id | erase X Y W H\",\"clear\",\"answer \\\"markdown\\\" | answer #N \\\"...\\\" | answer X Y \\\"...\\\"   (written answer card, up to 4000 chars)\"],\"options\":{\"@id\":\"1-24 of [A-Za-z0-9_-]; a later line with the same id replaces the drawing, erase @id removes it\",\"color\":\"color=NAME or color=#RRGGBB[AA]; names: red orange yellow green mint teal cyan blue indigo purple pink brown gray white black (a bare name works too)\",\"keep\":\"stays until erased, cleared or dismissed; otherwise a drawing fades after about 6 s\",\"icon\":\"icon=NAME, an SF Symbol name on label, card, step and answer (other clients may show none)\",\"width\":\"width=1..24 points (lines, arrows, outlines, ink)\",\"speed\":\"speed=slow|normal|fast or 50..4000 points per second (pen, marker, stroke)\",\"straight\":\"an arrow without its curve\"},\"limits\":{\"brain\":\"at most 12 draw lines per model turn, 24 per 10 s, 8 kept drawings, 2 answer cards per turn; over a limit the line is refused with feedback and the run goes on\",\"client\":\"at most 24 drawings on screen (the oldest one not kept fades first) and 8 kept (draw_limit); never over a secure text field (draw_secure_field: only the field's frame is read, never its value); drawing turned off by the user (draw_paused)\"},\"user\":\"One Esc clears every drawing (draw.event cleared); Esc twice still stops everything. A click on a drawing's outline, label or close button dismisses it; its context menu erases it or every drawing in its window. Drawings on a window or element follow it when it moves (draw.event moved).\",\"x-todo\":{\"windows\":\"TODO: not implemented; the Windows client does not send draw, so it only gets point and the v1 lines (which it acknowledges as no input).\",\"linux\":\"TODO: not implemented; same as Windows.\"}}";

pub const DEFS: &[Def] = &[
    Def {
        name: "Envelope",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false,\"allOf\":[{\"if\":{\"properties\":{\"type\":{\"const\":\"session.create\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/SessionCreate\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"input.text.append\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/InputTextAppend\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"input.audio.end\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/InputAudioEnd\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"computer.command.results\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/CommandResults\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"computer.input.nack\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/InputNack\"}}}},{\"if\":{\"properties\":{\"type\":{\"enum\":[\"task.activate\",\"task.dismiss\",\"task.finish\"]}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/TaskAction\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"confirm.reply\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/ConfirmReply\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"client.state\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/ClientState\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"media.frame.meta\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/FrameMeta\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"live.start\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/LiveStart\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"live.stop\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/Empty\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"ax.result\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/AXResult\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"ax.elements\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/AXElements\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"memory.set\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/MemorySet\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"routines.set\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/RoutinesSet\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"answer.insert\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/AnswerInsert\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"draw.event\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/DrawEvent\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"session.created\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/SessionCreated\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"computer.label.updated\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/LabelUpdated\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"computer.commands\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/Commands\"}}}},{\"if\":{\"properties\":{\"type\":{\"enum\":[\"computer.safety.started\",\"computer.safety.finished\"]}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/SafetyEvent\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"confirm.request\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/ConfirmRequest\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"ink.draw\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/InkDraw\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"say\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/Say\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"task.updated\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/TaskUpdated\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"clock.report\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/ClockReport\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"error\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/Error\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"live.state\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/LiveState\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"live.transcript\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/LiveTranscript\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"live.activity\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/LiveActivity\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"ax.query\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/AXQuery\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"selection.read\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/SelectionRead\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"selection.result\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/SelectionResult\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"selection.replace\"}}},\"then\":{\"$ref\":\"#/$defs/BrainEnvelope\",\"properties\":{\"data\":{\"$ref\":\"#/$defs/SelectionReplace\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"selection.replaced\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/SelectionReplaced\"}}}}]}",
        required: &["type", "data"],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[
            Prop {
                name: "type",
                description: None,
                schema: "{\"enum\":[\"session.create\",\"input.text.append\",\"input.audio.end\",\"computer.command.results\",\"computer.input.nack\",\"task.activate\",\"task.dismiss\",\"task.finish\",\"confirm.reply\",\"client.state\",\"media.frame.meta\",\"live.start\",\"live.stop\",\"ax.result\",\"ax.elements\",\"memory.set\",\"answer.insert\",\"draw.event\",\"routines.set\",\"session.created\",\"computer.label.updated\",\"computer.commands\",\"computer.safety.started\",\"computer.safety.finished\",\"confirm.request\",\"ink.draw\",\"say\",\"task.updated\",\"clock.report\",\"error\",\"live.state\",\"live.transcript\",\"live.activity\",\"ax.query\",\"selection.read\",\"selection.result\",\"selection.replace\",\"selection.replaced\"]}",
            },
            Prop {
                name: "id",
                description: None,
                schema: "{\"type\":\"string\",\"minLength\":1,\"maxLength\":128}",
            },
            Prop {
                name: "session",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"],\"maxLength\":128}",
            },
            Prop {
                name: "ts",
                description: None,
                schema: "{\"type\":\"number\",\"minimum\":0}",
            },
            Prop {
                name: "data",
                description: None,
                schema: "{\"type\":\"object\"}",
            },
        ],
    },
    Def {
        name: "BrainEnvelope",
        description: Some("The brain always fills id, session and ts."),
        body: "{}",
        required: &["type", "id", "session", "ts", "data"],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[],
    },
    Def {
        name: "InputAudioEnd",
        description: Some(
            "The push-to-talk release. speech_end is when the person stopped talking, on the client's wall clock in seconds, so a spoken turn is timed from the end of the utterance and not from the brain's receipt of the last block. Optional: a client that leaves it out is timed from receipt, which is the same number only when the audio was already on the socket.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &[],
        events: &["input.audio.end"],
        direction: Some("client-to-brain"),
        swift: Some("InputAudioEnd"),
        examples: &["{\"seq\":41,\"speech_end\":1766133000.412}"],
        properties: &[
            Prop {
                name: "seq",
                description: Some("The client's own media sequence number at the release."),
                schema: "{\"type\":\"integer\"}",
            },
            Prop {
                name: "speech_end",
                description: Some("Client wall clock (seconds) when the utterance ended."),
                schema: "{\"type\":\"number\"}",
            },
        ],
    },
    Def {
        name: "Empty",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &[],
        events: &["input.audio.end", "live.stop"],
        direction: Some("client-to-brain"),
        swift: None,
        examples: &["{}"],
        properties: &[],
    },
    Def {
        name: "Rect",
        description: None,
        body: "{\"type\":\"array\",\"items\":{\"type\":\"integer\"},\"minItems\":4,\"maxItems\":4}",
        required: &[],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[],
    },
    Def {
        name: "Size",
        description: None,
        body: "{\"type\":\"array\",\"items\":{\"type\":\"integer\",\"minimum\":0},\"minItems\":2,\"maxItems\":2}",
        required: &[],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[],
    },
    Def {
        name: "DisplayId",
        description: None,
        body: "{\"type\":\"integer\",\"minimum\":0,\"maximum\":4294967295}",
        required: &[],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[],
    },
    Def {
        name: "SessionCreate",
        description: Some(
            "First event of every session. capture \"screen\" (the default) sends the full display; \"app\" (Private mode) only target_app's windows. Without capture, a client that names target_app is treated as \"app\" (older clients). confirmations false: the brain never asks for confirmation (deny rules still apply). app_notes false: the user's per-app notes are never sent to the model in this session. Guide explains and points, never acts.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["mode", "modes"],
        events: &["session.create"],
        direction: Some("client-to-brain"),
        swift: Some("SessionCreate"),
        examples: &[
            "{\"client\":\"Drishti.app/0.2\",\"displays\":[{\"id\":1,\"width_pt\":1512,\"height_pt\":982,\"scale\":2,\"origin\":[0,0]}],\"modes\":[\"dry-run\"],\"mode\":\"dry-run\",\"input_backend\":\"dry-run\",\"capabilities\":[\"ax.query\",\"ax.elements\",\"live\",\"voice.out\"]}",
        ],
        properties: &[
            Prop {
                name: "client",
                description: None,
                schema: "{\"type\":\"string\",\"maxLength\":128}",
            },
            Prop {
                name: "displays",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"$ref\":\"#/$defs/Display\"}}",
            },
            Prop {
                name: "modes",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"enum\":[\"dry-run\",\"background\",\"drive\",\"guide\"]}}",
            },
            Prop {
                name: "mode",
                description: None,
                schema: "{\"enum\":[\"dry-run\",\"background\",\"drive\",\"guide\"]}",
            },
            Prop {
                name: "input_backend",
                description: None,
                schema: "{\"type\":\"string\",\"maxLength\":64}",
            },
            Prop {
                name: "target_app",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"],\"maxLength\":256}",
            },
            Prop {
                name: "capabilities",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"type\":\"string\"}}",
            },
            Prop {
                name: "drive_consent",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "capture",
                description: None,
                schema: "{\"enum\":[\"screen\",\"app\"]}",
            },
            Prop {
                name: "confirmations",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "platform",
                description: Some(
                    "The keyboard the planner writes for: ctrl shortcuts on windows and linux, cmd on macos. Absent: the brain assumes its own OS.",
                ),
                schema: "{\"enum\":[\"macos\",\"windows\",\"linux\"]}",
            },
            Prop {
                name: "app_notes",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "Display",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["id", "width_pt", "height_pt", "scale", "origin"],
        events: &[],
        direction: Some("client-to-brain"),
        swift: Some("DisplayInfo"),
        examples: &["{\"id\":1,\"width_pt\":1920,\"height_pt\":1080,\"scale\":1.25,\"origin\":[-1920,0]}"],
        properties: &[
            Prop {
                name: "id",
                description: None,
                schema: "{\"$ref\":\"#/$defs/DisplayId\"}",
            },
            Prop {
                name: "width_pt",
                description: None,
                schema: "{\"type\":\"number\",\"minimum\":0}",
            },
            Prop {
                name: "height_pt",
                description: None,
                schema: "{\"type\":\"number\",\"minimum\":0}",
            },
            Prop {
                name: "scale",
                description: None,
                schema: "{\"type\":\"number\",\"exclusiveMinimum\":0}",
            },
            Prop {
                name: "origin",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"type\":\"number\"},\"minItems\":2,\"maxItems\":2}",
            },
        ],
    },
    Def {
        name: "InputTextAppend",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["text"],
        events: &["input.text.append"],
        direction: Some("client-to-brain"),
        swift: Some("InputTextAppend"),
        examples: &[
            "{\"text\":\"show me a dry run\"}",
            "{\"text\":\"show me a dry run\",\"replay\":true}",
            "{\"text\":\"run weekly report\",\"routine_only\":true}",
        ],
        properties: &[
            Prop {
                name: "text",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "routine_only",
                description: Some(
                    "Explicit Run button. Reject if the named routine is absent. Never treat the name as a new planner prompt.",
                ),
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "replay",
                description: Some(
                    "true: a History replay. The title may be model text, so the task starts with origin model and is never remembered. Absent or false: typed by the user.",
                ),
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "RoutineStep",
        description: Some(
            "Resolve a role and label in the live table. A type step uses a one-based word in the original request, never an arbitrary command or a field value. A plan step hands off to the normal planner.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false,\"oneOf\":[{\"properties\":{\"action\":{\"const\":\"plan\"}},\"maxProperties\":1},{\"properties\":{\"action\":{\"enum\":[\"press\",\"focus\",\"plan\"]}},\"required\":[\"role\",\"label\"],\"maxProperties\":3},{\"properties\":{\"action\":{\"const\":\"type\"}},\"required\":[\"role\",\"label\",\"word\"]}]}",
        required: &["action"],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[
            Prop {
                name: "action",
                description: None,
                schema: "{\"enum\":[\"press\",\"focus\",\"type\",\"plan\"]}",
            },
            Prop {
                name: "role",
                description: None,
                schema: "{\"type\":\"string\",\"minLength\":1,\"maxLength\":64}",
            },
            Prop {
                name: "label",
                description: None,
                schema: "{\"type\":\"string\",\"minLength\":1,\"maxLength\":200}",
            },
            Prop {
                name: "word",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":1,\"maximum\":512}",
            },
        ],
    },
    Def {
        name: "RoutinePlan",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["request", "target", "steps"],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[
            Prop {
                name: "request",
                description: None,
                schema: "{\"type\":\"string\",\"minLength\":1,\"maxLength\":512}",
            },
            Prop {
                name: "target",
                description: None,
                schema: "{\"type\":\"string\",\"minLength\":1,\"maxLength\":256}",
            },
            Prop {
                name: "steps",
                description: None,
                schema: "{\"type\":\"array\",\"minItems\":1,\"maxItems\":40,\"items\":{\"$ref\":\"#/$defs/RoutineStep\"}}",
            },
        ],
    },
    Def {
        name: "RoutinesSet",
        description: Some(
            "Opt-in only. Replace this session's in-memory routines after session.created advertises support. An empty list clears them. This message never starts a task.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["routines"],
        events: &["routines.set"],
        direction: Some("client-to-brain"),
        swift: None,
        examples: &[
            "{\"routines\":[]}",
            "{\"routines\":[{\"name\":\"weekly report\",\"plan\":{\"request\":\"Export this week\",\"target\":\"FixtureApp\",\"steps\":[{\"action\":\"press\",\"role\":\"AXButton\",\"label\":\"Export\"}]}}]}",
        ],
        properties: &[Prop {
            name: "routines",
            description: None,
            schema: "{\"type\":\"array\",\"maxItems\":32,\"items\":{\"type\":\"object\",\"required\":[\"name\",\"plan\"],\"additionalProperties\":false,\"properties\":{\"name\":{\"type\":\"string\",\"minLength\":1,\"maxLength\":80},\"plan\":{\"$ref\":\"#/$defs/RoutinePlan\"}}}}",
        }],
    },
    Def {
        name: "MemorySet",
        description: Some(
            "The user's local memory (recent tasks, stated preferences) as planner context. The brain keeps it in the session only, adds it to the planner prompt, and leaves it out of run logs. Empty clears it.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["text"],
        events: &["memory.set"],
        direction: Some("client-to-brain"),
        swift: None,
        examples: &["{\"text\":\"Stated preferences: I use Arc\"}", "{\"text\":\"\"}"],
        properties: &[Prop {
            name: "text",
            description: None,
            schema: "{\"type\":\"string\",\"maxLength\":2000}",
        }],
    },
    Def {
        name: "AnswerInsert",
        description: Some(
            "Type an answer into the focused field: one type line through the safety gate in the session's mode. Whitespace is collapsed and Unicode control and format characters are removed. A run that does not end ok sends error code insert.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["text"],
        events: &["answer.insert"],
        direction: Some("client-to-brain"),
        swift: None,
        examples: &["{\"text\":\"The meeting is at 3 pm.\"}"],
        properties: &[Prop {
            name: "text",
            description: None,
            schema: "{\"type\":\"string\",\"minLength\":1,\"maxLength\":2000}",
        }],
    },
    Def {
        name: "DrawEvent",
        description: Some(
            "Something happened to the model's drawings that it did not do: the user cleared them (Esc, menu) or dismissed one, a drawing moved with its window or element (look again before clicking), or the user paused or resumed drawing. The brain turns it into one feedback line for the planner. ids are the drawings' @ids, when they had one. Only from clients with the draw capability. TODO: Windows and Linux.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["kind"],
        events: &["draw.event"],
        direction: Some("client-to-brain"),
        swift: Some("DrawEvent"),
        examples: &[
            "{\"kind\":\"cleared\",\"by\":\"user\"}",
            "{\"kind\":\"moved\",\"ids\":[\"save\"],\"by\":\"client\"}",
        ],
        properties: &[
            Prop {
                name: "kind",
                description: None,
                schema: "{\"enum\":[\"cleared\",\"dismissed\",\"moved\",\"paused\",\"resumed\"]}",
            },
            Prop {
                name: "ids",
                description: None,
                schema: "{\"type\":\"array\",\"maxItems\":32,\"items\":{\"type\":\"string\",\"pattern\":\"^[A-Za-z0-9_-]{1,24}$\"}}",
            },
            Prop {
                name: "by",
                description: None,
                schema: "{\"enum\":[\"user\",\"client\"]}",
            },
        ],
    },
    Def {
        name: "CommandResults",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["results"],
        events: &["computer.command.results"],
        direction: Some("client-to-brain"),
        swift: Some("CommandResults"),
        examples: &[
            "{\"results\":[{\"cmd_id\":\"0001\",\"ok\":true,\"at\":1.25,\"observed\":{\"via\":\"dry-run\",\"planned\":[\"mouse_move 640 360\"]}}]}",
        ],
        properties: &[Prop {
            name: "results",
            description: None,
            schema: "{\"type\":\"array\",\"items\":{\"$ref\":\"#/$defs/CommandResult\"}}",
        }],
    },
    Def {
        name: "CommandResult",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["cmd_id", "ok", "at"],
        events: &[],
        direction: Some("client-to-brain"),
        swift: Some("CommandResult"),
        examples: &["{\"cmd_id\":\"0002\",\"ok\":false,\"at\":2.5,\"error\":\"stale_target\"}"],
        properties: &[
            Prop {
                name: "cmd_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "ok",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "at",
                description: Some("Client clock (the session ts clock) when the OS event was posted."),
                schema: "{\"type\":\"number\"}",
            },
            Prop {
                name: "started",
                description: Some(
                    "Client wall clock (seconds) when this client began to carry the line out. The brain's spoken-turn clock stops here.",
                ),
                schema: "{\"type\":\"number\"}",
            },
            Prop {
                name: "error",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "observed",
                description: None,
                schema: "{\"type\":\"object\"}",
            },
        ],
    },
    Def {
        name: "InputNack",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["scope", "cmd_ids", "released"],
        events: &["computer.input.nack"],
        direction: Some("client-to-brain"),
        swift: Some("InputNack"),
        examples: &["{\"scope\":\"escape\",\"cmd_ids\":[\"0003\"],\"released\":[]}"],
        properties: &[
            Prop {
                name: "scope",
                description: None,
                schema: "{\"enum\":[\"user-input\",\"escape\",\"permission\"]}",
            },
            Prop {
                name: "cmd_ids",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"type\":\"string\"}}",
            },
            Prop {
                name: "released",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"type\":\"string\"}}",
            },
        ],
    },
    Def {
        name: "TaskAction",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["task_id"],
        events: &["task.activate", "task.dismiss", "task.finish"],
        direction: Some("client-to-brain"),
        swift: None,
        examples: &["{\"task_id\":1}"],
        properties: &[Prop {
            name: "task_id",
            description: None,
            schema: "{\"type\":[\"integer\",\"string\"]}",
        }],
    },
    Def {
        name: "ConsentReply",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["consent_id", "approved"],
        events: &["consent.reply"],
        direction: Some("client-to-brain"),
        swift: Some("ConsentReply"),
        examples: &["{\"consent_id\":\"consent:6f2a1c9b0d4e8a31\",\"approved\":true}"],
        properties: &[
            Prop {
                name: "consent_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "approved",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "unavailable",
                description: Some("This client could not show the lines, so the person was never asked."),
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "ConfirmReply",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["confirm_id", "approved"],
        events: &["confirm.reply"],
        direction: Some("client-to-brain"),
        swift: Some("ConfirmReply"),
        examples: &["{\"confirm_id\":\"0004\",\"approved\":false}"],
        properties: &[
            Prop {
                name: "confirm_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "approved",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "unavailable",
                description: Some("The desktop client could not show its confirmation window."),
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "ClientState",
        description: Some(
            "Sent on change. With a target app, frontmost_app is the target's name or null: another app's name is never sent.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["held", "pointer"],
        events: &["client.state"],
        direction: Some("client-to-brain"),
        swift: Some("ClientState"),
        examples: &["{\"held\":[],\"frontmost_app\":null,\"pointer\":{\"x\":600,\"y\":400}}"],
        properties: &[
            Prop {
                name: "held",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"type\":\"string\"}}",
            },
            Prop {
                name: "frontmost_app",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "pointer",
                description: None,
                schema: "{\"type\":\"object\",\"required\":[\"x\",\"y\"],\"additionalProperties\":false,\"properties\":{\"x\":{\"type\":\"number\"},\"y\":{\"type\":\"number\"}}}",
            },
            Prop {
                name: "drive_consent",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "ax_focus",
                description: Some(
                    "The focused element of the target app (the frontmost app without a target): what Space or Return would press. title is its name (title, description, placeholder, help, else its nearest named ancestor); context is the title and text of the dialog around it. Never a value.",
                ),
                schema: "{\"type\":\"object\",\"required\":[\"role\",\"title\"],\"additionalProperties\":false,\"properties\":{\"role\":{\"type\":\"string\"},\"title\":{\"type\":\"string\"},\"context\":{\"type\":\"string\"},\"is_password\":{\"type\":\"boolean\"},\"native_focus\":{\"type\":\"boolean\"},\"native_focus_id\":{\"type\":\"string\",\"description\":\"Opaque identity of the client’s verified writable text field.\"},\"after_cmd\":{\"type\":\"string\",\"description\":\"cmd_id of the last command the client had run when it read this focus; the brain ignores a focus read that a later focus-moving command may have made stale.\"}}}",
            },
        ],
    },
    Def {
        name: "FrameMeta",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["seq"],
        events: &["media.frame.meta"],
        direction: Some("client-to-brain"),
        swift: Some("FrameMeta"),
        examples: &[
            "{\"seq\":17,\"width\":1280,\"height\":800,\"display\":1,\"scale\":2,\"changed_rect\":[]}",
            "{\"seq\":18,\"width\":1280,\"height\":800,\"display\":1,\"scale\":2,\"changed_rect\":[],\"captured\":12.483}",
        ],
        properties: &[
            Prop {
                name: "seq",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":0,\"maximum\":4294967295}",
            },
            Prop {
                name: "width",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":0}",
            },
            Prop {
                name: "height",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":0}",
            },
            Prop {
                name: "display",
                description: None,
                schema: "{\"$ref\":\"#/$defs/DisplayId\"}",
            },
            Prop {
                name: "scale",
                description: None,
                schema: "{\"type\":\"number\"}",
            },
            Prop {
                name: "changed_rect",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"type\":\"integer\"},\"maxItems\":4}",
            },
            Prop {
                name: "region",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"type\":\"number\"},\"minItems\":4,\"maxItems\":4}",
            },
            Prop {
                name: "windows",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":0}",
            },
            Prop {
                name: "captured",
                description: Some(
                    "When the frame's pixels were captured, on the same client clock as the frame's ts and a command result's at (never later than ts). The brain counts a frame captured after an input's at as showing that input, even when it arrives before the acknowledgement, and never one captured before. Without it the brain counts frames that arrive after the acknowledgement.",
                ),
                schema: "{\"type\":\"number\"}",
            },
        ],
    },
    Def {
        name: "LiveStart",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &[],
        events: &["live.start"],
        direction: Some("client-to-brain"),
        swift: Some("LiveStart"),
        examples: &["{}", "{\"provider\":\"gemini-live\",\"speak\":true}"],
        properties: &[
            Prop {
                name: "provider",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "speak",
                description: Some(
                    "Play the live model's voice. Spoken replies are opt-in: anything but true keeps it silent (transcripts still arrive).",
                ),
                schema: "{\"type\":[\"boolean\",\"null\"]}",
            },
        ],
    },
    Def {
        name: "AXElement",
        description: Some(
            "One element of the target app. Secure (password) fields and everything under them are never listed.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["role", "x", "y", "w", "h"],
        events: &[],
        direction: Some("client-to-brain"),
        swift: Some("AXElementInfo"),
        examples: &[
            "{\"n\":2,\"role\":\"field\",\"placeholder\":\"Search\",\"enabled\":false,\"x\":10,\"y\":20,\"w\":200,\"h\":24}",
        ],
        properties: &[
            Prop {
                name: "n",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":1}",
            },
            Prop {
                name: "role",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "title",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "label",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "placeholder",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "value",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "enabled",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "help",
                description: Some("AX help text (tooltip)."),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "ancestor",
                description: Some("For an element with no name: its nearest named ancestor (not a window)."),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "dialog",
                description: Some("The title and text of the sheet, dialog or alert the element sits in."),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "x",
                description: None,
                schema: "{\"type\":\"integer\"}",
            },
            Prop {
                name: "y",
                description: None,
                schema: "{\"type\":\"integer\"}",
            },
            Prop {
                name: "w",
                description: None,
                schema: "{\"type\":\"integer\"}",
            },
            Prop {
                name: "h",
                description: None,
                schema: "{\"type\":\"integer\"}",
            },
        ],
    },
    Def {
        name: "AXResult",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["query_id", "elements"],
        events: &["ax.result"],
        direction: Some("client-to-brain"),
        swift: Some("AXResult"),
        examples: &[
            "{\"query_id\":\"ax_1\",\"app\":\"FixtureApp\",\"elements\":[{\"role\":\"button\",\"title\":\"Search\",\"x\":700,\"y\":130,\"w\":68,\"h\":28}],\"frame\":[1280,800]}",
        ],
        properties: &[
            Prop {
                name: "query_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "app",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "elements",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"$ref\":\"#/$defs/AXElement\"}}",
            },
            Prop {
                name: "windows",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"$ref\":\"#/$defs/Rect\"}}",
            },
            Prop {
                name: "frame",
                description: None,
                schema: "{\"$ref\":\"#/$defs/Size\"}",
            },
        ],
    },
    Def {
        name: "AXElements",
        description: Some("Only from a client bound to one target app (pid plus start time)."),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["table", "frame_seq", "frame"],
        events: &["ax.elements"],
        direction: Some("client-to-brain"),
        swift: Some("AXElements"),
        examples: &[
            "{\"table\":\"t1\",\"frame_seq\":17,\"frame\":[1280,800],\"elements\":[{\"n\":1,\"role\":\"button\",\"title\":\"Search\",\"x\":700,\"y\":130,\"w\":68,\"h\":28}]}",
        ],
        properties: &[
            Prop {
                name: "table",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "frame_seq",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":0,\"maximum\":4294967295}",
            },
            Prop {
                name: "frame",
                description: None,
                schema: "{\"$ref\":\"#/$defs/Size\"}",
            },
            Prop {
                name: "elements",
                description: None,
                schema: "{\"type\":\"array\",\"maxItems\":150,\"items\":{\"$ref\":\"#/$defs/AXElement\"}}",
            },
            Prop {
                name: "truncated",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "unchanged",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "SessionCreated",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["session", "brain"],
        events: &["session.created"],
        direction: Some("brain-to-client"),
        swift: Some("SessionCreated"),
        examples: &[
            "{\"session\":\"s_1\",\"brain\":\"drishti/0.2\",\"provider\":\"fake:demo\",\"decider\":\"local\",\"voice_local\":false}",
        ],
        properties: &[
            Prop {
                name: "session",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "brain",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "provider",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "decider",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "routines",
                description: Some("The brain accepts routines.set from this client."),
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "voice_local",
                description: Some("speech-to-text runs on this Mac (whisper-local); Live is refused"),
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "LabelUpdated",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["label"],
        events: &["computer.label.updated"],
        direction: Some("brain-to-client"),
        swift: Some("LabelUpdated"),
        examples: &["{\"label\":\"Listening\"}"],
        properties: &[
            Prop {
                name: "label",
                description: None,
                schema: "{\"type\":\"string\",\"examples\":[\"Listening\",\"Thinking\",\"Working\",\"Paused\",\"Waiting for you\",\"Idle\"]}",
            },
            Prop {
                name: "detail",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
        ],
    },
    Def {
        name: "Commands",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["cmds"],
        events: &["computer.commands"],
        direction: Some("brain-to-client"),
        swift: Some("CommandsEvent"),
        examples: &[
            "{\"cmds\":[{\"cmd_id\":\"0001\",\"line\":\"click 640 360\",\"seq\":17,\"frame_seq\":17,\"mode\":\"dry-run\",\"target\":{\"x\":640,\"y\":360,\"display\":1}}]}",
        ],
        properties: &[
            Prop {
                name: "cmds",
                description: None,
                schema: "{\"type\":\"array\",\"items\":{\"$ref\":\"#/$defs/WireCommand\"}}",
            },
            Prop {
                name: "turn",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "frame_seq",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":0}",
            },
        ],
    },
    Def {
        name: "WireCommand",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["cmd_id", "line"],
        events: &[],
        direction: Some("brain-to-client"),
        swift: Some("WireCommand"),
        examples: &[
            "{\"cmd_id\":\"0003\",\"line\":\"press #2\",\"seq\":18,\"frame_seq\":18,\"mode\":\"background\",\"element\":{\"table\":\"t1\",\"n\":2}}",
        ],
        properties: &[
            Prop {
                name: "cmd_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "line",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "seq",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":0}",
            },
            Prop {
                name: "frame_seq",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":0}",
            },
            Prop {
                name: "mode",
                description: None,
                schema: "{\"enum\":[\"dry-run\",\"background\",\"drive\",\"guide\"]}",
            },
            Prop {
                name: "target",
                description: None,
                schema: "{\"type\":\"object\",\"required\":[\"x\",\"y\"],\"additionalProperties\":false,\"properties\":{\"x\":{\"type\":\"number\"},\"y\":{\"type\":\"number\"},\"display\":{\"$ref\":\"#/$defs/DisplayId\"}}}",
            },
            Prop {
                name: "element",
                description: None,
                schema: "{\"type\":\"object\",\"required\":[\"table\",\"n\"],\"additionalProperties\":false,\"properties\":{\"table\":{\"type\":\"string\"},\"n\":{\"type\":\"integer\",\"minimum\":1}}}",
            },
            Prop {
                name: "native_focus_id",
                description: Some(
                    "For type, the exact focused text field report the brain used. The reporting client refuses if focus no longer matches.",
                ),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "ax_only",
                description: Some(
                    "Only with an element line that took the safety gate's fast path: act through AX only. If the element refuses AX focus, refuse the line with `ax_focus_failed` instead of clicking or typing at its centre; the brain checks it the normal way and sends it again without this flag.",
                ),
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "image",
                description: Some(
                    "Only with a `copy X Y W H` line: that region of frame `frame_seq`, cut by the brain, for the client to put on the clipboard.",
                ),
                schema: "{\"type\":\"object\",\"required\":[\"png\"],\"additionalProperties\":false,\"properties\":{\"png\":{\"type\":\"string\",\"description\":\"base64 PNG\"},\"width\":{\"type\":\"integer\",\"minimum\":1},\"height\":{\"type\":\"integer\",\"minimum\":1}}}",
            },
        ],
    },
    Def {
        name: "SafetyEvent",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["cmd_id"],
        events: &["computer.safety.started", "computer.safety.finished"],
        direction: Some("brain-to-client"),
        swift: Some("SafetyEvent"),
        examples: &[
            "{\"cmd_id\":\"0001\",\"risk\":0.1,\"outcome\":\"allow\",\"reason\":\"low risk\"}",
            "{\"cmd_id\":\"0002\",\"target\":{\"x\":734,\"y\":144,\"display\":1},\"frame_seq\":18}",
            "{\"cmd_id\":\"0002\",\"withdrawn\":true}",
        ],
        properties: &[
            Prop {
                name: "cmd_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "risk",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "outcome",
                description: None,
                schema: "{\"enum\":[\"allow\",\"confirm\",\"block\"]}",
            },
            Prop {
                name: "reason",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "target",
                description: Some(
                    "Only on `computer.safety.started` for a line that acts at a point: where it will act, in pixels of frame `frame_seq`, so the overlay can fly there while the gate decides. Feedback only: nothing is posted until `computer.commands` brings the line, and a blocked line never comes.",
                ),
                schema: "{\"type\":\"object\",\"required\":[\"x\",\"y\"],\"additionalProperties\":false,\"properties\":{\"x\":{\"type\":\"number\"},\"y\":{\"type\":\"number\"},\"display\":{\"$ref\":\"#/$defs/DisplayId\"}}}",
            },
            Prop {
                name: "frame_seq",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":0}",
            },
            Prop {
                name: "withdrawn",
                description: Some(
                    "Only on a second `computer.safety.finished` for a line that sent a `target` but was not sent after all (blocked, declined, stale target, repeat guard, stopped): the overlay goes back from that target.",
                ),
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "ConsentRequest",
        description: Some(
            "May this session look at the screen. Asked once per set of recipients, before the first frame; the brain keeps the answer. A client that cannot show the lines answers unavailable, and a question that is not answered is not a yes.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["consent_id", "key", "lines"],
        events: &["consent.request"],
        direction: Some("brain-to-client"),
        swift: Some("ConsentRequest"),
        examples: &[
            "{\"consent_id\":\"consent:6f2a1c9b0d4e8a31\",\"key\":\"6f2a1c9b0d4e8a31\",\"lines\":[\"What leaves this machine while Drishti works:\",\"  planner -> api.example.test: the screen it is shown, and the words you said\"]}",
        ],
        properties: &[
            Prop {
                name: "consent_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "key",
                description: Some(
                    "The recipient set this question is about, as the brain names it. A different set asks again.",
                ),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "lines",
                description: Some("The disclosure itself, line by line: what leaves this machine and where it goes."),
                schema: "{\"type\":\"array\",\"items\":{\"type\":\"string\"}}",
            },
        ],
    },
    Def {
        name: "ConfirmRequest",
        description: Some("A client without UI answers from its policy; the default is deny. A timeout is a denial."),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["confirm_id", "summary", "countdown_s"],
        events: &["confirm.request"],
        direction: Some("brain-to-client"),
        swift: Some("ConfirmRequest"),
        examples: &[
            "{\"confirm_id\":\"0004\",\"cmd_id\":\"0004\",\"summary\":\"press return (send)\",\"countdown_s\":60}",
        ],
        properties: &[
            Prop {
                name: "confirm_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "cmd_id",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "summary",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "countdown_s",
                description: None,
                schema: "{\"type\":\"number\"}",
            },
            Prop {
                name: "line",
                description: Some("Exact command line for a client that binds the question to a dispatch."),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "binding",
                description: None,
                schema: "{\"type\":\"object\",\"additionalProperties\":false,\"required\":[\"point\",\"window\",\"role\",\"name\",\"bounds\",\"runtime_id\",\"focus_id\"],\"properties\":{\"point\":{\"type\":[\"array\",\"null\"],\"minItems\":2,\"maxItems\":2,\"items\":{\"type\":\"integer\"}},\"window\":{\"type\":\"string\"},\"role\":{\"type\":\"string\"},\"name\":{\"type\":\"string\"},\"bounds\":{\"type\":\"array\",\"minItems\":4,\"maxItems\":4,\"items\":{\"type\":\"integer\"}},\"runtime_id\":{\"type\":\"array\",\"minItems\":1,\"items\":{\"type\":\"integer\"}},\"focus_id\":{\"type\":\"array\",\"minItems\":1,\"items\":{\"type\":\"integer\"}}}}",
            },
        ],
    },
    Def {
        name: "InkDraw",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["shape", "params"],
        events: &["ink.draw"],
        direction: Some("brain-to-client"),
        swift: Some("InkDraw"),
        examples: &[
            "{\"shape\":\"rect\",\"params\":{\"x\":10,\"y\":10,\"w\":40,\"h\":20},\"color\":\"#4285ff\",\"ttl_ms\":1200}",
        ],
        properties: &[
            Prop {
                name: "shape",
                description: None,
                schema: "{\"enum\":[\"circle\",\"rect\",\"arrow\",\"line\",\"text\",\"clear\"]}",
            },
            Prop {
                name: "params",
                description: None,
                schema: "{\"type\":\"object\"}",
            },
            Prop {
                name: "color",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "ttl_ms",
                description: None,
                schema: "{\"type\":\"integer\",\"minimum\":0}",
            },
        ],
    },
    Def {
        name: "Say",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["text"],
        events: &["say"],
        direction: Some("brain-to-client"),
        swift: Some("SayEvent"),
        examples: &["{\"text\":\"This is a dry run.\"}"],
        properties: &[Prop {
            name: "text",
            description: None,
            schema: "{\"type\":\"string\"}",
        }],
    },
    Def {
        name: "TaskUpdated",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["task_id", "state", "title"],
        events: &["task.updated"],
        direction: Some("brain-to-client"),
        swift: Some("TaskUpdated"),
        examples: &[
            "{\"task_id\":1,\"state\":\"active\",\"title\":\"show me a dry run\",\"notes\":[],\"origin\":\"user\"}",
        ],
        properties: &[
            Prop {
                name: "task_id",
                description: None,
                schema: "{\"type\":[\"integer\",\"string\"]}",
            },
            Prop {
                name: "state",
                description: None,
                schema: "{\"enum\":[\"active\",\"queued\",\"done\",\"stopped\"]}",
            },
            Prop {
                name: "title",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "notes",
                description: None,
                schema: "{\"oneOf\":[{\"type\":\"array\",\"items\":{\"type\":\"string\"}},{\"type\":\"string\"}]}",
            },
            Prop {
                name: "routine",
                description: Some(
                    "A candidate for the user to review and explicitly save, only on successful user tasks.",
                ),
                schema: "{\"$ref\":\"#/$defs/RoutinePlan\"}",
            },
            Prop {
                name: "origin",
                description: Some(
                    "user: typed, spoken or re-activated in the app; model: added by the model, delegated by the Live model or started by an MCP client; re-activation keeps the origin. Memory keeps only user tasks.",
                ),
                schema: "{\"enum\":[\"user\",\"model\"]}",
            },
        ],
    },
    Def {
        name: "ClockReport",
        description: Some("The six clocks of one command, in ms. null when a clock was not measured."),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["cmd_id"],
        events: &["clock.report"],
        direction: Some("brain-to-client"),
        swift: Some("ClockReport"),
        examples: &[
            "{\"cmd_id\":\"0001\",\"obs\":12.5,\"net\":1.0,\"inf\":300.0,\"line\":20.0,\"disp\":3.0,\"app\":null,\"fb\":null}",
        ],
        properties: &[
            Prop {
                name: "cmd_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "obs",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "net",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "inf",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "line",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "disp",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "app",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "fb",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
        ],
    },
    Def {
        name: "Error",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["code", "message"],
        events: &["error"],
        direction: Some("brain-to-client"),
        swift: Some("ErrorEvent"),
        examples: &["{\"code\":\"dry_run_only\",\"message\":\"a scripted model plans in dry-run only\"}"],
        properties: &[
            Prop {
                name: "code",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "message",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
        ],
    },
    Def {
        name: "LiveState",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["on"],
        events: &["live.state"],
        direction: Some("brain-to-client"),
        swift: Some("LiveState"),
        examples: &["{\"on\":true,\"provider\":\"fake-live\",\"fps\":1,\"audio_rate\":24000}"],
        properties: &[
            Prop {
                name: "on",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "provider",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "fps",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "audio_rate",
                description: None,
                schema: "{\"type\":\"integer\"}",
            },
            Prop {
                name: "error",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
        ],
    },
    Def {
        name: "LiveTranscript",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["role", "text"],
        events: &["live.transcript"],
        direction: Some("brain-to-client"),
        swift: Some("LiveTranscript"),
        examples: &["{\"role\":\"agent\",\"text\":\"Opening the search field\",\"final\":false}"],
        properties: &[
            Prop {
                name: "role",
                description: None,
                schema: "{\"enum\":[\"user\",\"agent\"]}",
            },
            Prop {
                name: "text",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "final",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "LiveActivity",
        description: None,
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["who", "active"],
        events: &["live.activity"],
        direction: Some("brain-to-client"),
        swift: Some("LiveActivity"),
        examples: &["{\"who\":\"agent\",\"active\":false,\"interrupted\":true}"],
        properties: &[
            Prop {
                name: "who",
                description: None,
                schema: "{\"enum\":[\"user\",\"agent\"]}",
            },
            Prop {
                name: "active",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "interrupted",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "AXQuery",
        description: Some(
            "Only sent to clients whose session.create capabilities include ax.query. The answer holds only the bound target app's elements, or the frontmost app's in a session without a target.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["query_id"],
        events: &["ax.query"],
        direction: Some("brain-to-client"),
        swift: Some("AXQuery"),
        examples: &["{\"query_id\":\"ax_1\"}"],
        properties: &[
            Prop {
                name: "query_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "app",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
        ],
    },
    Def {
        name: "SelectionRead",
        description: Some(
            "Only sent to clients whose session.create capabilities include selection.read. Asks for the text selected right now in the app input goes to, with the app and window it came from. A client with nothing selected answers with a null text, which is not an error.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["query_id"],
        events: &["selection.read"],
        direction: Some("brain-to-client"),
        swift: Some("SelectionRead"),
        examples: &["{\"query_id\":\"sel_1\"}"],
        properties: &[Prop {
            name: "query_id",
            description: None,
            schema: "{\"type\":\"string\"}",
        }],
    },
    Def {
        name: "SelectionResult",
        description: Some(
            "The selected text, or null when nothing is selected. `app` and `window` are what the text came from, so a replacement can be refused when the selection has moved since it was read.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["query_id", "text"],
        events: &["selection.result"],
        direction: Some("client-to-brain"),
        swift: Some("SelectionResult"),
        examples: &[
            "{\"query_id\":\"sel_1\",\"text\":\"hey can u send it asap\",\"app\":\"Notepad\",\"window\":\"Untitled - Notepad\"}",
        ],
        properties: &[
            Prop {
                name: "query_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "text",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"],\"maxLength\":20000}",
            },
            Prop {
                name: "app",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "window",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "reason",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"],\"maxLength\":200}",
            },
        ],
    },
    Def {
        name: "SelectionReplace",
        description: Some(
            "Replace the current selection with `text`, but only while the selection is still the text in `expect`. A client that finds anything else selected answers ok=false and changes nothing: a selection the person moved is never overwritten.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["query_id", "text", "expect"],
        events: &["selection.replace"],
        direction: Some("brain-to-client"),
        swift: Some("SelectionReplace"),
        examples: &[
            "{\"query_id\":\"sel_2\",\"text\":\"Could you please send it as soon as possible?\",\"expect\":\"hey can u send it asap\"}",
        ],
        properties: &[
            Prop {
                name: "query_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "text",
                description: None,
                schema: "{\"type\":\"string\",\"maxLength\":20000}",
            },
            Prop {
                name: "expect",
                description: None,
                schema: "{\"type\":\"string\",\"maxLength\":20000}",
            },
        ],
    },
    Def {
        name: "SelectionReplaced",
        description: Some(
            "Whether the replacement was made. False with a reason when the selection was not the expected text any more, when the app refused the edit, or when the client cannot write into the selection.",
        ),
        body: "{\"type\":\"object\",\"additionalProperties\":false}",
        required: &["query_id", "ok"],
        events: &["selection.replaced"],
        direction: Some("client-to-brain"),
        swift: Some("SelectionReplaced"),
        examples: &["{\"query_id\":\"sel_2\",\"ok\":false,\"reason\":\"selection_changed\"}"],
        properties: &[
            Prop {
                name: "query_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "ok",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "reason",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"],\"maxLength\":200}",
            },
        ],
    },
];
