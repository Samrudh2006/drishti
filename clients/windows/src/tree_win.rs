//! UI Automation elements to the core's nodes, and the action an element
//! takes. Pure: the COM reader (`win::uia_glue`) fills these fields from a
//! cached read and hands them here, so the mapping, the privacy rules and the
//! choice of pattern are tested on any OS.
//!
//! The element table itself is `freefall_client_core::tree`, which is where a
//! field's value reaches the table and where a node that is left out is
//! counted. This module only says what a UIA element is.

use freefall_client_core::backend::AxAction;
use freefall_client_core::privacy::TargetBinding;
use freefall_client_core::protocol::AxElement;
use freefall_client_core::tree::{self, Node};

/// UIA_*ControlTypeId values.
pub mod control {
    pub const BUTTON: i32 = 50000;
    pub const CHECK_BOX: i32 = 50002;
    pub const COMBO_BOX: i32 = 50003;
    pub const EDIT: i32 = 50004;
    pub const HYPERLINK: i32 = 50005;
    pub const IMAGE: i32 = 50006;
    pub const LIST_ITEM: i32 = 50007;
    pub const MENU_ITEM: i32 = 50011;
    pub const RADIO_BUTTON: i32 = 50013;
    pub const SLIDER: i32 = 50015;
    pub const SPINNER: i32 = 50016;
    pub const TAB_ITEM: i32 = 50019;
    pub const TEXT: i32 = 50020;
    pub const TREE_ITEM: i32 = 50024;
    pub const DATA_ITEM: i32 = 50029;
    pub const DOCUMENT: i32 = 50030;
    pub const SPLIT_BUTTON: i32 = 50031;
    pub const WINDOW: i32 = 50032;
}

/// The core's normalized role for a UIA control type.
pub fn role(control_type: i32) -> &'static str {
    use control::*;
    match control_type {
        BUTTON | SPLIT_BUTTON => "button",
        EDIT => "field",
        DOCUMENT => "document", // a whole page or document: not a text field for the focus floor
        HYPERLINK => "link",
        TAB_ITEM => "tab",
        MENU_ITEM => "menuitem",
        DATA_ITEM => "cell",
        LIST_ITEM | TREE_ITEM => "row",
        CHECK_BOX => "checkbox",
        RADIO_BUTTON => "radio",
        COMBO_BOX => "combobox",
        SLIDER | SPINNER => "slider",
        TEXT => "text",
        IMAGE => "image",
        WINDOW => "window",
        _ => "group",
    }
}

/// UIA_*PropertyId values the reader's one cache request holds. The value
/// (ValuePattern.Value) is deliberately not cached: it is read afterwards for
/// text fields only, and never for a password field or anything under it.
pub mod property {
    pub const BOUNDING_RECTANGLE: i32 = 30001;
    pub const PROCESS_ID: i32 = 30002;
    pub const CONTROL_TYPE: i32 = 30003;
    pub const NAME: i32 = 30005;
    pub const IS_ENABLED: i32 = 30010;
    pub const AUTOMATION_ID: i32 = 30011;
    pub const HELP_TEXT: i32 = 30013;
    pub const IS_PASSWORD: i32 = 30019;

    pub const CACHED: [i32; 8] = [
        BOUNDING_RECTANGLE,
        PROCESS_ID,
        CONTROL_TYPE,
        NAME,
        IS_ENABLED,
        AUTOMATION_ID,
        HELP_TEXT,
        IS_PASSWORD,
    ];
}

/// Is the value of this element read for the table? Text fields and combo
/// boxes only, never a password field, never anything under one.
pub fn reads_value(control_type: i32, is_password: bool, under_password: bool) -> bool {
    !is_password && !under_password && matches!(control_type, control::EDIT | control::COMBO_BOX)
}

/// The control patterns an element supports, asked at act time.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Patterns {
    pub invoke: bool,
    pub toggle: bool,
    pub selection_item: bool,
    pub expand_collapse: bool,
    pub value: bool,
    /// LegacyIAccessiblePattern: classic Win32 controls that offer none of the
    /// patterns above still have a default action.
    pub default_action: bool,
}

