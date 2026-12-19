//! UI Automation on the bound target only: one cached read per top-level window
//! of the target's app instance (control view, subtree), then `tree_win` turns
//! the elements into the core's nodes. Field values are read afterwards for
//! plain text fields only; a password field, and anything under one, is never
//! read.
//!
//! The reader owns its COM apartment. That ordering is the point: the client
//! object, every element it handed out, and the apartment they were created in
//! are created on one thread and released on it, elements first and apartment
//! last (`Apartment` is the last field, and Rust drops fields in declaration
//! order). A COM object released after the apartment that owns it is what a
//! breakpoint inside the collector looks like, and a heap fault is not
//! something a caller can catch.
//!
//! Acting never touches the pointer: InvokePattern, TogglePattern,
//! SelectionItemPattern, ExpandCollapsePattern, ValuePattern.SetValue and
//! SetFocus on the element the session picked from the table, and as the last
//! press choice LegacyIAccessible DoDefaultAction (classic Win32 controls with
//! none of those patterns). One action is chosen in `tree_win::plan_act`;
//! never on a password field.

use freefall_client_core::backend::{Accessibility, AxAction};
use freefall_client_core::privacy::TargetBinding;
use freefall_client_core::protocol::AxElement;
use freefall_client_core::tree;
use windows::Win32::System::Com::{
    APTTYPE, APTTYPEQUALIFIER, APTTYPE_NA, APTTYPEQUALIFIER_NONE, CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED,
    CoCreateInstance, CoGetApartmentType, CoInitializeEx, CoUninitialize,
};
use windows::Win32::UI::Accessibility::{
    CUIAutomation, IUIAutomation, IUIAutomationCacheRequest, IUIAutomationElement, IUIAutomationExpandCollapsePattern,
    IUIAutomationInvokePattern, IUIAutomationLegacyIAccessiblePattern, IUIAutomationSelectionItemPattern,
    IUIAutomationTogglePattern, IUIAutomationValuePattern, TreeScope_Subtree, UIA_AutomationIdPropertyId,
    UIA_BoundingRectanglePropertyId, UIA_ControlTypePropertyId, UIA_ExpandCollapsePatternId, UIA_HelpTextPropertyId,
    UIA_InvokePatternId, UIA_IsEnabledPropertyId, UIA_IsPasswordPropertyId, UIA_LegacyIAccessiblePatternId,
    UIA_IsDialogPropertyId, UIA_LabeledByPropertyId, UIA_NamePropertyId, UIA_PROPERTY_ID, UIA_ProcessIdPropertyId,
    UIA_SelectionItemPatternId, UIA_TogglePatternId, UIA_ValuePatternId,
};
use windows::core::BSTR;

use super::probe;
use crate::tree_win::{self, Act, Element, Patterns, property};
use crate::winlist;

// The pure module's ids are the SDK's: checked when this compiles for Windows.
const _: () = {
    assert!(UIA_BoundingRectanglePropertyId.0 == property::BOUNDING_RECTANGLE);
    assert!(UIA_ProcessIdPropertyId.0 == property::PROCESS_ID);
    assert!(UIA_ControlTypePropertyId.0 == property::CONTROL_TYPE);
    assert!(UIA_NamePropertyId.0 == property::NAME);
    assert!(UIA_IsEnabledPropertyId.0 == property::IS_ENABLED);
    assert!(UIA_AutomationIdPropertyId.0 == property::AUTOMATION_ID);
    assert!(UIA_HelpTextPropertyId.0 == property::HELP_TEXT);
    assert!(UIA_IsPasswordPropertyId.0 == property::IS_PASSWORD);
    assert!(UIA_LabeledByPropertyId.0 == property::LABELED_BY);
    assert!(UIA_IsDialogPropertyId.0 == property::IS_DIALOG);
};

/// Bounds of one read, so a huge app cannot stall the session.
const MAX_NODES: usize = 3000;
const MAX_DEPTH: usize = 40;

fn err(what: &'static str) -> impl Fn(windows::core::Error) -> String {
    move |e| format!("uia: {what}: {e}")
}

