//! Versioning: which contract this end speaks, and how it settles that with a
//! peer before either side sends anything else.
//!
//! The version is carried in the endpoint path (`/v1/session`) and settled in
//! the handshake. Two rules make it a negotiation rather than a guess:
//!
//! * a major version this end does not implement is refused before a session
//!   exists, with [`Code::VersionUnsupported`], instead of being parsed as if it
//!   were v1 and failing later at some field;
//! * within a major, both ends take the lower minor, so a newer end can talk to
//!   an older one without either pretending to be the other.
//!
//! A URL that is not a websocket URL, or whose path is not a versioned session
//! path, is [`Code::BadEndpoint`]. The point of checking is that the failure
//! names the endpoint: a typo in a brain URL used to surface as "no
//! session.created from the brain" after a timeout.

use crate::error::{Code, ProtocolError};

/// One point release of the contract.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Version {
    pub major: u32,
    pub minor: u32,
}

impl Version {
    pub const fn new(major: u32, minor: u32) -> Version {
        Version { major, minor }
    }

    /// `1` or `1.2`, as a version may be written in a path or a client name.
    pub fn parse(text: &str) -> Option<Version> {
        let (major, minor) = match text.split_once('.') {
            Some((major, minor)) => (major, minor),
            None => (text, "0"),
        };
        if major.is_empty() || major.len() > 4 || minor.len() > 4 {
            return None;
        }
        if !major.bytes().all(|b| b.is_ascii_digit()) || !minor.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        Some(Version::new(major.parse().ok()?, minor.parse().ok()?))
    }
}

impl std::fmt::Display for Version {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}.{}", self.major, self.minor)
    }
}

/// The version this end implements.
pub const CURRENT: Version = Version::new(1, 0);

/// The major versions this end can speak. One today; the list is what
/// [`negotiate`] checks, so adding v2 is one entry and one dispatcher.
pub const SUPPORTED_MAJORS: [u32; 1] = [1];

/// The session path of [`CURRENT`].
pub const SESSION_PATH: &str = "/v1/session";

/// The endpoint the brain listens on by default.
pub const DEFAULT_BRAIN_URL: &str = "ws://127.0.0.1:8765/v1/session";

/// A parsed brain URL: the URL as given, and the version its path declares.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Endpoint {
    url: String,
    version: Version,
}

impl Endpoint {
    /// Check a brain URL and read its version.
    ///
    /// Accepted: `ws://` or `wss://`, a non-empty authority, and the path
    /// `/v<major>/session`. Everything else is refused with the reason, because
    /// the caller's next step is to say which part is wrong.
    pub fn parse(url: &str) -> Result<Endpoint, ProtocolError> {
        let rest = url
            .strip_prefix("ws://")
            .or_else(|| url.strip_prefix("wss://"))
            .ok_or_else(|| {
                ProtocolError::new(
                    Code::BadEndpoint,
                    format!("{url}: a brain URL starts with ws:// or wss://"),
                )
            })?;
        let (authority, path) = match rest.split_once('/') {
            Some((authority, path)) => (authority, format!("/{path}")),
            None => (rest, String::new()),
        };
        if authority.is_empty() {
            return Err(ProtocolError::new(
                Code::BadEndpoint,
                format!("{url}: no host between the scheme and the path"),
            ));
        }
        if authority.contains(['?', '#']) {
            return Err(ProtocolError::new(
                Code::BadEndpoint,
                format!("{url}: a query or fragment belongs after the path"),
            ));
        }
        let version = session_path_version(&path).ok_or_else(|| {
            ProtocolError::new(Code::BadEndpoint, format!("{url}: the path is not /v<major>/session"))
        })?;
        if !SUPPORTED_MAJORS.contains(&version.major) {
            return Err(ProtocolError::new(
                Code::VersionUnsupported,
                format!("{url}: this end speaks {}, not v{}", CURRENT, version.major),
            ));
        }
        Ok(Endpoint {
            url: url.to_string(),
            version,
        })
    }

    /// [`DEFAULT_BRAIN_URL`], already checked. Cannot fail; the test says so.
    pub fn default_endpoint() -> Endpoint {
        Endpoint::parse(DEFAULT_BRAIN_URL).expect("DEFAULT_BRAIN_URL is a valid endpoint")
    }

