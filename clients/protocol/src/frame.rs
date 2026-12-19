//! Framing: what a text frame is, what a binary frame is, and how big either may
//! get.
//!
//! A websocket carries two kinds of frame and the protocol uses both: text is
//! one JSON envelope, binary is one media packet with a fixed header. The rules
//! live here, with the contract, so a client and the brain cannot disagree about
//! the header or about a limit.
//!
//! Binary media frame: `[1 byte kind][8 bytes float64 ts][4 bytes uint32 seq]`
//! then the payload, header big endian (`>BdI`, 13 bytes), PCM16 samples little
//! endian. The header is checked before the payload is looked at: a frame with a
//! kind this version does not define, a timestamp that is not finite and
//! non-negative, or a size over the limit is refused with the code that names it.
//!
//! The limits are not decoration. A peer that sends a frame larger than the
//! limit is refused before the bytes are copied, so a bug or a hostile peer
//! cannot make this end allocate without bound; the brain's own socket limit is
//! the same 8 MiB.

use crate::error::{Code, ProtocolError};

/// The media header's size in bytes.
pub const HEADER_BYTES: usize = 13;

/// The largest text frame either end will read: one envelope of JSON.
pub const MAX_TEXT_BYTES: usize = 1 << 20;

/// The largest binary frame either end will read, the brain's socket limit.
pub const MAX_MEDIA_BYTES: usize = 8 << 20;

/// What a binary frame carries.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum MediaKind {
    /// Client -> brain JPEG screen frame.
    ScreenFrame = 1,
    /// Client -> brain PCM16 24 kHz mono audio.
    AudioIn = 2,
    /// Brain -> client PCM16 24 kHz mono agent voice.
    VoiceOut = 3,
    /// Brain -> client: stop speaking now. No payload.
    VoiceStop = 4,
    /// Brain -> client: speech may start again. No payload.
    VoiceStart = 5,
}

impl MediaKind {
    pub fn from_byte(b: u8) -> Option<MediaKind> {
        match b {
            1 => Some(MediaKind::ScreenFrame),
            2 => Some(MediaKind::AudioIn),
            3 => Some(MediaKind::VoiceOut),
            4 => Some(MediaKind::VoiceStop),
            5 => Some(MediaKind::VoiceStart),
            _ => None,
        }
    }

    pub fn as_byte(self) -> u8 {
        self as u8
    }

    /// Which way this kind travels, so a receiver can refuse one going the wrong
    /// way instead of playing a screen frame as audio.
    pub fn direction(self) -> crate::event::Direction {
        match self {
            MediaKind::ScreenFrame | MediaKind::AudioIn => crate::event::Direction::ClientToBrain,
            MediaKind::VoiceOut | MediaKind::VoiceStop | MediaKind::VoiceStart => {
                crate::event::Direction::BrainToClient
            }
        }
    }
}

/// One binary frame, borrowed from the bytes it was decoded from.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct MediaFrame<'a> {
    pub kind: MediaKind,
    pub ts: f64,
    pub seq: u32,
    pub payload: &'a [u8],
}