/// The thread's COM apartment, held for as long as anything COM made on it.
///
/// `enter` initializes and then asks the apartment back: a thread that reaches
/// UI Automation without one does not get an error, it gets a crash inside the
/// collector later, so the check happens here where it can be a message.
pub struct Apartment {
    entered: bool,
}

impl Apartment {
    pub fn enter() -> Result<Apartment, String> {
        // SAFETY: called on the thread that will use COM; the matching
        // CoUninitialize is in Drop, on the same thread.
        let hr = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) };
        if hr.is_err() {
            return Err(format!("COM: {}", windows::core::Error::from(hr)));
        }
        let mut kind: APTTYPE = APTTYPE_NA;
        let mut qualifier: APTTYPEQUALIFIER = APTTYPEQUALIFIER_NONE;
        // SAFETY: two out-parameters of the right type.
        let asked = unsafe { CoGetApartmentType(&mut kind, &mut qualifier) };
        if let Err(e) = asked {
            // SAFETY: the CoInitializeEx above succeeded on this thread.
            unsafe { CoUninitialize() };
            return Err(format!("uia: apartment: {e}"));
        }
        if kind == APTTYPE_NA {
            // SAFETY: as above.
            unsafe { CoUninitialize() };
            return Err("uia: this thread entered no COM apartment, so UI Automation would crash in the collector".into());
        }
        Ok(Apartment { entered: true })
    }
}

impl Drop for Apartment {
    fn drop(&mut self) {
        if self.entered {
            // SAFETY: balances the CoInitializeEx in `enter`, same thread.
            unsafe { CoUninitialize() };
        }
    }
}

pub struct WinAx {
    uia: IUIAutomation,
    cache: IUIAutomationCacheRequest,
    /// Live elements of the last read, indexed by `Element::handle`.
    store: Vec<IUIAutomationElement>,
    last: Vec<Element>,
    /// Last, so it is dropped last: elements and the UIA client first, the
    /// apartment they live in after them.
    _apartment: Apartment,
}