    pub fn url(&self) -> &str {
        &self.url
    }

    pub fn version(&self) -> Version {
        self.version
    }
}

/// `/v1/session` -> `Version::new(1, 0)`; `/v1.2/session` -> `1.2`; anything else
/// -> None.
fn session_path_version(path: &str) -> Option<Version> {
    let middle = path.strip_prefix("/v")?.strip_suffix("/session")?;
    if middle.contains('/') {
        return None;
    }
    Version::parse(middle)
}

/// The newer contract both ends know: the lower of two minors.
fn agreed_minor(ours: u32, theirs: u32) -> u32 {
    ours.min(theirs)
}

/// Settle the version with a peer that declared `peer`.
///
/// Same major: the lower minor, which is the newest contract both ends know.
/// Different major: refused, because the two ends would disagree about the shape
/// of every payload and neither can tell which fields the other dropped.
pub fn negotiate(peer: Version) -> Result<Version, ProtocolError> {
    if !SUPPORTED_MAJORS.contains(&peer.major) {
        return Err(ProtocolError::new(
            Code::VersionUnsupported,
            format!("this end speaks {CURRENT}, the peer speaks {peer}"),
        ));
    }
    Ok(Version::new(peer.major, agreed_minor(CURRENT.minor, peer.minor)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn versions_parse_the_way_they_are_written() {
        assert_eq!(Version::parse("1"), Some(Version::new(1, 0)));
        assert_eq!(Version::parse("1.2"), Some(Version::new(1, 2)));
        assert_eq!(Version::parse(""), None);
        assert_eq!(Version::parse("v1"), None);
        assert_eq!(Version::parse("1.x"), None);
        assert_eq!(Version::parse("1.2.3"), None);
        assert_eq!(Version::parse("12345"), None);
        assert_eq!(Version::new(1, 2).to_string(), "1.2");
    }

    #[test]
    fn the_default_url_is_valid_and_names_the_current_version() {
        let e = Endpoint::default_endpoint();
        assert_eq!(e.url(), DEFAULT_BRAIN_URL);
        assert_eq!(e.version(), CURRENT);
        assert_eq!(Endpoint::parse(DEFAULT_BRAIN_URL).unwrap(), e);
    }

    #[test]
    fn an_endpoint_is_refused_for_the_part_that_is_wrong() {
        let cases = [
            ("http://127.0.0.1:8765/v1/session", Code::BadEndpoint),
            ("127.0.0.1:8765/v1/session", Code::BadEndpoint),
            ("ws:///v1/session", Code::BadEndpoint),
            ("ws://127.0.0.1:8765", Code::BadEndpoint),
            ("ws://127.0.0.1:8765/session", Code::BadEndpoint),
            ("ws://127.0.0.1:8765/v1/session/extra", Code::BadEndpoint),
            ("ws://127.0.0.1:8765/vx/session", Code::BadEndpoint),
            ("ws://127.0.0.1:8765/v1/session?x=1", Code::BadEndpoint),
            ("ws://127.0.0.1:8765/v2/session", Code::VersionUnsupported),
            ("wss://brain.example/v3/session", Code::VersionUnsupported),
        ];
        for (url, want) in cases {
            let err = Endpoint::parse(url).unwrap_err();
            assert_eq!(err.code(), want, "{url}: {err}");
        }
        // The two that are right.
        for url in ["ws://127.0.0.1:8765/v1/session", "wss://brain.example/v1/session"] {
            assert!(Endpoint::parse(url).is_ok(), "{url}");
        }
    }

    #[test]
    fn negotiation_takes_the_lower_minor_and_refuses_another_major() {
        assert_eq!(negotiate(Version::new(1, 0)).unwrap(), Version::new(1, 0));
        assert_eq!(negotiate(Version::new(1, 9)).unwrap(), Version::new(1, CURRENT.minor));
        assert_eq!(
            negotiate(Version::new(2, 0)).unwrap_err().code(),
            Code::VersionUnsupported
        );
        assert_eq!(
            negotiate(Version::new(0, 9)).unwrap_err().code(),
            Code::VersionUnsupported
        );
    }
}
