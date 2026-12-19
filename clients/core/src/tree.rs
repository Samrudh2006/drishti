//! The element tree: one accessibility read turned into the numbered table the
//! brain is shown, and the question "did what we typed land?" answered from
//! the same read.
//!
//! The OS readers (UI Automation on Windows, AT-SPI on Linux) normalize their
//! own roles and rects and hand the result in as [`Node`]s. Everything that
//! decides what the brain sees happens here, on any OS:
//!
//! - A field's value travels with the node it was read from and reaches the
//!   table for every role the table lists as readable. There is no path that
//!   builds a table entry without asking the node for its value, which is the
//!   guarantee read-back needs: a client that types and then looks must be
//!   able to see what it typed.
//! - A node that does not reach the table is counted, with the reason it was
//!   dropped ([`Drops`]). A read that lists 19 of 35 nodes says where the
//!   other 16 went instead of shrinking silently.
//! - Secure text and everything under it is never listed, and its value is
//!   never carried, whatever the OS reader put in the node.

use crate::privacy::TargetBinding;
use crate::protocol::AxElement;

/// Most elements one table holds.
pub const MAX_ELEMENTS: usize = 150;
/// Longest field value a table entry carries.
pub const MAX_VALUE_CHARS: usize = 200;

/// One accessibility node as an OS backend reads it, rect in frame pixels.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Node {
    /// Normalized role: button, field, link, tab, menuitem, cell, row, checkbox,
    /// radio, combobox, slider, text, image, group, window, terminal, document.
    pub role: String,
    pub title: Option<String>,
    pub label: Option<String>,
    pub placeholder: Option<String>,
    pub id: Option<String>,
    /// What the field holds now, when the backend read it.
    pub value: Option<String>,
    /// AX help text (a tooltip), when the backend has one.
    pub help: Option<String>,
    /// For an element with no name: its nearest named ancestor, not a window.
    pub ancestor: Option<String>,
    /// The title of the sheet, dialog or alert the element sits in.
    pub dialog: Option<String>,
    pub enabled: bool,
    /// Password or other protected text: never listed, nor anything under it.
    pub secure: bool,
    pub owner: Option<TargetBinding>,
    /// The box in the frame the model is shown. This is the space every table
    /// decision is made in: the cap, the reading order and the bounds test.
    pub rect: [i64; 4],
    /// The same box in screen points - what a pointer can reach. A separate
    /// field rather than a convention, because reading the frame box as though
    /// it were screen is how a press lands between the control and the top-left
    /// corner on any downscaled capture. None when the backend could not say.
    pub screen: Option<[i64; 4]>,
    pub children: Vec<Node>,
}

impl Node {
    /// A value as a table entry holds it: at most [`MAX_VALUE_CHARS`] characters.
    pub fn clip(value: &str) -> String {
        value.chars().take(MAX_VALUE_CHARS).collect()
    }
}

/// Roles the table lists, in the order it lists them: enabled controls, then
/// disabled ones, then text and images.
const CONTROLS: [&str; 13] = [
    "button", "field", "link", "tab", "menuitem", "cell", "row", "checkbox", "radio", "combobox", "slider", "document",
    "terminal",
];
const CONTENT: [&str; 2] = ["text", "image"];

/// Roles whose value is carried into the table: a text field and a combo box.
pub fn readable(role: &str) -> bool {
    matches!(role, "field" | "combobox")
}

/// Where the nodes of one read went.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Drops {
    /// A secure field and its whole subtree: never read, never listed.
    pub secure: u32,
    /// Another process's node and its subtree.
    pub foreign: u32,
    /// A node whose centre is outside the frame; its children are still walked.
    pub off_frame: u32,
    /// A role the table does not list (groups, windows, and anything unknown).
    pub unlisted: u32,
    /// Listed, but the backend could not express its box in screen points, so a
    /// pointer could not be aimed at it. Counted, not hidden - and not one of
    /// the drops, because the element is in the table: `total` counts what is
    /// not, `no_screen` says what is in it without a place to aim at.
    pub no_screen: u32,
    /// Past [`MAX_ELEMENTS`].
    pub over_budget: u32,
}

impl Drops {
    pub fn total(&self) -> u32 {
        self.secure + self.foreign + self.off_frame + self.unlisted + self.over_budget
    }

