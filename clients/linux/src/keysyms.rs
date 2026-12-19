//! Key names from the brain's `press` grammar to X keysyms, and pointer
//! buttons to the two different numbers Linux has for them.
//!
//! There are two consumers and one table, which is the point. XTest (drive
//! mode on X11) posts a key *code*, so the backend looks our keysym up in the
//! keyboard map before it can post anything; the RemoteDesktop portal (drive
//! mode on Wayland) takes the keysym itself. One name-to-keysym answer means
//! the two sessions cannot disagree about what "return" is.
//!
//! Nothing here talks to X, D-Bus or a portal, so every test below runs on any
//! OS, including the machines that never build the Linux client.

use freefall_client_core::lines::Button;

// X11 keysyms (keysymdef.h), named so a reader does not have to decode hex.
const XK_BACK_SPACE: u32 = 0xff08;
const XK_TAB: u32 = 0xff09;
const XK_RETURN: u32 = 0xff0d;
const XK_ESCAPE: u32 = 0xff1b;
const XK_DELETE: u32 = 0xffff;
const XK_HOME: u32 = 0xff50;
const XK_LEFT: u32 = 0xff51;
const XK_UP: u32 = 0xff52;
const XK_RIGHT: u32 = 0xff53;
const XK_DOWN: u32 = 0xff54;
const XK_PAGE_UP: u32 = 0xff55;
const XK_PAGE_DOWN: u32 = 0xff56;
const XK_END: u32 = 0xff57;
const XK_INSERT: u32 = 0xff63;
const XK_HELP: u32 = 0xff6a;
const XK_SPACE: u32 = 0x0020;
const XK_CAPS_LOCK: u32 = 0xffe5;
const XK_SHIFT_L: u32 = 0xffe1;
const XK_SHIFT_R: u32 = 0xffe2;
const XK_CONTROL_L: u32 = 0xffe3;
const XK_CONTROL_R: u32 = 0xffe4;
const XK_ALT_L: u32 = 0xffe9;
const XK_ALT_R: u32 = 0xffea;
const XK_SUPER_L: u32 = 0xffeb;
const XK_SUPER_R: u32 = 0xffec;
const XK_MUTE: u32 = 0x1008ff12;
const XK_VOLUME_DOWN: u32 = 0x1008ff11;
const XK_VOLUME_UP: u32 = 0x1008ff13;
const XK_F1: u32 = 0xffbe;

/// The first keysym the Unicode convention reserves: 0x0100_0000 plus a code
/// point, for every character Latin-1 does not already name.
const UNICODE_KEYSYM_BASE: u32 = 0x0100_0000;

/// Escape, which the monitor thread looks for in the keyboard map.
pub const ESCAPE: u32 = XK_ESCAPE;

/// Modifier keysyms: drive input must not start while the user holds one.
pub const MODIFIERS: [u32; 8] = [
    XK_SHIFT_L,
    XK_SHIFT_R,
    XK_CONTROL_L,
    XK_CONTROL_R,
    XK_ALT_L,
    XK_ALT_R,
    XK_SUPER_L,
    XK_SUPER_R,
];

/// The names the brain may say, and what X calls the same key.
///
/// The grammar is macOS's, because the brain plans for it: its "delete" is
/// backspace and its "forwarddelete" is the key X calls Delete. `cmd` is Super,
/// as on Windows; with `platform: "linux"` the brain plans ctrl shortcuts
/// instead, but the name still has to resolve for the sessions that send it.
fn named(name: &str) -> Option<u32> {
    Some(match name {
        "delete" | "backspace" => XK_BACK_SPACE,
        "tab" => XK_TAB,
        "return" | "enter" => XK_RETURN,
        "escape" | "esc" => XK_ESCAPE,
        "forwarddelete" => XK_DELETE,
        "home" => XK_HOME,
        "left" => XK_LEFT,
        "up" => XK_UP,
        "right" => XK_RIGHT,
        "down" => XK_DOWN,
        "pageup" => XK_PAGE_UP,
        "pagedown" => XK_PAGE_DOWN,
        "end" => XK_END,
        "insert" => XK_INSERT,
        "help" => XK_HELP,
        "space" => XK_SPACE,
        "capslock" => XK_CAPS_LOCK,
        "shift" => XK_SHIFT_L,
        "rightshift" => XK_SHIFT_R,
        "control" | "ctrl" => XK_CONTROL_L,
        "rightcontrol" => XK_CONTROL_R,
        "option" | "alt" => XK_ALT_L,
        "rightoption" => XK_ALT_R,
        "cmd" | "win" | "super" => XK_SUPER_L,
        "rightcmd" => XK_SUPER_R,
        "mute" => XK_MUTE,
        "volumedown" => XK_VOLUME_DOWN,
        "volumeup" => XK_VOLUME_UP,
        _ => return None,
    })
}

/// F1 to F12, the run X numbers from `XK_F1`.
///
/// F13 and above exist in X and the brain never plans them; a silent F13 would
/// post a key nobody asked for, so anything outside the run is refused.
fn function_key(name: &str) -> Option<u32> {
    let number: u32 = name.strip_prefix('f')?.parse().ok()?;
    (1..=12).contains(&number).then(|| XK_F1 + number - 1)
}

/// Latin-1 keeps its own code point as its keysym; the rest of Unicode uses
/// the 0x0100_0000 range.
fn latin1_is_its_own_keysym(code_point: u32) -> bool {
    (0x20..=0x7e).contains(&code_point) || (0xa0..=0xff).contains(&code_point)
}