/// One element as the COM reader read it.
#[derive(Debug, Clone, Default)]
pub struct Element {
    /// Index of the live IUIAutomationElement in the reader's store.
    pub handle: usize,
    pub patterns: Patterns,
    pub control_type: i32,
    pub name: String,
    pub automation_id: String,
    pub help_text: String,
    /// ValuePattern.Value; never read for password fields.
    pub value: Option<String>,
    pub is_enabled: bool,
    /// UIA_IsPasswordPropertyId.
    pub is_password: bool,
    pub process_id: u32,
    /// BoundingRectangle mapped to frame pixels by the reader.
    pub rect: [i64; 4],
    pub children: Vec<Element>,
}

fn non_empty(s: &str) -> Option<String> {
    (!s.trim().is_empty()).then(|| s.to_string())
}

/// One element to the core's node. `start_time` answers the start time of a
/// pid (GetProcessTimes), so each node carries the app instance it belongs to
/// and the core can drop nodes of any other process.
pub fn to_node(e: &Element, start_time: &dyn Fn(u32) -> Option<u64>) -> Node {
    Node {
        role: role(e.control_type).to_string(),
        title: non_empty(&e.name),
        label: non_empty(&e.help_text),
        placeholder: None,
        id: non_empty(&e.automation_id),
        // A password field's value is dropped here, before the core sees it:
        // the privacy rule holds even for a reader that read one by mistake.
        value: if e.is_password {
            None
        } else {
            e.value.as_deref().map(Node::clip).filter(|v| !v.is_empty())
        },
        enabled: e.is_enabled,
        secure: e.is_password,
        owner: start_time(e.process_id).map(|start_time| TargetBinding {
            pid: e.process_id,
            start_time,
        }),
        rect: e.rect,
        children: if e.is_password {
            Vec::new()
        } else {
            e.children.iter().map(|c| to_node(c, start_time)).collect()
        },
    }
}

/// The live element the session picked from the table: walked with the same
/// rules as the table (other processes and password subtrees skipped), same
/// role and names, rect within a pixel. None when it is gone.
pub fn locate<'a>(
    roots: &'a [Element],
    el: &AxElement,
    start_time: &dyn Fn(u32) -> Option<u64>,
    target: TargetBinding,
) -> Option<&'a Element> {
    fn walk<'a>(
        e: &'a Element,
        el: &AxElement,
        start_time: &dyn Fn(u32) -> Option<u64>,
        target: TargetBinding,
    ) -> Option<&'a Element> {
        if e.is_password || start_time(e.process_id) != Some(target.start_time) || e.process_id != target.pid {
            return None;
        }
        let n = to_node(
            &Element {
                children: Vec::new(),
                ..e.clone()
            },
            start_time,
        );
        let close = |a: i64, b: i64| (a - b).abs() <= 1;
        if n.role == el.role
            && (n.title.as_ref(), n.label.as_ref(), n.id.as_ref())
                == (el.title.as_ref(), el.label.as_ref(), el.id.as_ref())
            && close(n.rect[0], el.x)
            && close(n.rect[1], el.y)
            && close(n.rect[2], el.w)
            && close(n.rect[3], el.h)
        {
            return Some(e);
        }
        e.children.iter().find_map(|c| walk(c, el, start_time, target))
    }
    roots.iter().find_map(|r| walk(r, el, start_time, target))
}

/// What the reader does through UI Automation for one action.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Act {
    Invoke,
    Toggle,
    Select,
    Expand,
    /// LegacyIAccessiblePattern.DoDefaultAction: the last press fallback.
    DefaultAction,
    Focus,
    /// ValuePattern.SetValue with the whole new value.
    SetValue(String),
}

impl Act {
    /// `observed.via` for the result.
    pub fn via(&self) -> &'static str {
        match self {
            Act::Invoke | Act::Toggle | Act::Select | Act::Expand | Act::DefaultAction => "ax-press",
            Act::Focus => "ax-focus",
            Act::SetValue(_) => "ax-value",
        }
    }
}