    /// `16 dropped (secure 1, foreign 3, off-frame 2, unlisted 9, no screen box 0, over budget 1)`
    pub fn summary(&self) -> String {
        format!(
            "{} dropped (secure {}, foreign {}, off-frame {}, unlisted {}, no screen box {}, over budget {})",
            self.total(),
            self.secure,
            self.foreign,
            self.off_frame,
            self.unlisted,
            self.no_screen,
            self.over_budget
        )
    }
}

/// One read's table: the numbered elements, whether the read was cut off, and
/// where every node that is not in it went.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Table {
    pub elements: Vec<AxElement>,
    pub truncated: bool,
    /// Nodes the read walked.
    pub read: u32,
    pub drops: Drops,
}

impl Table {
    /// `19 of 35 elements; 16 dropped (...)` - the line the client logs, so a
    /// table that shrank says why.
    pub fn summary(&self) -> String {
        format!("{} of {} elements; {}", self.elements.len(), self.read, self.drops.summary())
    }
}

/// Build the numbered element table of the bound target: enabled controls,
/// then disabled ones, then text and images, each in reading order; at most
/// [`MAX_ELEMENTS`]. Nodes of other processes, secure fields and their
/// subtrees, and nodes whose centre is outside the frame are dropped, and
/// every drop is counted with its reason.
pub fn table(roots: &[Node], binding: TargetBinding, frame: [u32; 2]) -> Table {
    struct Walk<'a> {
        binding: TargetBinding,
        frame: [u32; 2],
        read: u32,
        drops: Drops,
        found: Vec<(u8, &'a Node)>,
    }
    impl<'a> Walk<'a> {
        fn visit(&mut self, n: &'a Node) {
            if n.secure || n.owner != Some(self.binding) {
                // The whole subtree is dropped without being walked, so the
                // count and the reason cover every node it holds.
                let whole = self.subtree(n);
                self.read += whole;
                if n.secure {
                    self.drops.secure += whole;
                } else {
                    self.drops.foreign += whole;
                }
                return;
            }
            self.read += 1;
            let (cx, cy) = (n.rect[0] + n.rect[2] / 2, n.rect[1] + n.rect[3] / 2);
            let inside = cx >= 0 && cy >= 0 && cx < self.frame[0] as i64 && cy < self.frame[1] as i64;
            let group = if CONTROLS.contains(&n.role.as_str()) {
                Some(if n.enabled { 0 } else { 1 })
            } else if CONTENT.contains(&n.role.as_str()) {
                Some(2)
            } else {
                self.drops.unlisted += 1;
                None
            };
            match (group, inside) {
                (Some(g), true) => {
                    if n.screen.is_none() {
                        self.drops.no_screen += 1;
                    }
                    self.found.push((g, n));
                }
                (Some(_), false) => self.drops.off_frame += 1,
                (None, _) => {}
            }
            for c in &n.children {
                self.visit(c);
            }
        }
        fn subtree(&self, n: &Node) -> u32 {
            1 + n.children.iter().map(|c| self.subtree(c)).sum::<u32>()
        }
    }
    let mut w = Walk {
        binding,
        frame,
        read: 0,
        drops: Drops::default(),
        found: Vec::new(),
    };
    for r in roots {
        w.visit(r);
    }
    // Reading order inside a group: top to bottom, then left to right. The
    // sort is stable, so nodes that share a rect keep the tree's order and a
    // re-read numbers the same screen the same way.
    w.found.sort_by_key(|(g, n)| (*g, n.rect[1], n.rect[0]));
    let truncated = w.found.len() > MAX_ELEMENTS;
    let mut drops = w.drops;
    drops.over_budget = w.found.len().saturating_sub(MAX_ELEMENTS) as u32;
    let elements = w
        .found
        .into_iter()
        .take(MAX_ELEMENTS)
        .enumerate()
        .map(|(i, (_, n))| AxElement {
            n: Some(i as u32 + 1),
            role: n.role.clone(),
            title: n.title.clone(),
            label: n.label.clone(),
            placeholder: n.placeholder.clone(),
            id: n.id.clone(),
            help: n.help.as_deref().map(Node::clip).filter(|v| !v.is_empty()),
            ancestor: n.ancestor.as_deref().map(Node::clip).filter(|v| !v.is_empty()),
            dialog: n.dialog.as_deref().map(Node::clip).filter(|v| !v.is_empty()),
            // The one place a table entry's value is decided: a readable role
            // carries the value it was read with, clipped; nothing else does.
            value: readable(&n.role).then(|| Node::clip(n.value.as_deref().unwrap_or(""))).filter(|v| !v.is_empty()),
            enabled: (!n.enabled).then_some(false),
            x: n.rect[0],
            y: n.rect[1],
            w: n.rect[2],
            h: n.rect[3],
        })
        .collect();
    Table {
        elements,
        truncated,
        read: w.read,
        drops,
    }
}

