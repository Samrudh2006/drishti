//! The AT-SPI bus over zbus (Linux only): the registry's applications, the pid
//! behind each connection, and the per-object Accessible, Component, Text,
//! Action and EditableText calls. What to do with the answers - the walk, the
//! filters, the vocabulary - lives in `atspi` and is tested without a bus.
//!
//! Every call here is aimed at one object, so the connection, the well-known
//! name and the object path travel together in an `Object`. That is the one
//! mistake this layer can make silently: a call that reaches a real object on
//! the wrong bus answers something, and the answer looks like a screen.
//!
//! Not run on a real Linux desktop by its author; the Xvfb end-to-end test
//! exercises it against at-spi2-core and a GTK application.

use std::collections::HashMap;
use std::time::Duration;

use serde::de::DeserializeOwned;
use serde::Serialize;
use zbus::blocking::Connection;
use zbus::zvariant::{DynamicType, OwnedObjectPath, OwnedValue, Type, Value};

use crate::atspi::{NodeInfo, ObjRef, Source};

/// The registry every accessible application registers with, and its root.
const REGISTRY: &str = "org.a11y.atspi.Registry";
const REGISTRY_ROOT: &str = "/org/a11y/atspi/accessible/root";

const ACCESSIBLE: &str = "org.a11y.atspi.Accessible";
const COMPONENT: &str = "org.a11y.atspi.Component";
const TEXT: &str = "org.a11y.atspi.Text";
const EDITABLE_TEXT: &str = "org.a11y.atspi.EditableText";
const ACTION: &str = "org.a11y.atspi.Action";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";

/// ATSPI_COORD_TYPE_SCREEN: extents are wanted in the coordinates the plan
/// uses, not in the object's parent's.
const COORD_SCREEN: u32 = 0;

/// A busy application must not stall the client: every call gives up here.
const CALL_TIMEOUT: Duration = Duration::from_millis(1500);

fn atspi<E: std::fmt::Display>(err: E) -> String {
    format!("at-spi: {err}")
}

/// One accessible object, with everything a call to it needs.
struct Object<'a> {
    conn: &'a Connection,
    dest: &'a str,
    path: &'a str,
}

impl<'a> Object<'a> {
    fn on(conn: &'a Connection, obj: &'a ObjRef) -> Object<'a> {
        Object {
            conn,
            dest: &obj.bus,
            path: &obj.path,
        }
    }

    fn call<B, R>(&self, iface: &str, method: &str, body: &B) -> Result<R, String>
    where
        B: Serialize + DynamicType,
        R: DeserializeOwned + Type,
    {
        self.conn
            .call_method(Some(self.dest), self.path, Some(iface), method, body)
            .map_err(atspi)?
            .body()
            .deserialize::<R>()
            .map_err(atspi)
    }

    fn property<T>(&self, iface: &str, name: &str) -> Result<T, String>
    where
        T: TryFrom<OwnedValue>,
        T::Error: std::fmt::Display,
    {
        let value: OwnedValue = self.call(PROPERTIES, "Get", &(iface, name))?;
        T::try_from(value).map_err(atspi)
    }
}

/// GTK4 and Qt build their trees only once an assistive technology is
/// announced, so the client announces itself. Best effort: a session bus that
/// ignores this still answers the address request below.
fn announce_accessibility(session: &Connection) {
    let _ = session.call_method(
        Some("org.a11y.Bus"),
        "/org/a11y/bus",
        Some(PROPERTIES),
        "Set",
        &("org.a11y.Status", "IsEnabled", Value::from(true)),
    );
}

fn bus_address(session: &Connection) -> Result<String, String> {
    session
        .call_method(
            Some("org.a11y.Bus"),
            "/org/a11y/bus",
            Some("org.a11y.Bus"),
            "GetAddress",
            &(),
        )
        .map_err(atspi)?
        .body()
        .deserialize()
        .map_err(atspi)
}

fn connect_to(address: &str) -> Result<Connection, String> {
    zbus::blocking::connection::Builder::address(address)
        .map_err(atspi)?
        .method_timeout(CALL_TIMEOUT)
        .build()
        .map_err(atspi)
}

/// The (name, path) pairs a GetChildren reply carries, as objects.
fn objects(rows: Vec<(String, OwnedObjectPath)>) -> Vec<ObjRef> {
    rows.into_iter()
        .map(|(bus, path)| ObjRef {
            bus,
            path: path.as_str().to_string(),
        })
        .collect()
}

pub struct DbusSource {
    conn: Connection,
}

impl DbusSource {
    /// Connect to the accessibility bus, whose address the session bus knows.
    ///
    /// Called only for Private mode, where the element table of the bound
    /// target is wanted: a full-screen session never connects, so it never
    /// turns toolkit accessibility on for anything.
    pub fn connect() -> Result<DbusSource, String> {
        let session = Connection::session().map_err(atspi)?;
        announce_accessibility(&session);
        let address = bus_address(&session)?;
        Ok(DbusSource {
            conn: connect_to(&address)?,
        })
    }

