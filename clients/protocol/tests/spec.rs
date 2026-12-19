//! The document and this crate, held together.
//!
//! `protocol/drishti-protocol.v1.json` is the contract. This crate is the Rust
//! implementation of it. Nothing else keeps the two in step: the Python brain,
//! the Swift app and these Rust clients all read the same document, and a field
//! the document defines but a type does not carry is a field that disappears
//! between two ends that both believe they agreed.
//!
//! Three claims, each a test:
//!
//! * every payload the document defines has a type here, and every type here is
//!   a payload the document defines ([`every_payload_in_the_document_has_a_type`]);
//! * every property of every payload survives a decode and an encode, whether it
//!   comes from the document's own example or from an object with every property
//!   set at once ([`every_property_survives_a_round_trip`]);
//! * a property the document does not define is refused, on every payload
//!   ([`an_unknown_field_is_refused_on_every_payload`]).
//!
//! Together they mean a field cannot be added to the contract, dropped from a
//! type, or invented by a type, without a test going red.

use std::path::PathBuf;

use drishti_protocol::*;
use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::{Map, Value, json};

fn spec_path() -> PathBuf {
    let mut dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    loop {
        let path = dir.join("protocol/drishti-protocol.v1.json");
        if path.is_file() {
            return path;
        }
        assert!(dir.pop(), "protocol/drishti-protocol.v1.json not found");
    }
}

fn spec() -> Value {
    serde_json::from_str(&std::fs::read_to_string(spec_path()).unwrap()).unwrap()
}

fn strip_nulls(v: &Value) -> Value {
    match v {
        Value::Object(m) => Value::Object(
            m.iter()
                .filter(|(_, v)| !v.is_null())
                .map(|(k, v)| (k.clone(), strip_nulls(v)))
                .collect(),
        ),
        Value::Array(a) => Value::Array(a.iter().map(strip_nulls).collect()),
        other => other.clone(),
    }
}

/// Numbers compare by value: 1 and 1.0 are the same field value.
fn same(a: &Value, b: &Value) -> bool {
    match (a, b) {
        (Value::Number(x), Value::Number(y)) => x.as_f64() == y.as_f64(),
        (Value::Object(x), Value::Object(y)) => {
            x.len() == y.len() && x.iter().all(|(k, v)| y.get(k).is_some_and(|w| same(v, w)))
        }
        (Value::Array(x), Value::Array(y)) => x.len() == y.len() && x.iter().zip(y).all(|(v, w)| same(v, w)),
        _ => a == b,
    }
}

fn resolve<'a>(spec: &'a Value, schema: &'a Value) -> &'a Value {
    match schema.get("$ref").and_then(Value::as_str) {
        Some(r) => &spec["$defs"][r.trim_start_matches("#/$defs/")],
        None => schema,
    }
}

/// A value with every property of `schema` set: the first enum value, the first
/// non-null type, arrays at their minimum length (at least one item), and the
/// first branch of a `oneOf`.
fn full(spec: &Value, schema: &Value) -> Value {
    let s = resolve(spec, schema);
    if let Some(branch) = s.get("oneOf").and_then(Value::as_array) {
        return full(spec, &branch[0]);
    }
    if let Some(e) = s.get("enum").and_then(Value::as_array) {
        return e[0].clone();
    }
    if let Some(c) = s.get("const") {
        return c.clone();
    }
    let ty = match &s["type"] {
        Value::String(t) => t.clone(),
        Value::Array(ts) => ts
            .iter()
            .filter_map(Value::as_str)
            .find(|t| *t != "null")
            .unwrap()
            .to_string(),
        _ if s.get("properties").is_some() => "object".into(),
        other => panic!("no type in {s} ({other})"),
    };
    match ty.as_str() {
        "string" => json!("x"),
        "integer" => json!(s.get("minimum").and_then(Value::as_i64).unwrap_or(0).max(1)),
        "number" => json!(1.0),
        "boolean" => json!(true),
        "array" => {
            let n = s.get("minItems").and_then(Value::as_u64).unwrap_or(1).max(1);
            Value::Array((0..n).map(|_| full(spec, &s["items"])).collect())
        }
        "object" => Value::Object(
            s.get("properties")
                .and_then(Value::as_object)
                .map(|p| p.iter().map(|(k, v)| (k.clone(), full(spec, v))).collect())
                .unwrap_or_default(),
        ),
        other => panic!("type {other}"),
    }
}