/// The answer to "did what we typed land?".
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Verdict {
    /// A readable field holds the text; its value is the field's whole value.
    Landed(String),
    /// Not visible yet, and the check may look again.
    Waiting,
    /// No readable field holds the text after every look.
    Missing,
}

/// Read-back after typing. A slow app publishes a field's value one or two
/// reads after the keystrokes, so the answer is a bounded sequence of looks,
/// not one look at the moment the command returns.
#[derive(Debug, Clone)]
pub struct ReadBack {
    text: String,
    looks: u8,
    taken: u8,
}

impl ReadBack {
    /// `looks` is how many reads the caller is willing to spend, at least one.
    pub fn new(text: impl Into<String>, looks: u8) -> ReadBack {
        ReadBack {
            text: text.into(),
            looks: looks.max(1),
            taken: 0,
        }
    }

    /// One look at a tree this client just read.
    pub fn look(&mut self, roots: &[Node]) -> Verdict {
        self.taken += 1;
        match typed_in(roots, &self.text) {
            Some(value) => Verdict::Landed(value),
            None if self.taken < self.looks => Verdict::Waiting,
            None => Verdict::Missing,
        }
    }

    pub fn looks_taken(&self) -> u8 {
        self.taken
    }
}

/// The value of the first readable, non-secure field whose value holds `text`.
/// Whitespace at either end of the text is ignored: a field that trims what it
/// was given has still received it.
pub fn typed_in(roots: &[Node], text: &str) -> Option<String> {
    let want = text.trim();
    if want.is_empty() {
        return None;
    }
    fn walk(n: &Node, want: &str) -> Option<String> {
        if n.secure {
            return None;
        }
        if readable(&n.role)
            && let Some(v) = &n.value
            && v.contains(want)
        {
            return Some(v.clone());
        }
        n.children.iter().find_map(|c| walk(c, want))
    }
    roots.iter().find_map(|r| walk(r, want))
}

/// A screen rect (`[x, y, w, h]`, global points) to pixels of the frame that
/// shows `region` at `frame`. On Windows the client is per-monitor DPI aware,
/// so points are already physical pixels; on Linux they are scaled here.
pub fn frame_rect(screen: [f64; 4], region: [f64; 4], frame: [u32; 2]) -> [i64; 4] {
    let sx = frame[0] as f64 / region[2];
    let sy = frame[1] as f64 / region[3];
    [
        ((screen[0] - region[0]) * sx).round() as i64,
        ((screen[1] - region[1]) * sy).round() as i64,
        (screen[2] * sx).round() as i64,
        (screen[3] * sy).round() as i64,
    ]
}

#[cfg(test)]
mod tests {
    use super::*;

    const APP: TargetBinding = TargetBinding {
        pid: 42,
        start_time: 1000,
    };
    const OTHER: TargetBinding = TargetBinding { pid: 7, start_time: 5 };

    fn node(role: &str, title: &str, rect: [i64; 4]) -> Node {
        Node {
            role: role.into(),
            title: Some(title.into()),
            enabled: true,
            owner: Some(APP),
            rect,
            ..Default::default()
        }
    }

    fn field(title: &str, value: &str, rect: [i64; 4]) -> Node {
        Node {
            value: Some(value.into()),
            ..node("field", title, rect)
        }
    }

