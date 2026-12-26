//! The document, as data: every payload, its properties, its events and its
//! examples, in one table that [`crate::schema::document`] turns into JSON.
//!
//! This is the source of `protocol/drishti-protocol.v1.json`; nothing edits that
//! file by hand. `tests/spec.rs` holds three things together: this table, the
//! document it produces, and the types in this crate.

use crate::spec_types::{Def, Prop};

pub const ID: &str = "urn:drishti:protocol:v1";
pub const TITLE: &str = "Drishti client-brain protocol v1";
pub const DESCRIPTION: &str = "The contract between a Drishti client and the brain: one WebSocket per session, one JSON envelope per text frame, one media packet per binary frame. The schema is generated from the Rust types in clients/protocol and checked against them, so a payload here and a payload there cannot disagree.";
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
    "vault.redact",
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
/// `x-media`: the header layout and the kinds.
pub const MEDIA: &str = "{\"byte_order\":\"header big endian, PCM16 samples little endian\",\"frame_meta_event\":\"media.frame.meta\",\"header_bytes\":13,\"header_fields\":[\"kind:uint8\",\"ts:float64\",\"seq:uint32\"],\"header_struct\":\">BdI\",\"kinds\":{\"1\":{\"direction\":\"client-to-brain\",\"name\":\"screen_frame\",\"payload\":\"JPEG\"},\"2\":{\"direction\":\"client-to-brain\",\"name\":\"audio_in\",\"payload\":\"PCM16 24 kHz mono\"},\"3\":{\"direction\":\"brain-to-client\",\"name\":\"voice_out\",\"payload\":\"PCM16 24 kHz mono\"},\"4\":{\"direction\":\"brain-to-client\",\"name\":\"voice_stop\",\"payload\":\"none (empty)\"},\"5\":{\"direction\":\"brain-to-client\",\"name\":\"voice_start\",\"payload\":\"none (empty)\"}}}";
/// `x-draw`: the drawing lines, options, limits and user controls.
pub const DRAW: &str = "{\"description\":\"Drawing on the user's screen: shapes, ink and the written answer card, sent as ordinary computer.commands lines (acknowledged with observed.via overlay, never posting input) in every mode, Guide included. The brain sends the lines below only to clients whose session.create capabilities include draw; without it only point and the four v1 lines (circle X Y R, arrow X1 Y1 X2 Y2, highlight X Y W H, clear) go out. draw.visible: the client lets its drawing layer into the frames it sends, so the model sees its own marks. Coordinates are frame pixels; #N is an element of the named table (WireCommand.element) and the drawing follows that element. The macOS client implements all of it.\",\"limits\":{\"brain\":\"at most 12 draw lines per model turn, 24 per 10 s, 8 kept drawings, 2 answer cards per turn; over a limit the line is refused with feedback and the run goes on\",\"client\":\"at most 24 drawings on screen (the oldest one not kept fades first) and 8 kept (draw_limit); never over a secure text field (draw_secure_field: only the field's frame is read, never its value); drawing turned off by the user (draw_paused)\"},\"lines\":[\"box X Y W H [\\\"label\\\"] | box #N [\\\"label\\\"]   (highlight is the same shape)\",\"circle X Y R [\\\"label\\\"] | circle #N\",\"ellipse X Y W H [\\\"label\\\"] | ellipse #N\",\"line X1 Y1 X2 Y2\",\"arrow X1 Y1 X2 Y2 [\\\"label\\\"] | arrow #N [\\\"label\\\"]   (curved unless straight)\",\"stroke X1 Y1 X2 Y2 ...   (2-48 points, smoothed)\",\"step K X Y [\\\"label\\\"] | step K #N [\\\"label\\\"]   (numbered badge, K 1-99)\",\"label X Y \\\"text\\\" | label #N \\\"text\\\"   (1-120 chars, one line)\",\"card X Y \\\"text\\\" | card #N \\\"text\\\"   (glass card, up to 600 chars, \\\\n for lines)\",\"text X Y \\\"text\\\"\",\"pen X Y DX DY [DX DY ...] | marker X Y DX DY [...]   (ink drawn at a pace from X Y, 1-64 relative moves; marker is a highlighter)\",\"erase @id | erase X Y W H\",\"clear\",\"answer \\\"markdown\\\" | answer #N \\\"...\\\" | answer X Y \\\"...\\\"   (written answer card, up to 4000 chars)\"],\"options\":{\"@id\":\"1-24 of [A-Za-z0-9_-]; a later line with the same id replaces the drawing, erase @id removes it\",\"color\":\"color=NAME or color=#RRGGBB[AA]; names: red orange yellow green mint teal cyan blue indigo purple pink brown gray white black (a bare name works too)\",\"icon\":\"icon=NAME, an SF Symbol name on label, card, step and answer (other clients may show none)\",\"keep\":\"stays until erased, cleared or dismissed; otherwise a drawing fades after about 6 s\",\"speed\":\"speed=slow|normal|fast or 50..4000 points per second (pen, marker, stroke)\",\"straight\":\"an arrow without its curve\",\"width\":\"width=1..24 points (lines, arrows, outlines, ink)\"},\"user\":\"One Esc clears every drawing (draw.event cleared); Esc twice still stops everything. A click on a drawing's outline, label or close button dismisses it; its context menu erases it or every drawing in its window. Drawings on a window or element follow it when it moves (draw.event moved).\",\"x-todo\":{\"linux\":\"Not implemented yet: the Windows and Linux clients do not draw.\",\"windows\":\"Not implemented yet: a client that does not send draw only receives point and the v1 lines, which it acknowledges as carrying no input.\"}}";