/// Pick the pattern for an action, without the pointer. `current` is the
/// field's ValuePattern.Value read just before (never for a password field);
/// typed text is appended to it.
pub fn plan_act(e: &Element, action: &AxAction, current: Option<&str>) -> Result<Act, String> {
    if e.is_password {
        return Err("bad_command: secure text fields are never read or typed by element".into());
    }
    let p = e.patterns;
    let field = matches!(role(e.control_type), "field" | "combobox" | "document");
    Ok(match action {
        AxAction::Focus => Act::Focus,
        AxAction::Press if p.invoke => Act::Invoke,
        AxAction::Press if p.toggle => Act::Toggle,
        AxAction::Press if p.selection_item => Act::Select,
        AxAction::Press if p.expand_collapse => Act::Expand,
        // "press #N" on a text field focuses it (the planner prompt says so).
        AxAction::Press if field => Act::Focus,
        // Only when no modern pattern is there: one action, chosen here, never
        // a try-and-fall-through.
        AxAction::Press if p.default_action => Act::DefaultAction,
        AxAction::Press => return Err("bad_command: element has no press action".into()),
        AxAction::Insert(text) if p.value => {
            let current = current.ok_or("bad_command: could not read the current field value")?;
            Act::SetValue(format!("{current}{text}"))
        }
        AxAction::Insert(_) => return Err("bad_command: element takes no text".into()),
    })
}

/// Screen rect to frame pixels: the core's mapping, re-exported for the
/// reader so both platforms map the same way.
pub use tree::frame_rect;

#[cfg(test)]
mod tests {
    use super::*;

    const ME: TargetBinding = TargetBinding { pid: 10, start_time: 99 };

    fn el(control_type: i32, name: &str, pid: u32, rect: [i64; 4]) -> Element {
        Element {
            control_type,
            name: name.into(),
            is_enabled: true,
            process_id: pid,
            rect,
            ..Default::default()
        }
    }

    #[test]
    fn a_document_is_not_a_text_field() {
        // The brain treats "field" as a text field that keeps focus; a
        // Document is a whole web page or document.
        assert_eq!(role(control::DOCUMENT), "document");
        assert_eq!(role(control::EDIT), "field");
        assert_eq!(role(control::SPLIT_BUTTON), "button");
        assert_eq!(role(12345), "group");
    }