    /// A window with a group holding every kind of drop.
    fn fixture() -> Node {
        let mut password = node("field", "Password", [10, 50, 200, 20]);
        password.secure = true;
        password.value = Some("hunter2".into());
        password.children.push(node("text", "inner", [12, 52, 10, 10]));
        let mut disabled = node("button", "Later", [10, 10, 50, 20]);
        disabled.enabled = false;
        let mut foreign = node("button", "Other app", [10, 200, 60, 20]);
        foreign.owner = Some(OTHER);
        foreign.children.push(node("text", "their text", [10, 210, 20, 10]));
        let mut window = node("window", "Sign in", [0, 0, 400, 300]);
        window.children = vec![
            node("group", "login", [0, 0, 400, 300]),
            node("text", "Welcome", [10, 0, 80, 10]),
            password,
            node("button", "Sign in", [100, 100, 60, 20]),
            disabled,
            field("User", "sam", [10, 20, 200, 20]),
            foreign,
            node("button", "Offscreen", [5000, 5000, 10, 10]),
            node("mystery", "Unknown role", [10, 60, 10, 10]),
        ];
        window
    }

    #[test]
    fn the_table_carries_the_value_of_every_readable_field() {
        // The defect this replaces: a table built without values can never
        // answer "did the typing land?". Every readable entry has one here.
        let t = table(&[fixture()], APP, [400, 300]).elements;
        let user = t.iter().find(|e| e.title.as_deref() == Some("User")).unwrap();
        assert_eq!(user.value.as_deref(), Some("sam"));
        let readable_entries: Vec<_> = t.iter().filter(|e| readable(&e.role)).collect();
        assert_eq!(readable_entries.len(), 1, "one readable field in the fixture");
        assert!(
            readable_entries.iter().all(|e| e.value.is_some()),
            "a readable entry without a value is the bug this table exists to prevent"
        );
        // A button never carries a value, even if a reader put one on it.
        let button = t.iter().find(|e| e.title.as_deref() == Some("Sign in")).unwrap();
        assert_eq!(button.value, None);
    }

    #[test]
    fn a_secure_field_and_its_subtree_never_reach_the_table_or_a_value() {
        let t = table(&[fixture()], APP, [400, 300]);
        assert!(t.elements.iter().all(|e| e.title.as_deref() != Some("Password")));
        assert!(t.elements.iter().all(|e| e.title.as_deref() != Some("inner")));
        assert!(t.elements.iter().all(|e| e.value.as_deref() != Some("hunter2")));
        assert_eq!(t.drops.secure, 2, "the field and the node under it");
        // And read-back can never report a secure field as the landing place.
        assert_eq!(typed_in(&[fixture()], "hunter2"), None);
    }

    #[test]
    fn every_node_read_is_either_listed_or_counted_with_its_reason() {
        let t = table(&[fixture()], APP, [400, 300]);
        assert_eq!(t.elements.len() as u32 + t.drops.total(), t.read);
        assert_eq!(
            t.drops,
            Drops {
                secure: 2,
                foreign: 2,
                off_frame: 1,
                unlisted: 3, // window, group, mystery
                no_screen: 4, // the fixture's nodes carry no screen box
                over_budget: 0,
            }
        );
        assert_eq!(
            t.summary(),
            "4 of 12 elements; 8 dropped (secure 2, foreign 2, off-frame 1, unlisted 3, no screen box 4, over budget 0)"
        );
    }

    #[test]
    fn the_table_is_numbered_in_reading_order_with_enabled_controls_first() {
        let t = table(&[fixture()], APP, [400, 300]);
        let numbered: Vec<_> = t
            .elements
            .iter()
            .map(|e| (e.n.unwrap(), e.title.clone().unwrap(), e.enabled))
            .collect();
        assert_eq!(
            numbered,
            vec![
                (1, "User".to_string(), None),
                (2, "Sign in".to_string(), None),
                (3, "Later".to_string(), Some(false)),
                (4, "Welcome".to_string(), None),
            ]
        );
        // A second read of the same screen numbers it the same way.
        assert_eq!(table(&[fixture()], APP, [400, 300]).elements, t.elements);
    }

    #[test]
    fn the_cap_is_counted_rather_than_silently_applied() {
        let many: Vec<Node> = (0..200).map(|i| node("button", "b", [i, 0, 1, 1])).collect();
        let t = table(&many, APP, [400, 300]);
        assert_eq!((t.elements.len(), t.truncated), (MAX_ELEMENTS, true));
        assert_eq!(t.drops.over_budget, 200 - MAX_ELEMENTS as u32);
        assert_eq!(t.elements.len() as u32 + t.drops.total(), t.read);
    }

