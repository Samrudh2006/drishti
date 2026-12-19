//! Which display server the session runs on, which backends that means, and
//! which variables decided it.
//!
//! Two Wayland sessions are not the same session: one with an X server
//! reachable through XWayland and one without look identical to `DISPLAY` and
//! `WAYLAND_DISPLAY` alone, and they are not identical to a person whose
//! portal is broken - the first has an X11 capture path to fall back on and the
//! second does not. So the session is read once, into a `Session` that says
//! which it is and which variable said so, and everything else reads that.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DisplayServer {
    X11,
    Wayland,
    /// No graphical session: the client refuses to start.
    None,
}

/// The session as the environment describes it, with the one fact the server
/// kind alone hides: whether an X server is reachable from a Wayland session.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Session {
    pub server: DisplayServer,
    /// An X server answers on `DISPLAY` from a Wayland session: XWayland. X11
    /// capture there sees only X clients, which is why Wayland still wins, but
    /// it is a path that exists and a pure Wayland compositor has none.
    pub xwayland: bool,
    /// The variable that decided the server kind, for the startup line and for
    /// the refusal when there is no session at all.
    pub because: &'static str,
}

impl Session {
    pub fn read(env: &dyn Fn(&str) -> Option<String>) -> Session {
        let set = |k: &str| env(k).is_some_and(|v| !v.is_empty());
        let kind = env("XDG_SESSION_TYPE").unwrap_or_default().to_ascii_lowercase();
        if set("WAYLAND_DISPLAY") {
            Session {
                server: DisplayServer::Wayland,
                xwayland: set("DISPLAY"),
                because: "WAYLAND_DISPLAY is set",
            }
        } else if kind == "wayland" {
            Session {
                server: DisplayServer::Wayland,
                xwayland: set("DISPLAY"),
                because: "XDG_SESSION_TYPE=wayland",
            }
        } else if kind == "x11" {
            Session {
                server: DisplayServer::X11,
                xwayland: false,
                because: "XDG_SESSION_TYPE=x11",
            }
        } else if set("DISPLAY") {
            Session {
                server: DisplayServer::X11,
                xwayland: false,
                because: "DISPLAY is set",
            }
        } else {
            Session {
                server: DisplayServer::None,
                xwayland: false,
                because: "neither WAYLAND_DISPLAY nor DISPLAY is set",
            }
        }
    }

    /// Whether an X11 capture rung could run in this session at all: on X11,
    /// and under XWayland, where the X server sees at least the X clients. On a
    /// pure Wayland compositor there is no such rung, so a portal that refuses
    /// leaves no capture path.
    pub fn x11_capture_possible(&self) -> bool {
        self.server == DisplayServer::X11 || self.xwayland
    }

    /// One line for a log or an error: which session, and what that means for
    /// capture. `plan` gives a Wayland-with-XWayland session and a pure Wayland
    /// one the same backends, so neither a person nor a log could tell from it
    /// that one of them has a second path.
    pub fn describe(&self) -> String {
        match self.server {
            DisplayServer::X11 => format!("x11 session ({}), x11 capture", self.because),
            DisplayServer::Wayland if self.xwayland => format!(
                "wayland session ({}), portal capture, XWayland present so an X11 rung could run",
                self.because
            ),
            DisplayServer::Wayland => format!(
                "wayland session ({}), portal capture, no X server to fall back to",
                self.because
            ),
            DisplayServer::None => format!("no graphical session: {}", self.because),
        }
    }
}

/// From the session environment. Wayland wins when both are set (XWayland
/// sessions export DISPLAY too, but X11 capture there sees only X clients).
pub fn detect(env: &dyn Fn(&str) -> Option<String>) -> DisplayServer {
    Session::read(env).server
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BackendPlan {
    pub capture_full: &'static str,
    pub capture_private: &'static str,
    pub accessibility: &'static str,
    pub background_input: &'static str,
    pub drive_input: &'static str,
}

pub fn plan(server: DisplayServer) -> Option<BackendPlan> {
    match server {
        DisplayServer::X11 => Some(BackendPlan {
            capture_full: "x11-root",
            capture_private: "x11-composite-per-window",
            accessibility: "at-spi",
            background_input: "at-spi-actions",
            drive_input: "xtest",
        }),
        DisplayServer::Wayland => Some(BackendPlan {
            capture_full: "portal-screencast-monitor",
            capture_private: "portal-screencast-window",
            accessibility: "at-spi",
            background_input: "at-spi-actions",
            drive_input: "portal-remote-desktop",
        }),
        DisplayServer::None => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn env(pairs: &[(&str, &str)]) -> impl Fn(&str) -> Option<String> {
        let m: HashMap<String, String> = pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect();
        move |k| m.get(k).cloned()
    }

    #[test]
    fn detects_the_session() {
        assert_eq!(
            detect(&env(&[("XDG_SESSION_TYPE", "wayland"), ("DISPLAY", ":0")])),
            DisplayServer::Wayland
        );
        assert_eq!(
            detect(&env(&[("WAYLAND_DISPLAY", "wayland-0"), ("DISPLAY", ":0")])),
            DisplayServer::Wayland
        );
        assert_eq!(detect(&env(&[("DISPLAY", ":0")])), DisplayServer::X11);
        assert_eq!(detect(&env(&[("XDG_SESSION_TYPE", "x11")])), DisplayServer::X11);
        assert_eq!(detect(&env(&[("DISPLAY", "")])), DisplayServer::None);
        assert_eq!(plan(DisplayServer::None), None);
        assert_eq!(
            plan(DisplayServer::Wayland).unwrap().capture_private,
            "portal-screencast-window"
        );
    }

    #[test]
    fn xwayland_is_told_apart_from_a_pure_wayland_session() {
        let both = Session::read(&env(&[("WAYLAND_DISPLAY", "wayland-0"), ("DISPLAY", ":0")]));
        let pure = Session::read(&env(&[("WAYLAND_DISPLAY", "wayland-0")]));
        assert_eq!(both.server, DisplayServer::Wayland);
        assert_eq!(pure.server, DisplayServer::Wayland);
        assert!(both.xwayland);
        assert!(!pure.xwayland);

        // Upstream's plan cannot tell them apart: the same backends for both.
        let a = plan(both.server).expect("a wayland plan");
        let b = plan(pure.server).expect("a wayland plan");
        assert_eq!(a, b);
        // The session can, and that is the whole point of it.
        assert!(both.x11_capture_possible());
        assert!(!pure.x11_capture_possible());

        assert!(both.describe().contains("XWayland present"));
        assert!(pure.describe().contains("no X server to fall back to"));
    }

    #[test]
    fn a_session_that_decided_by_xdg_session_type_says_so() {
        let s = Session::read(&env(&[("XDG_SESSION_TYPE", "wayland"), ("DISPLAY", ":1")]));
        assert!(s.xwayland, "DISPLAY is set even without WAYLAND_DISPLAY");
        assert!(s.because.contains("XDG_SESSION_TYPE"));
        let none = Session::read(&env(&[]));
        assert_eq!(none.server, DisplayServer::None);
        assert!(none.describe().contains("neither WAYLAND_DISPLAY nor DISPLAY"));
        assert!(!none.x11_capture_possible());
        assert_eq!(plan(none.server), None);
    }
}