fn round_trip<T: DeserializeOwned + Serialize>(value: &Value) -> Result<Value, String> {
    let typed: T = serde_json::from_value(value.clone()).map_err(|e| e.to_string())?;
    serde_json::to_value(&typed).map_err(|e| e.to_string())
}

fn rt<T: DeserializeOwned + Serialize>(value: &Value) -> Result<Value, String> {
    round_trip::<T>(value)
}

type RoundTrip = fn(&Value) -> Result<Value, String>;

/// Every payload of the document, and the type that carries it.
///
/// The names are the document's `$defs` names. `Error` is `ErrorEvent` and
/// `AXElement`/`AXResult`/`AXElements`/`AXQuery` are `AxElement`/`AxResult`/
/// `AxElements`/`AxQuery` here, because Rust spells those names that way; the
/// test below is what keeps the table honest in both directions.
const TYPES: &[(&str, RoundTrip)] = &[
    ("Envelope", rt::<Envelope>),
    ("Rect", rt::<Rect>),
    ("Size", rt::<Size>),
    ("DisplayId", rt::<DisplayId>),
    ("SessionCreate", rt::<SessionCreate>),
    ("Display", rt::<Display>),
    ("InputTextAppend", rt::<InputTextAppend>),
    ("InputAudioEnd", rt::<InputAudioEnd>),
    ("Empty", rt::<Empty>),
    ("RoutineStep", rt::<RoutineStep>),
    ("RoutinePlan", rt::<RoutinePlan>),
    ("RoutinesSet", rt::<RoutinesSet>),
    ("MemorySet", rt::<MemorySet>),
    ("AnswerInsert", rt::<AnswerInsert>),
    ("DrawEvent", rt::<DrawEvent>),
    ("CommandResults", rt::<CommandResults>),
    ("CommandResult", rt::<CommandResult>),
    ("InputNack", rt::<InputNack>),
    ("TaskAction", rt::<TaskAction>),
    ("ConsentReply", rt::<ConsentReply>),
    ("ConfirmReply", rt::<ConfirmReply>),
    ("ClientState", rt::<ClientState>),
    ("FrameMeta", rt::<FrameMeta>),
    ("LiveStart", rt::<LiveStart>),
    ("AXElement", rt::<AxElement>),
    ("AXResult", rt::<AxResult>),
    ("AXElements", rt::<AxElements>),
    ("SelectionResult", rt::<SelectionResult>),
    ("SelectionReplaced", rt::<SelectionReplaced>),
    ("SessionCreated", rt::<SessionCreated>),
    ("LabelUpdated", rt::<LabelUpdated>),
    ("Commands", rt::<Commands>),
    ("WireCommand", rt::<WireCommand>),
    ("SafetyEvent", rt::<SafetyEvent>),
    ("ConsentRequest", rt::<ConsentRequest>),
    ("ConfirmRequest", rt::<ConfirmRequest>),
    ("InkDraw", rt::<InkDraw>),
    ("Say", rt::<Say>),
    ("TaskUpdated", rt::<TaskUpdated>),
    ("ClockReport", rt::<ClockReport>),
    ("Error", rt::<ErrorEvent>),
    ("LiveState", rt::<LiveState>),
    ("LiveTranscript", rt::<LiveTranscript>),
    ("LiveActivity", rt::<LiveActivity>),
    ("AXQuery", rt::<AxQuery>),
    ("SelectionRead", rt::<SelectionRead>),
    ("SelectionReplace", rt::<SelectionReplace>),
];

