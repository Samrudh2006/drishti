//! The WebSocket to the brain, and an in-memory pair for tests.
//!
//! The skeleton speaks plain `ws://` to a brain on this machine only
//! (127.0.0.1, ::1 or localhost). A remote brain over `wss://` is a later,
//! opt-in step.
//!
//! Two things the transport refuses on its own, before the protocol parser
//! sees them: a message larger than the protocol's largest legal frame, and an
//! address that is not loopback. The first is a ceiling so a peer cannot make
//! the client buffer without limit; the second is [`loopback_addr`], and the
//! address it returns is the address that gets connected to - the name is
//! resolved once, checked, and then never resolved again, so a hostname that
//! answers differently on a second lookup cannot move the connection off this
//! machine between the check and the connect.
//!
//! What that does not cover, said plainly: it does not authenticate the brain
//! (plain `ws://` has no server identity), and it does not stop another
//! process on this machine from binding the port first.

use std::io::ErrorKind;
use std::net::{SocketAddr, TcpStream, ToSocketAddrs};
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, channel};
use std::time::Duration;

use tungstenite::protocol::WebSocketConfig;
use tungstenite::{Message, WebSocket};

use crate::protocol::SESSION_PATH;
use crate::protocol::frame::MAX_MEDIA_BYTES;

#[derive(Debug, Clone, PartialEq)]
pub enum Incoming {
    Text(String),
    Binary(Vec<u8>),
    Closed,
}

pub trait Transport {
    fn send_text(&mut self, text: String) -> Result<(), String>;
    fn send_binary(&mut self, bytes: Vec<u8>) -> Result<(), String>;
    /// None when nothing arrived within `timeout`.
    fn recv(&mut self, timeout: Duration) -> Result<Option<Incoming>, String>;
}

/// The websocket layer's ceiling on one message: the protocol's largest legal
/// frame, [`MAX_MEDIA_BYTES`].
///
/// The protocol's parser keeps the tighter per-kind limits ([`MAX_TEXT_BYTES`]
/// for text, [`MAX_MEDIA_BYTES`] for media) and refuses an oversize payload
/// with its own code. This is the outer bound, so an oversize message is
/// refused by the websocket layer instead of being buffered first and refused
/// after. Without it, the only limit was the parser's - which runs once the
/// whole message is already in memory.
pub fn ws_config() -> WebSocketConfig {
    WebSocketConfig::default()
        .max_message_size(Some(MAX_MEDIA_BYTES))
        .max_frame_size(Some(MAX_MEDIA_BYTES))
}

/// Parse `ws://HOST:PORT/v1/session` and refuse anything that is not loopback.
/// This is the only place a brain's address is resolved.
pub fn loopback_addr(url: &str) -> Result<SocketAddr, String> {
    let rest = url
        .strip_prefix("ws://")
        .ok_or("only ws:// to a local brain is supported")?;
    let (authority, path) = rest
        .split_once('/')
        .map(|(a, p)| (a, format!("/{p}")))
        .unwrap_or((rest, String::new()));
    if path != SESSION_PATH {
        return Err(format!("brain URL must end in {SESSION_PATH}"));
    }
    if authority.contains('@') {
        return Err("no credentials in the brain URL".into());
    }
    let addrs: Vec<SocketAddr> = authority
        .to_socket_addrs()
        .map_err(|e| format!("bad brain address: {e}"))?
        .collect();
    let addr = addrs.first().copied().ok_or("bad brain address")?;
    if !addrs.iter().all(|a| a.ip().is_loopback()) {
        return Err("the brain must be on this machine (loopback)".into());
    }
    Ok(addr)
}

pub struct WsTransport {
    ws: WebSocket<TcpStream>,
}

impl WsTransport {
    pub fn connect(url: &str, timeout: Duration) -> Result<Self, String> {
        let addr = loopback_addr(url)?;
        let stream = TcpStream::connect_timeout(&addr, timeout).map_err(|e| format!("cannot reach the brain: {e}"))?;
        stream.set_nodelay(true).ok();
        stream.set_read_timeout(Some(timeout)).map_err(|e| e.to_string())?;
        // A brain that stops reading must not wedge a send forever: the write
        // side gets the same deadline as the read side.
        stream.set_write_timeout(Some(timeout)).map_err(|e| e.to_string())?;
        // The stream is already open to the address `loopback_addr` returned;
        // the URL here is only what the handshake request names.
        let (ws, _resp) =
            tungstenite::client::client_with_config(url, stream, Some(ws_config())).map_err(|e| format!("handshake failed: {e}"))?;
        Ok(WsTransport { ws })
    }
}

