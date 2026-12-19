//! Binary media frames. The header, the kinds and the limits live with the
//! protocol, because they are the wire contract and not this crate's business:
//! re-exported here so a client keeps one import for its framing.

pub use drishti_protocol::frame::{HEADER_BYTES, MAX_MEDIA_BYTES, MediaFrame, MediaKind, decode, encode};