fn payload_defs(s: &Value) -> Vec<String> {
    let mut out: Vec<String> = s["$defs"]
        .as_object()
        .unwrap()
        .iter()
        .filter(|(_, d)| d.get("properties").is_some())
        .map(|(name, _)| name.clone())
        .collect();
    out.sort();
    out
}

fn props(s: &Value, def: &str) -> Vec<String> {
    let mut out: Vec<String> = s["$defs"][def]["properties"]
        .as_object()
        .unwrap()
        .keys()
        .cloned()
        .collect();
    out.sort();
    out
}

fn lookup(def: &str) -> RoundTrip {
    TYPES
        .iter()
        .find(|(name, _)| *name == def)
        .unwrap_or_else(|| panic!("{def} is in the document and has no type here"))
        .1
}

#[test]
fn every_payload_in_the_document_has_a_type() {
    let s = spec();
    let documented = payload_defs(&s);
    let typed: Vec<String> = TYPES.iter().map(|(n, _)| n.to_string()).collect();
    let missing: Vec<&String> = documented.iter().filter(|d| !typed.contains(d)).collect();
    assert!(missing.is_empty(), "in the document, no type here: {missing:?}");
    let invented: Vec<&&str> = TYPES
        .iter()
        .map(|(n, _)| n)
        .filter(|n| s["$defs"].get(**n).is_none())
        .collect();
    assert!(invented.is_empty(), "a type here, not in the document: {invented:?}");
    let properties: usize = documented.iter().map(|d| props(&s, d).len()).sum();
    println!(
        "{} payload definitions, {} properties, {} events",
        documented.len(),
        properties,
        ALL.len()
    );
}

#[test]
fn every_property_survives_a_round_trip() {
    let s = spec();
    let mut examples = 0;
    for def in payload_defs(&s) {
        let rt = lookup(&def);
        for example in s["$defs"][&def]["examples"].as_array().into_iter().flatten() {
            let back = rt(example).unwrap_or_else(|e| panic!("{def} {example}: {e}"));
            assert!(
                same(&strip_nulls(&back), &strip_nulls(example)),
                "{def}: {example} came back as {back}"
            );
            examples += 1;
        }
        // Every property at once: a type that carries all of them decodes and
        // writes back the same object, and one that dropped a field cannot.
        let all = full(&s, &s["$defs"][&def]);
        let back = rt(&all).unwrap_or_else(|e| panic!("{def} with every field {all}: {e}"));
        assert!(
            same(&strip_nulls(&back), &strip_nulls(&all)),
            "{def}: {all} came back as {back}"
        );
        let written: Vec<String> = back
            .as_object()
            .map(|m| m.keys().cloned().collect())
            .unwrap_or_default();
        let defined = props(&s, &def);
        for key in &written {
            assert!(
                defined.contains(key),
                "{def}: writes {key}, which the document does not define"
            );
        }
    }
    println!("{examples} document examples round-tripped");
}

#[test]
fn an_unknown_field_is_refused_on_every_payload() {
    let s = spec();
    for def in payload_defs(&s) {
        let rt = lookup(&def);
        let mut obj: Map<String, Value> = full(&s, &s["$defs"][&def]).as_object().unwrap().clone();
        obj.insert("not_a_field".into(), json!(1));
        let value = Value::Object(obj);
        assert!(
            rt(&value).is_err(),
            "{def} accepted a field the document does not define: {value}"
        );
    }
}