    #[test]
    fn long_values_are_clipped_and_empty_ones_are_left_out() {
        let long = field("Notes", &"x".repeat(500), [0, 0, 100, 20]);
        let t = table(&[long], APP, [400, 300]);
        assert_eq!(t.elements[0].value.as_deref().unwrap().chars().count(), MAX_VALUE_CHARS);
        let empty = field("Empty", "", [0, 0, 100, 20]);
        assert_eq!(table(&[empty], APP, [400, 300]).elements[0].value, None);
    }

    #[test]
    fn read_back_waits_for_a_slow_app_and_then_finds_the_text() {
        let mut app = fixture();
        // The app publishes the typed text on its third read, as a slow one does.
        let mut check = ReadBack::new("hello", 4);
        for published in [None, None, Some("hello")] {
            let mut tree = app.clone();
            tree.children[5].value = Some(published.unwrap_or("sam").to_string());
            let verdict = check.look(std::slice::from_ref(&tree));
            if published.is_none() {
                assert_eq!(verdict, Verdict::Waiting);
            } else {
                assert_eq!(verdict, Verdict::Landed("hello".into()));
            }
        }
        assert_eq!(check.looks_taken(), 3);
        // One look, the way a check that sits after the change gate behaves.
        let mut once = ReadBack::new("hello", 1);
        let mut tree = app.clone();
        tree.children[5].value = Some("sam".into());
        assert_eq!(once.look(std::slice::from_ref(&tree)), Verdict::Missing);
        // And it finds the text when the app is quick.
        app.children[5].value = Some("sam hello".into());
        assert_eq!(ReadBack::new("hello", 1).look(&[app]), Verdict::Landed("sam hello".into()));
    }

    #[test]
    fn read_back_ignores_surrounding_whitespace_and_an_empty_text() {
        let mut app = fixture();
        app.children[5].value = Some("hello".into());
        assert_eq!(typed_in(&[app.clone()], " hello "), Some("hello".into()));
        assert_eq!(typed_in(&[app], "   "), None);
        assert_eq!(ReadBack::new("hello", 1).looks_taken(), 0);
    }


    #[test]
    fn the_bounds_test_is_about_the_frame_and_the_screen_box_is_its_own_space() {
        // A node whose screen box is far outside the frame but whose frame box
        // is inside: the table keeps it, because the frame is what the model is
        // shown. Reading the screen box here is how a downscaled capture drops
        // every element it has.
        let mut inside = node("button", "Save", [10, 10, 80, 24]);
        inside.screen = Some([4000, 3000, 160, 48]);
        let kept = table(&[inside], APP, [400, 300]);
        assert_eq!(kept.elements.len(), 1);
        assert_eq!(kept.drops.off_frame, 0);

        // The other way round: a frame box outside the frame is dropped as
        // off-frame even when its screen box looks plausible.
        let mut outside = node("button", "Away", [900, 900, 80, 24]);
        outside.screen = Some([100, 100, 80, 24]);
        let dropped = table(&[outside], APP, [400, 300]);
        assert_eq!(dropped.elements.len(), 0);
        assert_eq!(dropped.drops.off_frame, 1);

        // A listed element the backend could not place on the screen is kept
        // and counted, not silently dropped: a pointer cannot be aimed at it,
        // and that is a fact the caller needs, not a hole in the table.
        let mut nowhere = node("button", "Floating", [10, 10, 80, 24]);
        nowhere.screen = None;
        let counted = table(&[nowhere], APP, [400, 300]);
        assert_eq!(counted.elements.len(), 1);
        assert_eq!(counted.drops.no_screen, 1);
        assert!(counted.summary().contains("no screen box 1"), "{}", counted.summary());
    }

    #[test]
    fn rects_map_into_the_frame() {
        // A 2560-wide region shown in a 1280-wide frame, offset by its origin.
        assert_eq!(
            frame_rect([300.0, 200.0, 100.0, 40.0], [100.0, 100.0, 2560.0, 1600.0], [1280, 800]),
            [100, 50, 50, 20]
        );
        assert_eq!(
            frame_rect([0.0, 0.0, 10.0, 10.0], [0.0, 0.0, 100.0, 100.0], [100, 100]),
            [0, 0, 10, 10]
        );
    }
}