impl Transport for WsTransport {
    fn send_text(&mut self, text: String) -> Result<(), String> {
        self.ws.send(Message::text(text)).map_err(|e| e.to_string())
    }
    fn send_binary(&mut self, bytes: Vec<u8>) -> Result<(), String> {
        self.ws.send(Message::binary(bytes)).map_err(|e| e.to_string())
    }
    fn recv(&mut self, timeout: Duration) -> Result<Option<Incoming>, String> {
        self.ws
            .get_mut()
            .set_read_timeout(Some(timeout.max(Duration::from_millis(1))))
            .map_err(|e| e.to_string())?;
        loop {
            return match self.ws.read() {
                Ok(Message::Text(t)) => Ok(Some(Incoming::Text(t.as_str().to_string()))),
                Ok(Message::Binary(b)) => Ok(Some(Incoming::Binary(b.to_vec()))),
                Ok(Message::Close(_)) => Ok(Some(Incoming::Closed)),
                Ok(_) => continue, // ping/pong: tungstenite answers on the next write
                Err(tungstenite::Error::Io(e)) if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut) => {
                    Ok(None)
                }
                Err(tungstenite::Error::ConnectionClosed | tungstenite::Error::AlreadyClosed) => {
                    Ok(Some(Incoming::Closed))
                }
                Err(e) => Err(e.to_string()),
            };
        }
    }
}

/// One end of an in-memory connection.
pub struct MemTransport {
    tx: Sender<Incoming>,
    rx: Receiver<Incoming>,
}

/// (client end, brain end).
pub fn mem_pair() -> (MemTransport, MemTransport) {
    let (a_tx, a_rx) = channel();
    let (b_tx, b_rx) = channel();
    (MemTransport { tx: a_tx, rx: b_rx }, MemTransport { tx: b_tx, rx: a_rx })
}

impl Transport for MemTransport {
    fn send_text(&mut self, text: String) -> Result<(), String> {
        self.tx.send(Incoming::Text(text)).map_err(|_| "peer gone".into())
    }
    fn send_binary(&mut self, bytes: Vec<u8>) -> Result<(), String> {
        self.tx.send(Incoming::Binary(bytes)).map_err(|_| "peer gone".into())
    }
    fn recv(&mut self, timeout: Duration) -> Result<Option<Incoming>, String> {
        match self.rx.recv_timeout(timeout) {
            Ok(m) => Ok(Some(m)),
            Err(RecvTimeoutError::Timeout) => Ok(None),
            Err(RecvTimeoutError::Disconnected) => Ok(Some(Incoming::Closed)),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_loopback_brains() {
        assert!(loopback_addr("ws://127.0.0.1:8765/v1/session").is_ok());
        assert!(loopback_addr("ws://[::1]:8765/v1/session").is_ok());
        assert!(loopback_addr("ws://10.0.0.2:8765/v1/session").is_err());
        assert!(loopback_addr("ws://8.8.8.8:80/v1/session").is_err());
        assert!(loopback_addr("wss://127.0.0.1:8765/v1/session").is_err());
        assert!(loopback_addr("ws://127.0.0.1:8765/other").is_err());
        let with_credentials = format!("ws://user{}127.0.0.1:8765/v1/session", '@');
        assert!(loopback_addr(&with_credentials).is_err());
    }

    #[test]
    fn the_transport_ceiling_is_the_protocols_own() {
        let config = ws_config();
        assert_eq!(config.max_message_size, Some(MAX_MEDIA_BYTES));
        assert_eq!(config.max_frame_size, Some(MAX_MEDIA_BYTES));
        assert!(
            config.max_message_size.unwrap() >= crate::protocol::frame::MAX_TEXT_BYTES,
            "the ceiling must not refuse a legal text frame"
        );
    }

    #[test]
    fn a_name_is_resolved_once_and_the_address_is_what_connects() {
        // `localhost` may answer with ::1 first; whatever it answers with is
        // returned as a resolved address, and that address is what the caller
        // connects to. Two calls agree because both are loopback; the point is
        // that the value handed to `connect_timeout` is an address, not a name.
        let a = loopback_addr("ws://localhost:8765/v1/session").unwrap();
        assert!(a.ip().is_loopback(), "{a}");
        assert_eq!(a.port(), 8765);
    }
}