#[test]
fn every_document_example_decodes_as_each_of_its_events() {
    let s = spec();
    let mut seen: Vec<String> = Vec::new();
    for (def, d) in s["$defs"].as_object().unwrap() {
        let direction = d["x-direction"].as_str();
        if direction.is_none() {
            continue;
        }
        // A nested payload (Display, CommandResult, AXElement, WireCommand)
        // travels inside another event and names none of its own.
        let Some(events) = d["x-events"].as_array().filter(|e| !e.is_empty()) else {
            continue;
        };
        let examples = d["examples"].as_array().unwrap();
        assert!(!examples.is_empty(), "{def} has no example");
        for event in events {
            let name = event.as_str().unwrap();
            seen.push(name.to_string());
            for example in examples {
                match direction {
                    Some("client-to-brain") => {
                        let decoded = ClientEvent::decode(name, example.clone())
                            .unwrap_or_else(|e| panic!("{def} as {name}: {e}"));
                        assert_eq!(decoded.kind(), name);
                    }
                    _ => {
                        let decoded = BrainEvent::decode(name, example.clone())
                            .unwrap_or_else(|e| panic!("{def} as {name}: {e}"));
                        assert_eq!(decoded.kind(), name);
                    }
                }
            }
            // The event's own payload type, with every field set.
            if let Some(rt) = TYPES.iter().find(|(n, _)| *n == *def) {
                let all = full(&s, d);
                rt.1(&all).unwrap_or_else(|e| panic!("{def} as {name} with {all}: {e}"));
            }
        }
    }
    seen.sort();
    seen.dedup();
    let mut registry: Vec<String> = ALL.iter().map(|e| e.name().to_string()).collect();
    registry.sort();
    assert_eq!(seen, registry, "the document's events and the registry disagree");
}

#[test]
fn the_registry_and_the_document_agree_on_each_direction() {
    let s = spec();
    for (direction, want) in [
        ("client-to-brain", CLIENT_TO_BRAIN.to_vec()),
        ("brain-to-client", BRAIN_TO_CLIENT.to_vec()),
    ] {
        let mut documented: Vec<String> = s["$defs"]
            .as_object()
            .unwrap()
            .values()
            .filter(|d| d["x-direction"] == direction)
            .flat_map(|d| d["x-events"].as_array().cloned().unwrap_or_default())
            .map(|e| e.as_str().unwrap().to_string())
            .collect();
        documented.sort();
        documented.dedup();
        let mut mine = want.clone();
        mine.sort();
        assert_eq!(documented, mine, "{direction}");
    }
}

#[test]
fn the_document_s_shared_enumerations_are_this_crate_s() {
    let s = spec();
    let modes: Vec<&str> = [Mode::DryRun, Mode::Background, Mode::Drive, Mode::Guide]
        .iter()
        .map(|m| m.as_str())
        .collect();
    assert_eq!(s["x-modes"], json!(modes));
    assert_eq!(s["x-default-mode"], json!(Mode::default().as_str()));
    assert_eq!(s["x-media"]["header_bytes"], json!(frame::HEADER_BYTES));
    assert_eq!(s["x-endpoint"]["path"], json!(SESSION_PATH));
    assert_eq!(s["x-endpoint"]["default_url"], json!(DEFAULT_BRAIN_URL));
    assert_eq!(s["x-version"], json!(CURRENT.major));
    for platform in PLATFORMS {
        assert!(
            s["$defs"]["SessionCreate"]["properties"]["platform"]["enum"]
                .as_array()
                .unwrap()
                .contains(&json!(platform))
        );
    }
    for capability in CAPABILITIES {
        assert!(s["x-capabilities"].as_array().unwrap().contains(&json!(capability)));
    }
    let documented: Vec<String> = s["x-client-errors"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v.as_str().unwrap().to_string())
        .collect();
    let typed: Vec<&str> = CLIENT_ERRORS.iter().map(|c| c.as_str()).collect();
    assert_eq!(documented, typed, "x-client-errors");
}