/// The keysym for one character. A control character that is not one of the
/// two the brain means by name has no keysym: posting it would be a key press
/// the plan did not ask for.
pub fn char_keysym(c: char) -> Option<u32> {
    let code_point = c as u32;
    match c {
        '\n' => Some(XK_RETURN),
        '\t' => Some(XK_TAB),
        _ if c.is_control() => None,
        _ if latin1_is_its_own_keysym(code_point) => Some(code_point),
        _ => Some(UNICODE_KEYSYM_BASE + code_point),
    }
}

/// A key name, case-insensitively, as the brain writes it in a plan.
pub fn keysym(key: &str) -> Result<u32, String> {
    let name = key.to_ascii_lowercase();
    if let Some(sym) = named(&name).or_else(|| function_key(&name)) {
        return Ok(sym);
    }
    let mut chars = name.chars();
    let single = match (chars.next(), chars.next()) {
        (Some(c), None) => Some(c),
        _ => None,
    };
    single
        .and_then(char_keysym)
        .ok_or_else(|| format!("unsupported Linux key: {key}"))
}

/// X core pointer buttons.
pub fn x_button(b: Button) -> u8 {
    match b {
        Button::Left => 1,
        Button::Middle => 2,
        Button::Right => 3,
    }
}

/// X core scroll "buttons": 4 up, 5 down, 6 left, 7 right, one press and
/// release per unit. A hundred units is already more scrolling than one event
/// should carry, so a larger delta is capped rather than posted.
pub fn scroll_buttons(dx: i64, dy: i64) -> Vec<(u8, u32)> {
    const CAP: u64 = 100;
    [(dy, 4u8, 5u8), (dx, 6, 7)]
        .into_iter()
        .filter(|(delta, _, _)| *delta != 0)
        .map(|(delta, negative, positive)| {
            let button = if delta < 0 { negative } else { positive };
            (button, delta.unsigned_abs().min(CAP) as u32)
        })
        .collect()
}

/// linux/input-event-codes.h BTN_LEFT, BTN_RIGHT, BTN_MIDDLE: the codes the
/// RemoteDesktop portal posts.
pub fn evdev_button(b: Button) -> i32 {
    match b {
        Button::Left => 0x110,
        Button::Right => 0x111,
        Button::Middle => 0x112,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_grammar_resolves() {
        assert_eq!(keysym("Return"), Ok(XK_RETURN));
        assert_eq!(keysym("delete"), Ok(XK_BACK_SPACE), "macOS delete is backspace");
        assert_eq!(keysym("forwarddelete"), Ok(XK_DELETE));
        assert_eq!(keysym("cmd"), Ok(XK_SUPER_L));
        assert_eq!(keysym("a"), Ok(0x61));
        assert_eq!(keysym("/"), Ok(0x2f));
    }

    #[test]
    fn function_keys_stop_at_twelve() {
        assert_eq!(keysym("f1"), Ok(XK_F1));
        assert_eq!(keysym("F12"), Ok(XK_F1 + 11));
        assert!(keysym("f13").is_err());
        assert!(keysym("f0").is_err());
    }

    #[test]
    fn a_name_that_is_not_a_key_is_refused() {
        assert!(keysym("hyper").is_err());
        assert!(keysym("").is_err());
        assert!(keysym("ab").is_err());
    }

    #[test]
    fn every_modifier_name_lands_in_the_modifier_set() {
        // The arbiter refuses to start drive input while the user holds a
        // modifier; a name that resolves outside this set would let it start.
        for name in [
            "shift",
            "rightshift",
            "control",
            "ctrl",
            "rightcontrol",
            "option",
            "alt",
            "rightoption",
            "cmd",
            "win",
            "super",
            "rightcmd",
        ] {
            let sym = keysym(name).unwrap_or_else(|e| panic!("{name}: {e}"));
            assert!(MODIFIERS.contains(&sym), "{name} resolves outside MODIFIERS");
        }
        assert_eq!(MODIFIERS.len(), 8);
    }

    #[test]
    fn characters_take_the_keysym_convention() {
        assert_eq!(char_keysym('é'), Some(0xe9), "Latin-1 is its own keysym");
        assert_eq!(char_keysym('€'), Some(UNICODE_KEYSYM_BASE + 0x20ac));
        assert_eq!(char_keysym('\n'), Some(XK_RETURN));
        assert_eq!(char_keysym('\t'), Some(XK_TAB));
        assert_eq!(char_keysym('\u{7}'), None, "a control character is not a key press");
        assert_eq!(char_keysym(' '), Some(XK_SPACE));
    }

    #[test]
    fn buttons_carry_both_numberings() {
        assert_eq!(x_button(Button::Left), 1);
        assert_eq!(x_button(Button::Middle), 2);
        assert_eq!(x_button(Button::Right), 3);
        assert_eq!(evdev_button(Button::Left), 0x110);
        assert_eq!(evdev_button(Button::Right), 0x111);
        assert_eq!(evdev_button(Button::Middle), 0x112);
    }

    #[test]
    fn scrolling_is_buttons_with_a_cap() {
        assert_eq!(scroll_buttons(0, 0), vec![]);
        assert_eq!(scroll_buttons(0, -3), vec![(4, 3)], "up is 4");
        assert_eq!(scroll_buttons(0, 1), vec![(5, 1)], "down is 5");
        assert_eq!(scroll_buttons(-1, 0), vec![(6, 1)], "left is 6");
        assert_eq!(
            scroll_buttons(2, 1),
            vec![(5, 1), (7, 2)],
            "vertical first, then horizontal"
        );
        assert_eq!(
            scroll_buttons(0, 5000),
            vec![(5, 100)],
            "a delta is capped, not multiplied"
        );
    }
}