impl WinAx {
    pub fn new() -> Result<WinAx, String> {
        let apartment = Apartment::enter()?;
        // SAFETY: an apartment was just entered on this thread.
        unsafe {
            let uia: IUIAutomation =
                CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER).map_err(err("CUIAutomation"))?;
            let cache = uia.CreateCacheRequest().map_err(err("cache request"))?;
            for id in property::CACHED {
                cache.AddProperty(UIA_PROPERTY_ID(id)).map_err(err("cache property"))?;
            }
            cache.SetTreeScope(TreeScope_Subtree).map_err(err("tree scope"))?;
            cache
                .SetTreeFilter(&uia.ControlViewCondition().map_err(err("control view"))?)
                .map_err(err("tree filter"))?;
            Ok(WinAx {
                uia,
                cache,
                store: Vec::new(),
                last: Vec::new(),
                _apartment: apartment,
            })
        }
    }

    /// One cached element to the pure struct; its value read only when allowed.
    fn read(&mut self, e: &IUIAutomationElement, under_password: bool, depth: usize) -> Result<Element, String> {
        // SAFETY: cached reads on an element from this thread's UIA client.
        unsafe {
            let control_type = e.CachedControlType().map(|c| c.0).unwrap_or(0); // unknown: "group", never listed as a control
            let is_password = e.CachedIsPassword().map(|b| b.as_bool()).unwrap_or(true); // unknown: treat as secret
            let r = e.CachedBoundingRectangle().unwrap_or_default();
            let name = e.CachedName().map(|s| s.to_string()).unwrap_or_default();
            let mut out = Element {
                handle: self.store.len(),
                control_type,
                name: name.clone(),
                automation_id: e.CachedAutomationId().map(|s| s.to_string()).unwrap_or_default(),
                help_text: e.CachedHelpText().map(|s| s.to_string()).unwrap_or_default(),
                is_enabled: e.CachedIsEnabled().map(|b| b.as_bool()).unwrap_or(false),
                is_password,
                // Asked through the interface that carries it; an older
                // element, or one that is not a window, answers false.
                is_dialog: windows::core::Interface::cast::<windows::Win32::UI::Accessibility::IUIAutomationElement9>(e)
                    .and_then(|e9| e9.CachedIsDialog())
                    .map(|b| b.as_bool())
                    .unwrap_or(false),
                // The element the app says labels this one, asked only when the
                // element has no name of its own: a named control needs no label,
                // and this is one live call on the element LabeledBy points at.
                labeled_by: if name.trim().is_empty() {
                    e.CachedLabeledBy()
                        .ok()
                        .and_then(|el| el.CurrentName().ok())
                        .map(|s| s.to_string())
                } else {
                    None
                },
                process_id: e.CachedProcessId().unwrap_or(0) as u32,
                // Screen rect for now; mapped to frame pixels by `tree`.
                rect: [
                    r.left as i64,
                    r.top as i64,
                    (r.right - r.left) as i64,
                    (r.bottom - r.top) as i64,
                ],
                ..Default::default()
            };
            self.store.push(e.clone());
            if tree_win::reads_value(control_type, is_password, under_password)
                && let Ok(p) = e.GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
                && let Ok(v) = p.CurrentValue()
            {
                out.value = Some(v.to_string());
            }
            if depth < MAX_DEPTH
                && self.store.len() < MAX_NODES
                && let Ok(children) = e.GetCachedChildren()
            {
                let n = children.Length().unwrap_or(0);
                for i in 0..n {
                    if self.store.len() >= MAX_NODES {
                        break;
                    }
                    if let Ok(c) = children.GetElement(i) {
                        let child = self.read(&c, under_password || is_password, depth + 1)?;
                        out.children.push(child);
                    }
                }
            }
            Ok(out)
        }
    }

    /// What the element says now, for an element line's effect report: the
    /// field's value, read exactly the way `act` reads the text it appends to,
    /// under the same guard. The element came from the table this client built,
    /// which never lists a password field or anything under one, so the guard
    /// is the existing one and not a new rule.
    ///
    /// `Ok(None)` means the element has no value to read (a button), which is
    /// not an error; `Err("stale_target")` means it is gone.
    ///
    /// Inherent rather than a trait method: the trait's `observe` arrives with
    /// the input seam's effect reporting, and this is the reading it will
    /// delegate to.
    pub fn observe(&mut self, target: TargetBinding, element: &AxElement) -> Result<Option<String>, String> {
        let start = probe::memo_start_time();
        let (handle, is_password) = {
            let found = tree_win::locate(&self.last, element, &start, target).ok_or("stale_target")?;
            (found.handle, found.is_password)
        };
        if is_password {
            return Err("bad_command: secure text fields are never read".into());
        }
        let live = self.store.get(handle).ok_or("stale_target")?.clone();
        // SAFETY: ValuePattern on a live, non-password element of the target.
        unsafe {
            match live.GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId) {
                Ok(p) => p.CurrentValue().map(|v| Some(v.to_string())).map_err(err("observe")),
                Err(_) => Ok(None),
            }
        }
    }

    fn patterns(e: &IUIAutomationElement) -> Patterns {
        // SAFETY: pattern queries on a live element; failures mean "not supported".
        unsafe {
            Patterns {
                invoke: e
                    .GetCurrentPatternAs::<IUIAutomationInvokePattern>(UIA_InvokePatternId)
                    .is_ok(),
                toggle: e
                    .GetCurrentPatternAs::<IUIAutomationTogglePattern>(UIA_TogglePatternId)
                    .is_ok(),
                selection_item: e
                    .GetCurrentPatternAs::<IUIAutomationSelectionItemPattern>(UIA_SelectionItemPatternId)
                    .is_ok(),
                expand_collapse: e
                    .GetCurrentPatternAs::<IUIAutomationExpandCollapsePattern>(UIA_ExpandCollapsePatternId)
                    .is_ok(),
                value: e
                    .GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
                    .is_ok(),
                default_action: e
                    .GetCurrentPatternAs::<IUIAutomationLegacyIAccessiblePattern>(UIA_LegacyIAccessiblePatternId)
                    .and_then(|p| p.CurrentDefaultAction())
                    .is_ok_and(|a| !a.is_empty()),
            }
        }
    }
}

