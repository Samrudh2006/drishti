//! The Windows client against the real Python brain - fake model, fake OS
//! backends, any OS: session.create says platform windows, so the brain plans
//! ctrl and never cmd (the Windows key). Dry run, so nothing is posted.
//!
//! The brain is the one thing here that is not Rust, so it is started as a
//! child process: `clients/scripts/fake_brain.py` says `PORT <n>` on stdout
//! once it is listening, and closing its stdin is what stops it. The test is
//! skipped, with the reason, when no Python with the brain installed was named
//! in FREEFALL_PYTHON (`make test-clients` sets it).

use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

use freefall_client_core::fakes;
use freefall_client_core::protocol::BrainEvent;
use freefall_client_core::transport::WsTransport;
use freefall_client_core::{Client, ClientConfig};

/// Provider keys the child must not inherit: the fake brain answers from a
/// script, and a run that quietly reached a real provider would be measuring
/// something else (and spending the user's credit).
const PROVIDER_KEYS: [&str; 4] = [
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "OPENROUTER_API_KEY",
];

/// A running fake brain. Dropping it closes stdin (the brain's stop signal) and
/// then kills the process, so a failed assertion cannot leave one behind.
struct FakeBrain {
    child: Child,
    url: String,
}

impl Drop for FakeBrain {
    fn drop(&mut self) {
        drop(self.child.stdin.take());
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl FakeBrain {
    /// Start the brain, or None when this machine was not told which Python has
    /// it installed.
    fn start() -> Option<FakeBrain> {
        let Ok(python) = std::env::var("FREEFALL_PYTHON") else {
            eprintln!("skipped: set FREEFALL_PYTHON to a Python with the brain installed");
            return None;
        };
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..");
        let data = root.join(".scratch").join("fake-brain-platform");
        std::fs::create_dir_all(&data).unwrap();
        let mut command = Command::new(python);
        command
            .arg(root.join("clients").join("scripts").join("fake_brain.py"))
            .arg("--data-dir")
            .arg(&data)
            .current_dir(&root)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());
        for key in PROVIDER_KEYS {
            command.env_remove(key);
        }
        let mut child = command.spawn().expect("start the fake brain");
        let port = listening_port(&mut child);
        Some(FakeBrain {
            child,
            url: format!("ws://127.0.0.1:{port}/v1/session"),
        })
    }
}

/// The port the brain printed. Reading the line is the handshake: a fixed port
/// would collide with whatever else the runner has, so the brain picks one and
/// says which.
fn listening_port(child: &mut Child) -> String {
    let mut line = String::new();
    BufReader::new(child.stdout.take().unwrap())
        .read_line(&mut line)
        .unwrap();
    let port = line
        .trim()
        .strip_prefix("PORT ")
        .unwrap_or_else(|| panic!("fake brain said {line:?}"));
    port.to_string()
}

#[test]
fn the_brain_plans_ctrl_for_the_windows_client() {
    let Some(brain) = FakeBrain::start() else { return };
    let (backends, h) = fakes::backends(None);
    let cfg = ClientConfig::new(freefall_windows::CLIENT_NAME);
    assert_eq!(
        cfg.platform.as_deref(),
        Some("windows"),
        "the client tells the brain which platform it is on"
    );
    let transport = WsTransport::connect(&brain.url, Duration::from_secs(5)).unwrap();
    let mut client = Client::new(cfg, transport, backends);
    client.start(Duration::from_secs(5)).unwrap();
    client.capture_once().unwrap();
    // An instant command: planned without any model.
    client.send_text("zoom in").unwrap();
    let deadline = Instant::now() + Duration::from_secs(15);
    while client.results.is_empty() {
        assert!(Instant::now() < deadline, "no command: {:?}", client.log);
        if let Some(BrainEvent::TaskUpdated(task)) = client.pump(Duration::from_millis(100)).unwrap()
            && task.state == "done"
        {
            break;
        }
    }
    let planned = client.results[0].observed.as_ref().unwrap()["planned"].to_string();
    assert!(planned.contains("key_down control"), "{planned}");
    assert!(
        !planned.contains("cmd"),
        "a Windows session is never told cmd: {planned}"
    );
    assert!(h.posted.borrow().is_empty(), "dry-run posts nothing");
}