impl<'a> MediaFrame<'a> {
    /// Read one binary frame, header first.
    pub fn decode(frame: &'a [u8]) -> Result<MediaFrame<'a>, ProtocolError> {
        if frame.len() > MAX_MEDIA_BYTES {
            return Err(ProtocolError::new(
                Code::MediaTooLarge,
                format!("{} bytes, the limit is {MAX_MEDIA_BYTES}", frame.len()),
            ));
        }
        if frame.len() < HEADER_BYTES {
            return Err(ProtocolError::new(
                Code::MediaShort,
                format!("{} bytes, the header alone is {HEADER_BYTES}", frame.len()),
            ));
        }
        let kind = MediaKind::from_byte(frame[0])
            .ok_or_else(|| ProtocolError::new(Code::MediaKind, format!("kind {} is not defined", frame[0])))?;
        let ts = f64::from_be_bytes(frame[1..9].try_into().expect("8 bytes"));
        if !ts.is_finite() || ts < 0.0 {
            return Err(ProtocolError::new(
                Code::MediaStamp,
                format!("timestamp {ts} is not finite and non-negative"),
            ));
        }
        let seq = u32::from_be_bytes(frame[9..13].try_into().expect("4 bytes"));
        Ok(MediaFrame {
            kind,
            ts,
            seq,
            payload: &frame[HEADER_BYTES..],
        })
    }

    /// The frame as bytes: the same header [`encode`] writes.
    pub fn encode(&self) -> Vec<u8> {
        encode(self.kind, self.ts, self.seq, self.payload)
    }
}

/// One binary frame with its header in front.
pub fn encode(kind: MediaKind, ts: f64, seq: u32, payload: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(HEADER_BYTES + payload.len());
    out.push(kind.as_byte());
    out.extend_from_slice(&ts.to_be_bytes());
    out.extend_from_slice(&seq.to_be_bytes());
    out.extend_from_slice(payload);
    out
}

/// Header, timestamp, sequence and payload of one binary frame.
pub fn decode(frame: &[u8]) -> Result<(MediaKind, f64, u32, &[u8]), ProtocolError> {
    let f = MediaFrame::decode(frame)?;
    Ok((f.kind, f.ts, f.seq, f.payload))
}

/// One text frame: UTF-8, within the limit.
///
/// The websocket layer hands over bytes, and this is where they become a `&str`
/// or a refusal. A frame over [`MAX_TEXT_BYTES`] is refused before it is parsed.
pub fn text(bytes: &[u8]) -> Result<&str, ProtocolError> {
    if bytes.len() > MAX_TEXT_BYTES {
        return Err(ProtocolError::new(
            Code::TextTooLarge,
            format!("{} bytes, the limit is {MAX_TEXT_BYTES}", bytes.len()),
        ));
    }
    std::str::from_utf8(bytes)
        .map_err(|e| ProtocolError::new(Code::BadEnvelope, format!("text frame is not UTF-8: {e}")))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_header_is_the_layout_python_packs() {
        let f = encode(MediaKind::ScreenFrame, 0.5, 17, b"jpeg");
        // struct.pack(">BdI", 1, 0.5, 17) in Python.
        assert_eq!(&f[..13], &[1, 0x3f, 0xe0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 17]);
        let (k, ts, seq, p) = decode(&f).unwrap();
        assert_eq!((k, ts, seq, p), (MediaKind::ScreenFrame, 0.5, 17, &b"jpeg"[..]));
        assert_eq!(MediaFrame::decode(&f).unwrap().encode(), f);
    }

    #[test]
    fn every_media_kind_round_trips_and_keeps_its_direction() {
        for kind in [MediaKind::ScreenFrame, MediaKind::AudioIn, MediaKind::VoiceOut] {
            let f = encode(kind, 1.25, 9, &[]);
            let back = MediaFrame::decode(&f).unwrap();
            assert_eq!(back.kind, kind);
            assert_eq!(MediaKind::from_byte(kind.as_byte()), Some(kind));
            assert_eq!(back.kind.direction(), kind.direction());
        }
        assert_eq!(
            MediaKind::ScreenFrame.direction(),
            crate::event::Direction::ClientToBrain
        );
        assert_eq!(MediaKind::VoiceOut.direction(), crate::event::Direction::BrainToClient);
    }

    #[test]
    fn a_bad_header_is_refused_by_the_part_that_is_bad() {
        assert_eq!(MediaFrame::decode(&[]).unwrap_err().code(), Code::MediaShort);
        assert_eq!(
            MediaFrame::decode(&encode(MediaKind::AudioIn, 0.0, 1, b"x")[..5])
                .unwrap_err()
                .code(),
            Code::MediaShort
        );
        let mut f = encode(MediaKind::AudioIn, 0.0, 1, b"x");
        f[0] = 9;
        assert_eq!(MediaFrame::decode(&f).unwrap_err().code(), Code::MediaKind);
        for bad in [f64::NAN, f64::INFINITY, -1.0] {
            assert_eq!(
                MediaFrame::decode(&encode(MediaKind::VoiceOut, bad, 1, b""))
                    .unwrap_err()
                    .code(),
                Code::MediaStamp
            );
        }
    }

    #[test]
    fn the_limits_are_refused_before_the_payload_is_read() {
        let big = vec![0u8; MAX_MEDIA_BYTES + 1];
        assert_eq!(MediaFrame::decode(&big).unwrap_err().code(), Code::MediaTooLarge);
        let text = vec![b' '; MAX_TEXT_BYTES + 1];
        assert_eq!(super::text(&text).unwrap_err().code(), Code::TextTooLarge);
        assert_eq!(super::text(&[0xff, 0xfe]).unwrap_err().code(), Code::BadEnvelope);
        assert_eq!(super::text(b"{\"type\":\"say\"}").unwrap(), "{\"type\":\"say\"}");
    }
}