#[test]
fn a_handshake_opens_only_with_the_session_created_names() {
    let s = spec();
    // The document requires id, session and ts on every brain frame; this is the
    // reason `encode_brain` fills all three.
    let required: Vec<&str> = s["$defs"]["BrainEnvelope"]["required"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v.as_str().unwrap())
        .collect();
    assert_eq!(required, ["type", "id", "session", "ts", "data"]);
    let out = encode_brain(
        ev::SESSION_CREATED,
        "evt_1",
        "s_1",
        1.0,
        &json!({"session": "s_1", "brain": "b"}),
    )
    .unwrap();
    let event = BrainEvent::parse(&out).unwrap();
    let mut handshake = handshake::Handshake::client(CURRENT);
    let envelope = Envelope::decode(&out).unwrap();
    assert!(handshake.accept_brain(&envelope, &event).is_ok());
    assert!(handshake.is_open());
}

/// The top-level keys one document has that the other does not.
///
/// Enough to say which side moved, and cheap: the point is the direction of the
/// drift, not a full diff a person has to read to find out.
fn keys_only_in(a: &serde_json::Value, b: &serde_json::Value) -> Vec<String> {
    let (Some(a), Some(b)) = (a.as_object(), b.as_object()) else {
        return Vec::new();
    };
    let mut out: Vec<String> = a
        .keys()
        .filter(|k| !b.contains_key(*k))
        .cloned()
        .collect();
    out.sort();
    out
}

/// The file on disk is the one the crate builds, character for character.
///
/// The document is generated from `src/spec.rs` by `schema::document()`, and the
/// failure below says which side is stale, because the two call for opposite
/// fixes. Regenerating is right when the crate moved and the file did not; it is
/// destructive when someone edited the file on purpose and the crate was never
/// told - which is how `voice_stop` and `voice_start` were deleted from the wire
/// once, by a run of the generator that was told to "fix" a document that was
/// ahead of the code.
#[test]
fn the_document_on_disk_is_the_one_the_crate_builds() {
    let on_disk = std::fs::read_to_string(spec_path()).unwrap();
    if !same(&schema::document(), &spec()) {
        // Which side is stale? A key the file has and the crate does not is a
        // document written ahead of the code: regenerating would delete it, and
        // the crate is what is missing. A key the crate has and the file does not
        // is the ordinary case: the code moved and the document needs regenerating.
        let ahead = keys_only_in(&spec(), &schema::document());
        let behind = keys_only_in(&schema::document(), &spec());
        panic!(
            "the document and the crate disagree.\n\
             only in the file (the document is ahead of the crate - add these to src/spec.rs, \
             do NOT regenerate): {ahead:?}\n\
             only in the crate (the crate is ahead - run `cargo run -p drishti-protocol --bin schema`): {behind:?}"
        );
    }
    assert_eq!(
        schema::text(),
        on_disk,
        "the file is not what the generator writes, byte for byte; regenerate it"
    );
}

/// The envelope's names and its branches are the registry's, both of them.
///
/// The document listed 38 event names while defining 40 payloads' worth of
/// events: `consent.reply` and `consent.request` were in `$defs` and missing
/// from the envelope's enumeration, so a validator would have refused the two
/// events the brain and the client were already sending.
#[test]
fn the_envelope_carries_every_event_the_registry_knows() {
    let s = spec();
    let listed: Vec<String> = s["$defs"]["Envelope"]["properties"]["type"]["enum"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v.as_str().unwrap().to_string())
        .collect();
    let registry: Vec<String> = ALL.iter().map(|e| e.name().to_string()).collect();
    assert_eq!(listed, registry);
    assert_eq!(s["$defs"]["Envelope"]["allOf"].as_array().unwrap().len(), ALL.len());
    for event in ALL {
        let branch = s["$defs"]["Envelope"]["allOf"]
            .as_array()
            .unwrap()
            .iter()
            .find(|b| b["if"]["properties"]["type"]["const"] == json!(event.name()))
            .unwrap_or_else(|| panic!("{} has no branch", event.name()));
        let payload = branch["then"]["properties"]["data"]["$ref"].as_str().unwrap();
        let name = payload.trim_start_matches("#/$defs/");
        assert!(s["$defs"].get(name).is_some(), "{} points at {name}", event.name());
    }
}