    #[test]
    fn maps_controls_and_never_lists_password_fields_or_other_processes() {
        let mut pw = el(control::EDIT, "Password", 10, [0, 40, 100, 20]);
        pw.is_password = true;
        pw.value = Some("hunter2".into());
        let mut window = el(control::WINDOW, "Sign in", 10, [0, 0, 400, 300]);
        window.children = vec![
            el(control::EDIT, "User", 10, [0, 10, 100, 20]),
            pw,
            el(control::BUTTON, "OK", 10, [0, 80, 50, 20]),
            el(control::BUTTON, "Injected", 11, [0, 120, 50, 20]),
        ];
        let start = |pid: u32| Some(if pid == 10 { 99 } else { 1 });
        let node = to_node(&window, &start);
        assert_eq!(node.children[1].value, None);
        let table = tree::table(&[node], ME, [400, 300]);
        let names: Vec<_> = table
            .elements
            .iter()
            .map(|e| (e.role.as_str(), e.title.clone().unwrap()))
            .collect();
        assert_eq!(names, vec![("field", "User".to_string()), ("button", "OK".to_string())]);
        assert_eq!(table.drops.secure, 1);
        assert_eq!(table.drops.foreign, 1);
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

    fn fixture() -> Element {
        let mut field = el(control::EDIT, "Name", 10, [10, 20, 200, 24]);
        field.handle = 1;
        field.patterns.value = true;
        let mut button = el(control::BUTTON, "Press me", 10, [10, 100, 90, 30]);
        button.handle = 2;
        button.patterns.invoke = true;
        let mut pw = el(control::EDIT, "Press me", 10, [10, 100, 90, 30]);
        pw.handle = 3;
        pw.is_password = true;
        pw.patterns = Patterns {
            invoke: true,
            value: true,
            ..Default::default()
        };
        let mut window = el(control::WINDOW, "Fixture", 10, [0, 0, 400, 300]);
        window.children = vec![pw, field, button];
        window
    }

    #[test]
    fn locate_finds_the_table_element_and_never_a_password_field() {
        let window = fixture();
        let start = |pid: u32| (pid == 10).then_some(99);
        let table = tree::table(&[to_node(&window, &start)], ME, [400, 300]).elements;
        let button = table.iter().find(|e| e.role == "button").unwrap();
        // The password field has the same name and rect; it is skipped, the button found.
        assert_eq!(locate(std::slice::from_ref(&window), button, &start, ME).unwrap().handle, 2);
        let mut moved = button.clone();
        moved.y += 5;
        assert!(locate(std::slice::from_ref(&window), &moved, &start, ME).is_none());
        let reused = TargetBinding { pid: 10, start_time: 1 };
        assert!(
            locate(std::slice::from_ref(&window), button, &start, reused).is_none(),
            "pid reused"
        );
    }

    #[test]
    fn actions_pick_a_pattern_without_the_pointer() {
        let window = fixture();
        let [pw, field, button] = [&window.children[0], &window.children[1], &window.children[2]];
        assert_eq!(plan_act(button, &AxAction::Press, None).unwrap(), Act::Invoke);
        assert_eq!(plan_act(button, &AxAction::Focus, None).unwrap().via(), "ax-focus");
        assert!(plan_act(button, &AxAction::Insert("x".into()), None).is_err());
        assert_eq!(plan_act(field, &AxAction::Press, None).unwrap(), Act::Focus);
        let insert = AxAction::Insert("lo".into());
        let set = plan_act(field, &insert, Some("hel")).unwrap();
        assert_eq!((set.via(), set), ("ax-value", Act::SetValue("hello".into())));
        let empty = plan_act(field, &insert, Some("")).unwrap();
        assert_eq!(empty, Act::SetValue("lo".into()));
        assert!(plan_act(field, &insert, None).is_err());
        assert!(plan_act(pw, &AxAction::Insert("secret".into()), None).is_err());
        assert!(plan_act(pw, &AxAction::Press, None).is_err());
        let mut check = el(control::CHECK_BOX, "check", 10, [0, 0, 1, 1]);
        check.patterns.toggle = true;
        assert_eq!(plan_act(&check, &AxAction::Press, None).unwrap(), Act::Toggle);
        let text = el(control::TEXT, "text", 10, [0, 0, 1, 1]);
        assert!(plan_act(&text, &AxAction::Press, None).is_err());
    }

    #[test]
    fn default_action_is_the_last_press_fallback_and_never_for_passwords() {
        // A classic Win32 control with only LegacyIAccessible: pressable
        // without the pointer.
        let mut legacy = el(control::BUTTON, "old", 10, [0, 0, 1, 1]);
        legacy.patterns.default_action = true;
        let act = plan_act(&legacy, &AxAction::Press, None).unwrap();
        assert_eq!((act.via(), act), ("ax-press", Act::DefaultAction));
        // A modern pattern always wins; a text field is still focused, not "pressed".
        legacy.patterns.invoke = true;
        assert_eq!(plan_act(&legacy, &AxAction::Press, None).unwrap(), Act::Invoke);
        let mut field = el(control::EDIT, "f", 10, [0, 0, 1, 1]);
        field.patterns.default_action = true;
        assert_eq!(plan_act(&field, &AxAction::Press, None).unwrap(), Act::Focus);
        // Never on a password field, and never for typing.
        let mut pw = el(control::EDIT, "pw", 10, [0, 0, 1, 1]);
        pw.is_password = true;
        pw.patterns.default_action = true;
        assert!(plan_act(&pw, &AxAction::Press, None).is_err());
        let mut other = el(control::BUTTON, "b", 10, [0, 0, 1, 1]);
        other.patterns.default_action = true;
        assert!(plan_act(&other, &AxAction::Insert("x".into()), None).is_err());
    }

    #[test]
    fn values_are_read_for_plain_fields_only() {
        assert!(reads_value(control::EDIT, false, false));
        assert!(!reads_value(control::EDIT, true, false), "password field");
        assert!(!reads_value(control::EDIT, false, true), "under a password field");
        assert!(!reads_value(control::BUTTON, false, false));
        assert!(!reads_value(control::DOCUMENT, false, false), "documents can be huge");
        assert!(
            !property::CACHED.contains(&30045),
            "the value is never in the cache request"
        );
    }
}
