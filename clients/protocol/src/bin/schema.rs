//! Write `protocol/drishti-protocol.v1.json` from the table in `src/spec.rs`.
//!
//!     cargo run -p drishti-protocol --bin schema
//!
//! The file is generated, not edited: `tests/spec.rs` fails when the two differ.

fn main() {
    let path = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../protocol/drishti-protocol.v1.json");
    std::fs::write(&path, drishti_protocol::schema::text()).expect("write the document");
    println!("wrote {}", path.display());
}