pub const DEFS: &[Def] = &[
    Def {
        name: "AXElement",
        description: Some(
            "One row of an element table: a control or a piece of content in the target app, with the names and the rectangle the client read for it. Secure text fields and everything under them are never listed.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["role", "x", "y", "w", "h"],
        events: &[],
        direction: Some("client-to-brain"),
        swift: Some("AXElementInfo"),
        examples: &[
            "{\"enabled\":false,\"h\":24,\"n\":2,\"placeholder\":\"Search\",\"role\":\"field\",\"w\":200,\"x\":10,\"y\":20}",
        ],
        properties: &[
            Prop {
                name: "ancestor",
                description: Some(
                    "For an element with no name of its own: its nearest named ancestor, not counting the window.",
                ),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "dialog",
                description: Some(
                    "The title and text of the sheet, dialog or alert the element sits in, when the client can read one. Carried for a reader that fills it: the Windows and Linux readers leave it empty today.",
                ),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "enabled",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "h",
                description: None,
                schema: "{\"type\":\"integer\"}",
            },
            Prop {
                name: "help",
                description: Some(
                    "The element's help text, when the client has it apart from its name. Carried for a reader that fills it: the Windows reader folds help text into label and leaves this empty today.",
                ),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "label",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "n",
                description: None,
                schema: "{\"minimum\":1,\"type\":\"integer\"}",
            },
            Prop {
                name: "placeholder",
                description: None,
                schema: "{\"type\":\"string\"}",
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
                name: "value",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "w",
                description: None,
                schema: "{\"type\":\"integer\"}",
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
        ],
    },
    Def {
        name: "AXElements",
        description: Some(
            "The table that arrives with a frame. Sent only by a client bound to one app instance, because a table is only ever about one target.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["table", "frame_seq", "frame"],
        events: &["ax.elements"],
        direction: Some("client-to-brain"),
        swift: Some("AXElements"),
        examples: &[
            "{\"elements\":[{\"h\":28,\"n\":1,\"role\":\"button\",\"title\":\"Search\",\"w\":68,\"x\":700,\"y\":130}],\"frame\":[1280,800],\"frame_seq\":17,\"table\":\"t1\"}",
        ],
        properties: &[
            Prop {
                name: "elements",
                description: None,
                schema: "{\"items\":{\"$ref\":\"#/$defs/AXElement\"},\"maxItems\":150,\"type\":\"array\"}",
            },
            Prop {
                name: "frame",
                description: None,
                schema: "{\"$ref\":\"#/$defs/Size\"}",
            },
            Prop {
                name: "frame_seq",
                description: None,
                schema: "{\"maximum\":4294967295,\"minimum\":0,\"type\":\"integer\"}",
            },
            Prop {
                name: "table",
                description: None,
                schema: "{\"type\":\"string\"}",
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
        name: "AXQuery",
        description: Some(
            "Read the target's element table again. Sent only to a client that advertises ax.query; a client with no bound target has nothing to read and answers with an empty list.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["query_id"],
        events: &["ax.query"],
        direction: Some("brain-to-client"),
        swift: Some("AXQuery"),
        examples: &["{\"query_id\":\"ax_1\"}"],
        properties: &[
            Prop {
                name: "app",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "query_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
        ],
    },
    Def {
        name: "AXResult",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["query_id", "elements"],
        events: &["ax.result"],
        direction: Some("client-to-brain"),
        swift: Some("AXResult"),
        examples: &[
            "{\"app\":\"FixtureApp\",\"elements\":[{\"h\":28,\"role\":\"button\",\"title\":\"Search\",\"w\":68,\"x\":700,\"y\":130}],\"frame\":[1280,800],\"query_id\":\"ax_1\"}",
        ],
        properties: &[
            Prop {
                name: "app",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "elements",
                description: None,
                schema: "{\"items\":{\"$ref\":\"#/$defs/AXElement\"},\"type\":\"array\"}",
            },
            Prop {
                name: "frame",
                description: None,
                schema: "{\"$ref\":\"#/$defs/Size\"}",
            },
            Prop {
                name: "query_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "windows",
                description: None,
                schema: "{\"items\":{\"$ref\":\"#/$defs/Rect\"},\"type\":\"array\"}",
            },
        ],
    },
    Def {
        name: "AnswerInsert",
        description: Some(
            "Type the answer the brain composed into the focused field. The text is one line: whitespace is collapsed and control and format characters are removed. When the insertion does not run, the brain reports it as an error event with code insert.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["text"],
        events: &["answer.insert"],
        direction: Some("client-to-brain"),
        swift: None,
        examples: &["{\"text\":\"The meeting is at 3 pm.\"}"],
        properties: &[Prop {
            name: "text",
            description: None,
            schema: "{\"maxLength\":2000,\"minLength\":1,\"type\":\"string\"}",
        }],
    },
    Def {
        name: "BrainEnvelope",
        description: Some(
            "The envelope a brain frame must have: id, session and ts are always filled, unlike a client frame's.",
        ),
        body: "{}",
        required: &["type", "id", "session", "ts", "data"],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[],
    },
    Def {
        name: "ClientState",
        description: Some(
            "Sent when what the client holds changes. With a target app, frontmost_app is that app's name or null; another app's name is never sent.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["held", "pointer"],
        events: &["client.state"],
        direction: Some("client-to-brain"),
        swift: Some("ClientState"),
        examples: &["{\"frontmost_app\":null,\"held\":[],\"pointer\":{\"x\":600,\"y\":400}}"],
        properties: &[
            Prop {
                name: "ax_focus",
                description: Some(
                    "The focused element of the target app, or of the frontmost app in a session without a target: what Space or Return would press. title is its name - its title, description, placeholder or help, else its nearest named ancestor - and context is the title and text of the dialog around it. Never a value.",
                ),
                schema: "{\"additionalProperties\":false,\"properties\":{\"after_cmd\":{\"description\":\"cmd_id of the last command the client had run when it read this focus; the brain ignores a focus read that a later focus-moving command may have made stale.\",\"type\":\"string\"},\"context\":{\"type\":\"string\"},\"is_password\":{\"type\":\"boolean\"},\"native_focus\":{\"type\":\"boolean\"},\"native_focus_id\":{\"description\":\"Opaque identity of the client’s verified writable text field.\",\"type\":\"string\"},\"role\":{\"type\":\"string\"},\"title\":{\"type\":\"string\"}},\"required\":[\"role\",\"title\"],\"type\":\"object\"}",
            },
            Prop {
                name: "drive_consent",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "frontmost_app",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "held",
                description: None,
                schema: "{\"items\":{\"type\":\"string\"},\"type\":\"array\"}",
            },
            Prop {
                name: "pointer",
                description: None,
                schema: "{\"additionalProperties\":false,\"properties\":{\"x\":{\"type\":\"number\"},\"y\":{\"type\":\"number\"}},\"required\":[\"x\",\"y\"],\"type\":\"object\"}",
            },
        ],
    },
    Def {
        name: "ClockReport",
        description: Some(
            "One command's latency in milliseconds, one field per stage. A stage that was not measured is null.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["cmd_id"],
        events: &["clock.report"],
        direction: Some("brain-to-client"),
        swift: Some("ClockReport"),
        examples: &[
            "{\"app\":null,\"cmd_id\":\"0001\",\"disp\":3.0,\"fb\":null,\"inf\":300.0,\"line\":20.0,\"net\":1.0,\"obs\":12.5}",
        ],
        properties: &[
            Prop {
                name: "app",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "cmd_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "disp",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "fb",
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
                name: "net",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "obs",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
        ],
    },
    Def {
        name: "CommandResult",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["cmd_id", "ok", "at"],
        events: &[],
        direction: Some("client-to-brain"),
        swift: Some("CommandResult"),
        examples: &["{\"at\":2.5,\"cmd_id\":\"0002\",\"error\":\"stale_target\",\"ok\":false}"],
        properties: &[
            Prop {
                name: "at",
                description: Some(
                    "Client clock, on the same clock as the frame timestamps, when the OS event was posted.",
                ),
                schema: "{\"type\":\"number\"}",
            },
            Prop {
                name: "cmd_id",
                description: None,
                schema: "{\"type\":\"string\"}",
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
            Prop {
                name: "ok",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "started",
                description: Some(
                    "Client clock when the client began to carry the line out. The client sends it; the brain does not read it yet, so a spoken turn is still timed from the acknowledgement.",
                ),
                schema: "{\"type\":\"number\"}",
            },
        ],
    },
    Def {
        name: "CommandResults",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["results"],
        events: &["computer.command.results"],
        direction: Some("client-to-brain"),
        swift: Some("CommandResults"),
        examples: &[
            "{\"results\":[{\"at\":1.25,\"cmd_id\":\"0001\",\"observed\":{\"planned\":[\"mouse_move 640 360\"],\"via\":\"dry-run\"},\"ok\":true}]}",
        ],
        properties: &[Prop {
            name: "results",
            description: None,
            schema: "{\"items\":{\"$ref\":\"#/$defs/CommandResult\"},\"type\":\"array\"}",
        }],
    },
    Def {
        name: "Commands",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["cmds"],
        events: &["computer.commands"],
        direction: Some("brain-to-client"),
        swift: Some("CommandsEvent"),
        examples: &[
            "{\"cmds\":[{\"cmd_id\":\"0001\",\"frame_seq\":17,\"line\":\"click 640 360\",\"mode\":\"dry-run\",\"seq\":17,\"target\":{\"display\":1,\"x\":640,\"y\":360}}]}",
        ],
        properties: &[
            Prop {
                name: "cmds",
                description: None,
                schema: "{\"items\":{\"$ref\":\"#/$defs/WireCommand\"},\"type\":\"array\"}",
            },
            Prop {
                name: "frame_seq",
                description: None,
                schema: "{\"minimum\":0,\"type\":\"integer\"}",
            },
            Prop {
                name: "turn",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
        ],
    },
    Def {
        name: "ConfirmReply",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["confirm_id", "approved"],
        events: &["confirm.reply"],
        direction: Some("client-to-brain"),
        swift: Some("ConfirmReply"),
        examples: &["{\"approved\":false,\"confirm_id\":\"0004\"}"],
        properties: &[
            Prop {
                name: "approved",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "confirm_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "unavailable",
                description: Some(
                    "The client could not show a confirmation window, so the person was never asked. Unavailable is not a yes.",
                ),
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "ConfirmRequest",
        description: Some(
            "A line needs a yes before it runs. A client without a window answers from its own policy, and the default is to deny; a question that times out is a denial.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["confirm_id", "summary", "countdown_s"],
        events: &["confirm.request"],
        direction: Some("brain-to-client"),
        swift: Some("ConfirmRequest"),
        examples: &[
            "{\"cmd_id\":\"0004\",\"confirm_id\":\"0004\",\"countdown_s\":60,\"summary\":\"press return (send)\"}",
        ],
        properties: &[
            Prop {
                name: "binding",
                description: None,
                schema: "{\"additionalProperties\":false,\"properties\":{\"bounds\":{\"items\":{\"type\":\"integer\"},\"maxItems\":4,\"minItems\":4,\"type\":\"array\"},\"focus_id\":{\"items\":{\"type\":\"integer\"},\"minItems\":1,\"type\":\"array\"},\"name\":{\"type\":\"string\"},\"point\":{\"items\":{\"type\":\"integer\"},\"maxItems\":2,\"minItems\":2,\"type\":[\"array\",\"null\"]},\"role\":{\"type\":\"string\"},\"runtime_id\":{\"items\":{\"type\":\"integer\"},\"minItems\":1,\"type\":\"array\"},\"window\":{\"type\":\"string\"}},\"required\":[\"point\",\"window\",\"role\",\"name\",\"bounds\",\"runtime_id\",\"focus_id\"],\"type\":\"object\"}",
            },
            Prop {
                name: "cmd_id",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "confirm_id",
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
                description: Some(
                    "The exact command line, for a client that binds the question to the dispatch it will run.",
                ),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "summary",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
        ],
    },
    Def {
        name: "ConsentReply",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["consent_id", "approved"],
        events: &["consent.reply"],
        direction: Some("client-to-brain"),
        swift: Some("ConsentReply"),
        examples: &["{\"approved\":true,\"consent_id\":\"consent:6f2a1c9b0d4e8a31\"}"],
        properties: &[
            Prop {
                name: "approved",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "consent_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "unavailable",
                description: Some(
                    "The client could not show the disclosure lines, so the person was never asked. Unavailable is not a yes.",
                ),
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "ConsentRequest",
        description: Some(
            "May this session look at the screen. Asked once per set of recipients, before the first frame; a different set asks again. A question that is never answered is not a yes.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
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
                description: Some("The recipient set the question is about, as the brain names it."),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "lines",
                description: Some("The disclosure itself, line by line: what leaves this machine and where it goes."),
                schema: "{\"items\":{\"type\":\"string\"},\"type\":\"array\"}",
            },
        ],
    },
    Def {
        name: "Display",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["id", "width_pt", "height_pt", "scale", "origin"],
        events: &[],
        direction: Some("client-to-brain"),
        swift: Some("DisplayInfo"),
        examples: &["{\"height_pt\":1080,\"id\":1,\"origin\":[-1920,0],\"scale\":1.25,\"width_pt\":1920}"],
        properties: &[
            Prop {
                name: "height_pt",
                description: None,
                schema: "{\"minimum\":0,\"type\":\"number\"}",
            },
            Prop {
                name: "id",
                description: None,
                schema: "{\"$ref\":\"#/$defs/DisplayId\"}",
            },
            Prop {
                name: "origin",
                description: None,
                schema: "{\"items\":{\"type\":\"number\"},\"maxItems\":2,\"minItems\":2,\"type\":\"array\"}",
            },
            Prop {
                name: "scale",
                description: None,
                schema: "{\"exclusiveMinimum\":0,\"type\":\"number\"}",
            },
            Prop {
                name: "width_pt",
                description: None,
                schema: "{\"minimum\":0,\"type\":\"number\"}",
            },
        ],
    },
    Def {
        name: "DisplayId",
        description: None,
        body: "{\"maximum\":4294967295,\"minimum\":0,\"type\":\"integer\"}",
        required: &[],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[],
    },
    Def {
        name: "DrawEvent",
        description: Some(
            "Something happened to the drawings that the brain did not do: the user cleared or dismissed them, a drawing moved with its window or element, or the user paused or resumed drawing. ids are the drawings' @ids where they had one. Sent only by a client that advertises the draw capability, which the Windows and Linux clients do not.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["kind"],
        events: &["draw.event"],
        direction: Some("client-to-brain"),
        swift: Some("DrawEvent"),
        examples: &[
            "{\"by\":\"user\",\"kind\":\"cleared\"}",
            "{\"by\":\"client\",\"ids\":[\"save\"],\"kind\":\"moved\"}",
        ],
        properties: &[
            Prop {
                name: "by",
                description: None,
                schema: "{\"enum\":[\"user\",\"client\"]}",
            },
            Prop {
                name: "ids",
                description: None,
                schema: "{\"items\":{\"pattern\":\"^[A-Za-z0-9_-]{1,24}$\",\"type\":\"string\"},\"maxItems\":32,\"type\":\"array\"}",
            },
            Prop {
                name: "kind",
                description: None,
                schema: "{\"enum\":[\"cleared\",\"dismissed\",\"moved\",\"paused\",\"resumed\"]}",
            },
        ],
    },
    Def {
        name: "Empty",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &[],
        events: &["input.audio.end", "live.stop"],
        direction: Some("client-to-brain"),
        swift: None,
        examples: &["{}"],
        properties: &[],
    },
    Def {
        name: "Envelope",
        description: None,
        body: "{\"additionalProperties\":false,\"allOf\":[{\"if\":{\"properties\":{\"type\":{\"const\":\"session.create\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/SessionCreate\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"input.text.append\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/InputTextAppend\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"input.audio.end\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/Empty\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"computer.command.results\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/CommandResults\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"computer.input.nack\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/InputNack\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"task.activate\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/TaskAction\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"task.dismiss\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/TaskAction\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"task.finish\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/TaskAction\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"consent.reply\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/ConsentReply\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"confirm.reply\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/ConfirmReply\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"client.state\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/ClientState\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"media.frame.meta\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/FrameMeta\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"live.start\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/LiveStart\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"live.stop\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/Empty\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"ax.result\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/AXResult\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"ax.elements\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/AXElements\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"memory.set\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/MemorySet\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"routines.set\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/RoutinesSet\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"answer.insert\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/AnswerInsert\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"draw.event\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/DrawEvent\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"selection.result\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/SelectionResult\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"selection.replaced\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/SelectionReplaced\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"session.created\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/SessionCreated\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"computer.label.updated\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/LabelUpdated\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"computer.commands\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/Commands\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"computer.safety.started\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/SafetyEvent\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"computer.safety.finished\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/SafetyEvent\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"consent.request\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/ConsentRequest\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"confirm.request\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/ConfirmRequest\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"ink.draw\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/InkDraw\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"say\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/Say\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"task.updated\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/TaskUpdated\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"clock.report\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/ClockReport\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"error\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/Error\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"live.state\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/LiveState\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"live.transcript\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/LiveTranscript\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"live.activity\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/LiveActivity\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"ax.query\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/AXQuery\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"selection.read\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/SelectionRead\"}}}},{\"if\":{\"properties\":{\"type\":{\"const\":\"selection.replace\"}}},\"then\":{\"properties\":{\"data\":{\"$ref\":\"#/$defs/SelectionReplace\"}}}}],\"type\":\"object\"}",
        required: &["type", "data"],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[
            Prop {
                name: "data",
                description: None,
                schema: "{\"type\":\"object\"}",
            },
            Prop {
                name: "id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "session",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "ts",
                description: None,
                schema: "{\"minimum\":0,\"type\":\"number\"}",
            },
            Prop {
                name: "type",
                description: None,
                schema: "{\"enum\":[\"session.create\",\"input.text.append\",\"input.audio.end\",\"computer.command.results\",\"computer.input.nack\",\"task.activate\",\"task.dismiss\",\"task.finish\",\"consent.reply\",\"confirm.reply\",\"client.state\",\"media.frame.meta\",\"live.start\",\"live.stop\",\"ax.result\",\"ax.elements\",\"memory.set\",\"routines.set\",\"answer.insert\",\"draw.event\",\"selection.result\",\"selection.replaced\",\"session.created\",\"computer.label.updated\",\"computer.commands\",\"computer.safety.started\",\"computer.safety.finished\",\"consent.request\",\"confirm.request\",\"ink.draw\",\"say\",\"task.updated\",\"clock.report\",\"error\",\"live.state\",\"live.transcript\",\"live.activity\",\"ax.query\",\"selection.read\",\"selection.replace\"]}",
            },
        ],
    },
    Def {
        name: "Error",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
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
        name: "FrameMeta",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["seq"],
        events: &["media.frame.meta"],
        direction: Some("client-to-brain"),
        swift: Some("FrameMeta"),
        examples: &[
            "{\"changed_rect\":[],\"display\":1,\"height\":800,\"scale\":2,\"seq\":17,\"width\":1280}",
            "{\"captured\":12.483,\"changed_rect\":[],\"display\":1,\"height\":800,\"scale\":2,\"seq\":18,\"width\":1280}",
        ],
        properties: &[
            Prop {
                name: "captured",
                description: Some(
                    "When the frame's pixels were captured, on the same client clock as ts and a command result's at, and never later than ts. A frame captured after a line's at shows that line's effect even when it arrives before the acknowledgement; one captured before it does not. Without this field the brain can only go by arrival.",
                ),
                schema: "{\"type\":\"number\"}",
            },
            Prop {
                name: "changed_rect",
                description: None,
                schema: "{\"items\":{\"type\":\"integer\"},\"maxItems\":4,\"type\":\"array\"}",
            },
            Prop {
                name: "display",
                description: None,
                schema: "{\"$ref\":\"#/$defs/DisplayId\"}",
            },
            Prop {
                name: "height",
                description: None,
                schema: "{\"minimum\":0,\"type\":\"integer\"}",
            },
            Prop {
                name: "region",
                description: None,
                schema: "{\"items\":{\"type\":\"number\"},\"maxItems\":4,\"minItems\":4,\"type\":\"array\"}",
            },
            Prop {
                name: "scale",
                description: None,
                schema: "{\"type\":\"number\"}",
            },
            Prop {
                name: "seq",
                description: None,
                schema: "{\"maximum\":4294967295,\"minimum\":0,\"type\":\"integer\"}",
            },
            Prop {
                name: "width",
                description: None,
                schema: "{\"minimum\":0,\"type\":\"integer\"}",
            },
            Prop {
                name: "windows",
                description: None,
                schema: "{\"minimum\":0,\"type\":\"integer\"}",
            },
        ],
    },
    Def {
        name: "InkDraw",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["shape", "params"],
        events: &["ink.draw"],
        direction: Some("brain-to-client"),
        swift: Some("InkDraw"),
        examples: &[
            "{\"color\":\"#4285ff\",\"params\":{\"h\":20,\"w\":40,\"x\":10,\"y\":10},\"shape\":\"rect\",\"ttl_ms\":1200}",
        ],
        properties: &[
            Prop {
                name: "color",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "params",
                description: None,
                schema: "{\"type\":\"object\"}",
            },
            Prop {
                name: "shape",
                description: None,
                schema: "{\"enum\":[\"circle\",\"rect\",\"arrow\",\"line\",\"text\",\"clear\"]}",
            },
            Prop {
                name: "ttl_ms",
                description: None,
                schema: "{\"minimum\":0,\"type\":\"integer\"}",
            },
        ],
    },
    Def {
        name: "InputAudioEnd",
        description: Some(
            "The push-to-talk release. speech_end is when the person stopped talking, on the client's wall clock in seconds, so a spoken turn is timed from the end of the speech rather than from the brain receiving the last block. A client that leaves it out is timed from receipt.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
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
                description: Some("Client wall clock, in seconds, when the utterance ended."),
                schema: "{\"type\":\"number\"}",
            },
        ],
    },
    Def {
        name: "InputNack",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["scope", "cmd_ids", "released"],
        events: &["computer.input.nack"],
        direction: Some("client-to-brain"),
        swift: Some("InputNack"),
        examples: &["{\"cmd_ids\":[\"0003\"],\"released\":[],\"scope\":\"escape\"}"],
        properties: &[
            Prop {
                name: "cmd_ids",
                description: None,
                schema: "{\"items\":{\"type\":\"string\"},\"type\":\"array\"}",
            },
            Prop {
                name: "released",
                description: None,
                schema: "{\"items\":{\"type\":\"string\"},\"type\":\"array\"}",
            },
            Prop {
                name: "scope",
                description: None,
                schema: "{\"enum\":[\"user-input\",\"escape\",\"permission\"]}",
            },
        ],
    },
    Def {
        name: "InputTextAppend",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["text"],
        events: &["input.text.append"],
        direction: Some("client-to-brain"),
        swift: Some("InputTextAppend"),
        examples: &[
            "{\"text\":\"show me a dry run\"}",
            "{\"replay\":true,\"text\":\"show me a dry run\"}",
            "{\"routine_only\":true,\"text\":\"run weekly report\"}",
        ],
        properties: &[
            Prop {
                name: "replay",
                description: Some(
                    "true: a History replay. The title may be model text, so the task starts with origin model and is never remembered. Absent or false: the person typed it.",
                ),
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "routine_only",
                description: Some(
                    "The explicit Run button. The text names a routine: a client must reject a name it has no routine for, and the brain must never treat the name as a new prompt.",
                ),
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "text",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
        ],
    },
    Def {
        name: "LabelUpdated",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["label"],
        events: &["computer.label.updated"],
        direction: Some("brain-to-client"),
        swift: Some("LabelUpdated"),
        examples: &["{\"label\":\"Listening\"}"],
        properties: &[
            Prop {
                name: "detail",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "label",
                description: None,
                schema: "{\"examples\":[\"Listening\",\"Thinking\",\"Working\",\"Paused\",\"Waiting for you\",\"Idle\"],\"type\":\"string\"}",
            },
        ],
    },
    Def {
        name: "LiveActivity",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["who", "active"],
        events: &["live.activity"],
        direction: Some("brain-to-client"),
        swift: Some("LiveActivity"),
        examples: &["{\"active\":false,\"interrupted\":true,\"who\":\"agent\"}"],
        properties: &[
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
            Prop {
                name: "who",
                description: None,
                schema: "{\"enum\":[\"user\",\"agent\"]}",
            },
        ],
    },
    Def {
        name: "LiveStart",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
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
                    "Speak the live model's replies. Off unless it is true; transcripts arrive either way.",
                ),
                schema: "{\"type\":[\"boolean\",\"null\"]}",
            },
        ],
    },
    Def {
        name: "LiveState",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["on"],
        events: &["live.state"],
        direction: Some("brain-to-client"),
        swift: Some("LiveState"),
        examples: &["{\"audio_rate\":24000,\"fps\":1,\"on\":true,\"provider\":\"fake-live\"}"],
        properties: &[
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
            Prop {
                name: "fps",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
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
        ],
    },
    Def {
        name: "LiveTranscript",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["role", "text"],
        events: &["live.transcript"],
        direction: Some("brain-to-client"),
        swift: Some("LiveTranscript"),
        examples: &["{\"final\":false,\"role\":\"agent\",\"text\":\"Opening the search field\"}"],
        properties: &[
            Prop {
                name: "final",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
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
        ],
    },
    Def {
        name: "MemorySet",
        description: Some(
            "The user's memory as the client holds it: recent tasks and stated preferences, for the planner's context. The brain keeps it for the session, fences it as untrusted data in the prompt, and leaves it out of run logs. An empty text clears it.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["text"],
        events: &["memory.set"],
        direction: Some("client-to-brain"),
        swift: None,
        examples: &["{\"text\":\"Stated preferences: I use Arc\"}", "{\"text\":\"\"}"],
        properties: &[Prop {
            name: "text",
            description: None,
            schema: "{\"maxLength\":2000,\"type\":\"string\"}",
        }],
    },
    Def {
        name: "Rect",
        description: None,
        body: "{\"items\":{\"type\":\"integer\"},\"maxItems\":4,\"minItems\":4,\"type\":\"array\"}",
        required: &[],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[],
    },
    Def {
        name: "RoutinePlan",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["request", "target", "steps"],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[
            Prop {
                name: "request",
                description: None,
                schema: "{\"maxLength\":512,\"minLength\":1,\"type\":\"string\"}",
            },
            Prop {
                name: "steps",
                description: None,
                schema: "{\"items\":{\"$ref\":\"#/$defs/RoutineStep\"},\"maxItems\":40,\"minItems\":1,\"type\":\"array\"}",
            },
            Prop {
                name: "target",
                description: None,
                schema: "{\"maxLength\":256,\"minLength\":1,\"type\":\"string\"}",
            },
        ],
    },
    Def {
        name: "RoutineStep",
        description: Some(
            "One step of a saved routine. press, focus and type resolve a role and a label in the live table; a type step names a one-based word in the original request, never a command or a field value; plan hands the request back to the planner.",
        ),
        body: "{\"additionalProperties\":false,\"oneOf\":[{\"maxProperties\":1,\"properties\":{\"action\":{\"const\":\"plan\"}}},{\"maxProperties\":3,\"properties\":{\"action\":{\"enum\":[\"press\",\"focus\",\"plan\"]}},\"required\":[\"role\",\"label\"]},{\"properties\":{\"action\":{\"const\":\"type\"}},\"required\":[\"role\",\"label\",\"word\"]}],\"type\":\"object\"}",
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
                name: "label",
                description: None,
                schema: "{\"maxLength\":200,\"minLength\":1,\"type\":\"string\"}",
            },
            Prop {
                name: "role",
                description: None,
                schema: "{\"maxLength\":64,\"minLength\":1,\"type\":\"string\"}",
            },
            Prop {
                name: "word",
                description: None,
                schema: "{\"maximum\":512,\"minimum\":1,\"type\":\"integer\"}",
            },
        ],
    },
    Def {
        name: "RoutinesSet",
        description: Some(
            "Replace this session's routines. Only after session.created says routines are accepted, and it never starts a task. An empty list clears them.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["routines"],
        events: &["routines.set"],
        direction: Some("client-to-brain"),
        swift: None,
        examples: &[
            "{\"routines\":[]}",
            "{\"routines\":[{\"name\":\"weekly report\",\"plan\":{\"request\":\"Export this week\",\"steps\":[{\"action\":\"press\",\"label\":\"Export\",\"role\":\"AXButton\"}],\"target\":\"FixtureApp\"}}]}",
        ],
        properties: &[Prop {
            name: "routines",
            description: None,
            schema: "{\"items\":{\"additionalProperties\":false,\"properties\":{\"name\":{\"maxLength\":80,\"minLength\":1,\"type\":\"string\"},\"plan\":{\"$ref\":\"#/$defs/RoutinePlan\"}},\"required\":[\"name\",\"plan\"],\"type\":\"object\"},\"maxItems\":32,\"type\":\"array\"}",
        }],
    },
    Def {
        name: "SafetyEvent",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["cmd_id"],
        events: &["computer.safety.started", "computer.safety.finished"],
        direction: Some("brain-to-client"),
        swift: Some("SafetyEvent"),
        examples: &[
            "{\"cmd_id\":\"0001\",\"outcome\":\"allow\",\"reason\":\"low risk\",\"risk\":0.1}",
            "{\"cmd_id\":\"0002\",\"frame_seq\":18,\"target\":{\"display\":1,\"x\":734,\"y\":144}}",
            "{\"cmd_id\":\"0002\",\"withdrawn\":true}",
        ],
        properties: &[
            Prop {
                name: "cmd_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "frame_seq",
                description: None,
                schema: "{\"minimum\":0,\"type\":\"integer\"}",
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
                name: "risk",
                description: None,
                schema: "{\"type\":[\"number\",\"null\"]}",
            },
            Prop {
                name: "target",
                description: Some(
                    "Only on computer.safety.started, for a line that acts at a point: where it will act, in pixels of frame frame_seq, so an overlay can show it while the gate decides. Feedback only: nothing is posted until computer.commands carries the line.",
                ),
                schema: "{\"additionalProperties\":false,\"properties\":{\"display\":{\"$ref\":\"#/$defs/DisplayId\"},\"x\":{\"type\":\"number\"},\"y\":{\"type\":\"number\"}},\"required\":[\"x\",\"y\"],\"type\":\"object\"}",
            },
            Prop {
                name: "withdrawn",
                description: Some(
                    "Only on a second computer.safety.finished for a line that sent a target and then was not sent after all - blocked, declined, stale, repeated or stopped - so the overlay goes back.",
                ),
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "Say",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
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
        name: "SelectionRead",
        description: Some(
            "Ask for the text selected right now in the app input goes to. Sent only to a client that advertises selection.read. A client with nothing selected answers with a null text, which is not an error.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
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
        name: "SelectionReplace",
        description: Some(
            "Replace the selection with text, but only while the selection is still expect. A client that finds anything else selected answers ok=false and changes nothing.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["query_id", "text", "expect"],
        events: &["selection.replace"],
        direction: Some("brain-to-client"),
        swift: Some("SelectionReplace"),
        examples: &[
            "{\"expect\":\"hey can u send it asap\",\"query_id\":\"sel_2\",\"text\":\"Could you please send it as soon as possible?\"}",
        ],
        properties: &[
            Prop {
                name: "expect",
                description: None,
                schema: "{\"maxLength\":20000,\"type\":\"string\"}",
            },
            Prop {
                name: "query_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "text",
                description: None,
                schema: "{\"maxLength\":20000,\"type\":\"string\"}",
            },
        ],
    },
    Def {
        name: "SelectionReplaced",
        description: Some(
            "Whether the replacement was made. False, with a reason, when the selection was no longer the expected text, when the app refused the edit, or when the client cannot write into a selection.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["query_id", "ok"],
        events: &["selection.replaced"],
        direction: Some("client-to-brain"),
        swift: Some("SelectionReplaced"),
        examples: &["{\"ok\":false,\"query_id\":\"sel_2\",\"reason\":\"selection_changed\"}"],
        properties: &[
            Prop {
                name: "ok",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "query_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "reason",
                description: None,
                schema: "{\"maxLength\":200,\"type\":[\"string\",\"null\"]}",
            },
        ],
    },
    Def {
        name: "SelectionResult",
        description: Some(
            "The selected text, or null when nothing is selected. app and window say where it came from, so a replacement can be refused when the selection has moved since it was read.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["query_id", "text"],
        events: &["selection.result"],
        direction: Some("client-to-brain"),
        swift: Some("SelectionResult"),
        examples: &[
            "{\"app\":\"Notepad\",\"query_id\":\"sel_1\",\"text\":\"hey can u send it asap\",\"window\":\"Untitled - Notepad\"}",
        ],
        properties: &[
            Prop {
                name: "app",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "query_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "reason",
                description: None,
                schema: "{\"maxLength\":200,\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "text",
                description: None,
                schema: "{\"maxLength\":20000,\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "window",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
        ],
    },
    Def {
        name: "SessionCreate",
        description: Some(
            "The first event of a session. capture is screen (the whole display) or app (Private mode: only target_app's windows). confirmations false means the brain never asks for a confirmation, though deny rules still apply. app_notes false keeps the user's per-app notes out of the model's context for this session. guide explains and points and never acts.",
        ),
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["mode", "modes"],
        events: &["session.create"],
        direction: Some("client-to-brain"),
        swift: Some("SessionCreate"),
        examples: &[
            "{\"capabilities\":[\"ax.query\",\"ax.elements\",\"live\",\"voice.out\"],\"client\":\"Drishti.app/0.2\",\"displays\":[{\"height_pt\":982,\"id\":1,\"origin\":[0,0],\"scale\":2,\"width_pt\":1512}],\"input_backend\":\"dry-run\",\"mode\":\"dry-run\",\"modes\":[\"dry-run\"]}",
        ],
        properties: &[
            Prop {
                name: "app_notes",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "capabilities",
                description: None,
                schema: "{\"items\":{\"type\":\"string\"},\"type\":\"array\"}",
            },
            Prop {
                name: "capture",
                description: None,
                schema: "{\"enum\":[\"screen\",\"app\"]}",
            },
            Prop {
                name: "client",
                description: None,
                schema: "{\"maxLength\":128,\"type\":\"string\"}",
            },
            Prop {
                name: "confirmations",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "displays",
                description: None,
                schema: "{\"items\":{\"$ref\":\"#/$defs/Display\"},\"type\":\"array\"}",
            },
            Prop {
                name: "drive_consent",
                description: None,
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "input_backend",
                description: None,
                schema: "{\"maxLength\":64,\"type\":\"string\"}",
            },
            Prop {
                name: "mode",
                description: None,
                schema: "{\"enum\":[\"dry-run\",\"background\",\"drive\",\"guide\"]}",
            },
            Prop {
                name: "modes",
                description: None,
                schema: "{\"items\":{\"enum\":[\"dry-run\",\"background\",\"drive\",\"guide\"]},\"type\":\"array\"}",
            },
            Prop {
                name: "platform",
                description: Some(
                    "The keyboard the planner writes for: ctrl shortcuts on windows and linux, cmd on macos. Absent, the brain assumes its own OS.",
                ),
                schema: "{\"enum\":[\"macos\",\"windows\",\"linux\"]}",
            },
            Prop {
                name: "target_app",
                description: None,
                schema: "{\"maxLength\":256,\"type\":[\"string\",\"null\"]}",
            },
        ],
    },
    Def {
        name: "SessionCreated",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["session", "brain"],
        events: &["session.created"],
        direction: Some("brain-to-client"),
        swift: Some("SessionCreated"),
        examples: &[
            "{\"brain\":\"drishti/0.2\",\"decider\":\"local\",\"provider\":\"fake:demo\",\"session\":\"s_1\",\"voice_local\":false}",
        ],
        properties: &[
            Prop {
                name: "brain",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "decider",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "provider",
                description: None,
                schema: "{\"type\":[\"string\",\"null\"]}",
            },
            Prop {
                name: "routines",
                description: Some("The brain accepts routines.set from this client."),
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "session",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "vault_apps",
                description: Some(
                    "Executables the brain keeps off every frame: a top-level window of one of these is blacked out by the client before the frame is encoded, in both capture scopes. Sent only to a client whose session.create capabilities include vault.redact, so a client that does not understand the field never receives it.",
                ),
                schema: "{\"items\":{\"type\":\"string\"},\"type\":[\"array\",\"null\"]}",
            },
            Prop {
                name: "voice_local",
                description: Some("Speech-to-text runs on this machine, so Live is refused."),
                schema: "{\"type\":\"boolean\"}",
            },
        ],
    },
    Def {
        name: "Size",
        description: None,
        body: "{\"items\":{\"minimum\":0,\"type\":\"integer\"},\"maxItems\":2,\"minItems\":2,\"type\":\"array\"}",
        required: &[],
        events: &[],
        direction: None,
        swift: None,
        examples: &[],
        properties: &[],
    },
    Def {
        name: "TaskAction",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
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
        name: "TaskUpdated",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["task_id", "state", "title"],
        events: &["task.updated"],
        direction: Some("brain-to-client"),
        swift: Some("TaskUpdated"),
        examples: &[
            "{\"notes\":[],\"origin\":\"user\",\"state\":\"active\",\"task_id\":1,\"title\":\"show me a dry run\"}",
        ],
        properties: &[
            Prop {
                name: "notes",
                description: None,
                schema: "{\"oneOf\":[{\"items\":{\"type\":\"string\"},\"type\":\"array\"},{\"type\":\"string\"}]}",
            },
            Prop {
                name: "origin",
                description: Some(
                    "user: typed, spoken or re-activated in the app; model: added by the model, delegated by a Live turn, or started by an MCP client. Re-activation keeps the origin. Only user tasks are remembered.",
                ),
                schema: "{\"enum\":[\"user\",\"model\"]}",
            },
            Prop {
                name: "routine",
                description: Some(
                    "A candidate for the person to review and explicitly save. Only on a user task that succeeded.",
                ),
                schema: "{\"$ref\":\"#/$defs/RoutinePlan\"}",
            },
            Prop {
                name: "state",
                description: None,
                schema: "{\"enum\":[\"active\",\"queued\",\"done\",\"stopped\"]}",
            },
            Prop {
                name: "task_id",
                description: None,
                schema: "{\"type\":[\"integer\",\"string\"]}",
            },
            Prop {
                name: "title",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
        ],
    },
    Def {
        name: "WireCommand",
        description: None,
        body: "{\"additionalProperties\":false,\"type\":\"object\"}",
        required: &["cmd_id", "line"],
        events: &[],
        direction: Some("brain-to-client"),
        swift: Some("WireCommand"),
        examples: &[
            "{\"cmd_id\":\"0003\",\"element\":{\"n\":2,\"table\":\"t1\"},\"frame_seq\":18,\"line\":\"press #2\",\"mode\":\"background\",\"seq\":18}",
        ],
        properties: &[
            Prop {
                name: "ax_only",
                description: Some(
                    "Only with an element line that took the safety gate's fast path: act through the accessibility API only. If the element refuses accessibility focus, refuse the line with ax_focus_failed instead of clicking or typing at its centre; the brain checks it again and sends it without this flag.",
                ),
                schema: "{\"type\":\"boolean\"}",
            },
            Prop {
                name: "cmd_id",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "element",
                description: None,
                schema: "{\"additionalProperties\":false,\"properties\":{\"n\":{\"minimum\":1,\"type\":\"integer\"},\"table\":{\"type\":\"string\"}},\"required\":[\"table\",\"n\"],\"type\":\"object\"}",
            },
            Prop {
                name: "frame_seq",
                description: None,
                schema: "{\"minimum\":0,\"type\":\"integer\"}",
            },
            Prop {
                name: "image",
                description: Some(
                    "Only with a copy X Y W H line: that region of frame frame_seq, cut by the brain, for the client to put on the clipboard.",
                ),
                schema: "{\"additionalProperties\":false,\"properties\":{\"height\":{\"minimum\":1,\"type\":\"integer\"},\"png\":{\"description\":\"base64 PNG\",\"type\":\"string\"},\"width\":{\"minimum\":1,\"type\":\"integer\"}},\"required\":[\"png\"],\"type\":\"object\"}",
            },
            Prop {
                name: "line",
                description: None,
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "mode",
                description: None,
                schema: "{\"enum\":[\"dry-run\",\"background\",\"drive\",\"guide\"]}",
            },
            Prop {
                name: "native_focus_id",
                description: Some(
                    "For a type line, the exact focused-field report the brain planned against. The client refuses the line if focus no longer matches.",
                ),
                schema: "{\"type\":\"string\"}",
            },
            Prop {
                name: "seq",
                description: None,
                schema: "{\"minimum\":0,\"type\":\"integer\"}",
            },
            Prop {
                name: "target",
                description: None,
                schema: "{\"additionalProperties\":false,\"properties\":{\"display\":{\"$ref\":\"#/$defs/DisplayId\"},\"x\":{\"type\":\"number\"},\"y\":{\"type\":\"number\"}},\"required\":[\"x\",\"y\"],\"type\":\"object\"}",
            },
        ],
    },
];