fn map_rects(e: &mut Element, region: [f64; 4], frame: [u32; 2]) {
    let r = e.rect;
    // Kept before the mapping: the frame box and the screen box are two
    // spaces, and the pointer needs the second one.
    e.screen = Some(r);
    e.rect = tree::frame_rect([r[0] as f64, r[1] as f64, r[2] as f64, r[3] as f64], region, frame);
    for c in &mut e.children {
        map_rects(c, region, frame);
    }
}

impl Accessibility for WinAx {
    fn tree(&mut self, target: TargetBinding, region: [f64; 4], frame: [u32; 2]) -> Result<Vec<tree::Node>, String> {
        self.store.clear();
        self.last.clear();
        if probe::start_time(target.pid) != Some(target.start_time) {
            return Err("uia: the target app exited".into());
        }
        // Only the target's own top-level windows: no other process is read.
        let windows = probe::windows();
        for (hwnd, _) in winlist::paint_order(&windows, target).into_iter().rev() {
            // A Store app is read from its CoreWindow: the frame around it
            // belongs to the frame host, and other processes' nodes are dropped
            // by the core's table.
            let (pid, root) = probe::owner_of(probe::hwnd(hwnd));
            if pid != target.pid {
                continue; // changed owner between the list and the read
            }
            // SAFETY: a window of the target, checked just above.
            let root = match unsafe { self.uia.ElementFromHandleBuildCache(probe::hwnd(root), &self.cache) } {
                Ok(r) => r,
                Err(_) => continue, // closed between the list and the read
            };
            let mut e = self.read(&root, false, 0)?;
            // The two names that are facts about the tree rather than the
            // element: what it sits inside, and whether that is a dialog.
            tree_win::annotate(&mut e);
            map_rects(&mut e, region, frame);
            self.last.push(e);
        }
        let start = probe::memo_start_time();
        Ok(self.last.iter().map(|e| tree_win::to_node(e, &start)).collect())
    }

    fn act(&mut self, target: TargetBinding, element: &AxElement, action: &AxAction) -> Result<&'static str, String> {
        let start = probe::memo_start_time();
        let found = tree_win::locate(&self.last, element, &start, target)
            .ok_or("stale_target")?
            .clone();
        let live = self.store.get(found.handle).ok_or("stale_target")?.clone();
        let mut e = found;
        e.patterns = Self::patterns(&live);
        // The current text, to append to (never read for a password field:
        // plan_act refuses those before anything is read or written).
        let current = if matches!(action, AxAction::Insert(_)) && !e.is_password {
            // SAFETY: ValuePattern on a live, non-password element of the target.
            unsafe {
                let p = live
                    .GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
                    .ok();
                if let Some(p) = &p
                    && p.CurrentIsReadOnly().map(|b| b.as_bool()).unwrap_or(true)
                {
                    return Err("bad_command: the field is read-only".into());
                }
                p.and_then(|p| p.CurrentValue().ok()).map(|v| v.to_string())
            }
        } else {
            None
        };
        let act = tree_win::plan_act(&e, action, current.as_deref())?;
        // SAFETY: pattern calls on a live element of the bound target.
        unsafe {
            match &act {
                Act::Invoke => live
                    .GetCurrentPatternAs::<IUIAutomationInvokePattern>(UIA_InvokePatternId)
                    .and_then(|p| p.Invoke()),
                Act::Toggle => live
                    .GetCurrentPatternAs::<IUIAutomationTogglePattern>(UIA_TogglePatternId)
                    .and_then(|p| p.Toggle()),
                Act::Select => live
                    .GetCurrentPatternAs::<IUIAutomationSelectionItemPattern>(UIA_SelectionItemPatternId)
                    .and_then(|p| p.Select()),
                Act::Expand => live
                    .GetCurrentPatternAs::<IUIAutomationExpandCollapsePattern>(UIA_ExpandCollapsePatternId)
                    .and_then(|p| p.Expand()),
                Act::DefaultAction => live
                    .GetCurrentPatternAs::<IUIAutomationLegacyIAccessiblePattern>(UIA_LegacyIAccessiblePatternId)
                    .and_then(|p| p.DoDefaultAction()),
                Act::Focus => live.SetFocus(),
                Act::SetValue(v) => live
                    .GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
                    .and_then(|p| p.SetValue(&BSTR::from(v.as_str()))),
            }
        }
        .map_err(err("act"))?;
        Ok(act.via())
    }
}
