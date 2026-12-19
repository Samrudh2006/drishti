//! One definition per payload, and the check that says so.
//!
//! The contract's whole argument is that a payload has one type in this crate,
//! used by both ends: two definitions of `AxElement` is two answers to "what is
//! an element", and the stricter one silently decides what the wire accepts.
//! That is not a hypothetical - the tree this crate replaced had exactly that,
//! a client-side `AxElement` and a brain-side `AxElement` with different fields.
//!
//! So this test reads the crate's own source and refuses a second definition. It
//! is a source scan rather than a compile-time check on purpose: Rust has no way
//! to say "this name may be defined once in this crate", and a duplicate type is
//! legal as long as it lives in a different module. The scan is the only place
//! the rule can be enforced.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use drishti_protocol::spec;

fn sources() -> Vec<(String, String)> {
    fn walk(dir: &Path, out: &mut Vec<(String, String)>) {
        let mut entries: Vec<PathBuf> = std::fs::read_dir(dir)
            .unwrap_or_else(|e| panic!("{}: {e}", dir.display()))
            .filter_map(|e| e.ok().map(|e| e.path()))
            .collect();
        entries.sort();
        for path in entries {
            if path.is_dir() {
                walk(&path, out);
            } else if path.extension().is_some_and(|e| e == "rs") {
                let rel = path
                    .strip_prefix(env!("CARGO_MANIFEST_DIR"))
                    .unwrap_or(&path)
                    .display()
                    .to_string();
                out.push((rel, std::fs::read_to_string(&path).expect("a source file reads")));
            }
        }
    }
    let mut out = Vec::new();
    walk(&Path::new(env!("CARGO_MANIFEST_DIR")).join("src"), &mut out);
    assert!(
        out.len() > 5,
        "the scan found {} files; it is not reading the crate",
        out.len()
    );
    out
}

/// `(name, line)` for every `pub struct X` and `pub enum X` in a source text.
fn definitions(text: &str) -> Vec<(String, usize)> {
    let mut out = Vec::new();
    for (i, line) in text.lines().enumerate() {
        let trimmed = line.trim_start();
        for keyword in ["pub struct ", "pub enum "] {
            if let Some(rest) = trimmed.strip_prefix(keyword) {
                let name: String = rest.chars().take_while(|c| c.is_alphanumeric() || *c == '_').collect();
                if !name.is_empty() {
                    out.push((name, i + 1));
                }
            }
        }
    }
    out
}

/// The name a payload of the document has in Rust, before normalisation.
///
/// Most are the same name. `Error` is `ErrorEvent` because `Error` is taken, and
/// four entries are not types at all: `Rect`, `Size` and `DisplayId` are aliases,
/// and `BrainEnvelope` states what a brain frame must carry without adding a
/// struct.
fn rust_name(def: &str) -> Option<String> {
    Some(match def {
        "Error" => "ErrorEvent".to_string(),
        "Rect" | "Size" | "DisplayId" | "BrainEnvelope" => return None,
        "AXElement" => "AxElement".to_string(),
        "AXElements" => "AxElements".to_string(),
        "AXResult" => "AxResult".to_string(),
        "AXQuery" => "AxQuery".to_string(),
        other => other.to_string(),
    })
}

fn normalised(name: &str) -> String {
    name.chars()
        .filter(|c| c.is_alphanumeric())
        .flat_map(char::to_lowercase)
        .collect()
}

#[test]
fn no_type_in_this_crate_is_defined_twice() {
    let mut seen: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for (file, text) in sources() {
        for (name, line) in definitions(&text) {
            seen.entry(normalised(&name))
                .or_default()
                .push(format!("{file}:{line}"));
        }
    }
    let twice: Vec<String> = seen
        .iter()
        .filter(|(_, places)| places.len() > 1)
        .map(|(name, places)| format!("{name} at {}", places.join(", ")))
        .collect();
    assert!(
        twice.is_empty(),
        "defined more than once in this crate: {twice:?}. One payload, one type: a second \
         definition is a second answer to what the wire accepts, and the stricter one wins."
    );
    assert!(
        seen.len() > 40,
        "the scan found {} names; it is not reading the crate",
        seen.len()
    );
}

#[test]
fn every_payload_in_the_document_has_exactly_one_definition() {
    let mut seen: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for (file, text) in sources() {
        for (name, line) in definitions(&text) {
            seen.entry(normalised(&name))
                .or_default()
                .push(format!("{file}:{line}"));
        }
    }
    let mut missing = Vec::new();
    for def in spec::DEFS {
        let Some(name) = rust_name(def.name) else {
            continue;
        };
        match seen.get(&normalised(&name)).map(Vec::as_slice) {
            Some([_one]) => {}
            Some(places) => missing.push(format!("{} ({name}) at {places:?}", def.name)),
            None => missing.push(format!("{} ({name}) nowhere", def.name)),
        }
    }
    assert!(
        missing.is_empty(),
        "a payload needs one definition and has not got one: {missing:?}"
    );
}