    fn object<'a>(&'a self, obj: &'a ObjRef) -> Object<'a> {
        Object::on(&self.conn, obj)
    }

    fn registry(&self) -> Object<'_> {
        Object {
            conn: &self.conn,
            dest: REGISTRY,
            path: REGISTRY_ROOT,
        }
    }

    /// Application names for `--private`, with each application's pid. An
    /// application that will not say its pid or its name is left out rather
    /// than offered as a candidate the user cannot pick between.
    pub fn app_names(&mut self) -> Vec<(u32, String)> {
        let mut out = Vec::new();
        for app in self.apps().unwrap_or_default() {
            let Some(pid) = self.pid(&app.bus) else {
                continue;
            };
            let name = self.object(&app).property::<String>(ACCESSIBLE, "Name");
            if let Ok(name) = name {
                out.push((pid, name));
            }
        }
        out
    }
}

impl Source for DbusSource {
    fn apps(&mut self) -> Result<Vec<ObjRef>, String> {
        let rows: Vec<(String, OwnedObjectPath)> = self.registry().call(ACCESSIBLE, "GetChildren", &())?;
        Ok(objects(rows))
    }

    fn pid(&mut self, bus: &str) -> Option<u32> {
        let daemon = Object {
            conn: &self.conn,
            dest: "org.freedesktop.DBus",
            path: "/org/freedesktop/DBus",
        };
        daemon
            .call("org.freedesktop.DBus", "GetConnectionUnixProcessID", &(bus,))
            .ok()
    }

    fn info(&mut self, obj: &ObjRef) -> Result<NodeInfo, String> {
        let accessible = self.object(obj);
        let interfaces: Vec<String> = accessible.call(ACCESSIBLE, "GetInterfaces", &())?;
        // Extents come from Component, which not every object has; a tree node
        // without them is still a node.
        let extents = if interfaces.iter().any(|iface| iface == COMPONENT) {
            accessible
                .call::<_, (i32, i32, i32, i32)>(COMPONENT, "GetExtents", &(COORD_SCREEN,))
                .ok()
                .map(|(x, y, width, height)| [x, y, width, height])
        } else {
            None
        };
        Ok(NodeInfo {
            role: accessible.call(ACCESSIBLE, "GetRole", &())?,
            role_name: accessible.call(ACCESSIBLE, "GetRoleName", &())?,
            name: accessible.property(ACCESSIBLE, "Name").unwrap_or_default(),
            description: accessible.property(ACCESSIBLE, "Description").unwrap_or_default(),
            states: accessible.call(ACCESSIBLE, "GetState", &())?,
            interfaces,
            extents,
        })
    }

    fn children(&mut self, obj: &ObjRef) -> Result<Vec<ObjRef>, String> {
        let rows: Vec<(String, OwnedObjectPath)> = self.object(obj).call(ACCESSIBLE, "GetChildren", &())?;
        Ok(objects(rows))
    }

    fn text(&mut self, obj: &ObjRef, max: i32) -> Option<String> {
        self.object(obj).call(TEXT, "GetText", &(0i32, max)).ok()
    }

    fn do_action(&mut self, obj: &ObjRef, preferred: &[&str]) -> Result<(), String> {
        let accessible = self.object(obj);
        let actions: Vec<(String, String, String)> = accessible.call(ACTION, "GetActions", &())?;
        if actions.is_empty() {
            return Err("bad_command: the element has no action".into());
        }
        let index_of: HashMap<String, i32> = actions
            .iter()
            .enumerate()
            .map(|(index, action)| (action.0.to_lowercase(), index as i32))
            .collect();
        // Only a press-like action the vocabulary knows: action 0 of an
        // unknown element could delete, expand or open a menu.
        let index = preferred
            .iter()
            .find_map(|name| index_of.get(*name).copied())
            .ok_or("bad_command: the element has no press action (click, press, activate, toggle, jump or open)")?;
        let done: bool = accessible.call(ACTION, "DoAction", &(index,))?;
        if done {
            Ok(())
        } else {
            Err("bad_command: the action was refused".into())
        }
    }

    fn grab_focus(&mut self, obj: &ObjRef) -> Result<(), String> {
        let done: bool = self.object(obj).call(COMPONENT, "GrabFocus", &())?;
        if done {
            Ok(())
        } else {
            Err("bad_command: focus was refused".into())
        }
    }

    fn insert_text(&mut self, obj: &ObjRef, text: &str) -> Result<(), String> {
        let field = self.object(obj);
        // At the caret when there is one, at the end when there is not: a
        // field that never had a caret must not lose the first sentence.
        let caret: i32 = field.property(TEXT, "CaretOffset").unwrap_or(-1);
        let position = if caret >= 0 {
            caret
        } else {
            field.property(TEXT, "CharacterCount").unwrap_or(0)
        };
        let length = text.chars().count() as i32;
        let done: bool = field.call(EDITABLE_TEXT, "InsertText", &(position, text, length))?;
        if done {
            Ok(())
        } else {
            Err("bad_command: the field refused the text".into())
        }
    }
}
