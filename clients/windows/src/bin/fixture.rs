//! FixtureApp for Windows: the window the end-to-end test drives.
//!
//! A borderless top-level window - no title bar, so its accessibility tree holds
//! only the controls below - with a Name field, a Password field holding a known
//! secret, and a button. It reports on stdout, because that is how the test
//! watches it: `ready pid=<n>` once the window is shown, and
//! `pressed name=<text>` on every press of the button. It closes itself after
//! two minutes, so a test that hangs cannot leave a window on the runner.

#[cfg(not(windows))]
fn main() {
    eprintln!("freefall-fixture is a Win32 app; it runs on Windows only");
    std::process::exit(2);
}

#[cfg(windows)]
fn main() {
    if let Err(e) = app::run() {
        eprintln!("fixture: {e}");
        std::process::exit(1);
    }
}

#[cfg(windows)]
mod app {
    use std::io::Write;

    use windows::core::{w, PCWSTR};
    use windows::Win32::Foundation::{HWND, LPARAM, LRESULT, WPARAM};
    use windows::Win32::Graphics::Gdi::{COLOR_WINDOW, HBRUSH};
    use windows::Win32::System::LibraryLoader::GetModuleHandleW;
    use windows::Win32::UI::WindowsAndMessaging::{
        CreateWindowExW, DefWindowProcW, DispatchMessageW, GetDlgItem, GetMessageW, GetWindowTextW, KillTimer,
        LoadCursorW, PostQuitMessage, RegisterClassW, SetTimer, ShowWindow, TranslateMessage, BN_CLICKED,
        BS_PUSHBUTTON, ES_AUTOHSCROLL, ES_PASSWORD, HMENU, IDC_ARROW, MSG, SW_SHOW, WINDOW_EX_STYLE, WINDOW_STYLE,
        WM_COMMAND, WM_DESTROY, WM_TIMER, WNDCLASSW, WS_BORDER, WS_CHILD, WS_POPUP, WS_TABSTOP, WS_VISIBLE,
    };

    pub const NAME_ID: i32 = 1;
    pub const PASSWORD_ID: i32 = 2;
    pub const BUTTON_ID: i32 = 3;

    /// The fixture's secret: the test checks it never leaves the client.
    pub const SECRET: &str = "fixture-secret-7f3a";

    /// Long enough for the slowest test in the lane, short enough that a hung
    /// run cleans up after itself.
    const LIFETIME_MS: u32 = 120_000;

    /// The most text a field may hold. A Win32 edit control with no limit set
    /// takes anything, and the buffer is what the reader has.
    const FIELD_CAPACITY: usize = 512;

    /// A line on stdout, flushed: the test reads this pipe, not a log file.
    fn report(line: &str) {
        println!("{line}");
        let _ = std::io::stdout().flush();
    }

    /// What a WM_COMMAND was about: the notification code and the control's id,
    /// in that order, because that is the order Win32 packs them into wParam.
    fn command(wparam: WPARAM) -> (u32, i32) {
        let id = (wparam.0 & 0xFFFF) as i32;
        let notification = ((wparam.0 >> 16) & 0xFFFF) as u32;
        (notification, id)
    }

    /// A child control's text, or empty when the control is gone or refuses.
    fn control_text(hwnd: HWND, id: i32) -> String {
        // SAFETY: a child of our own window; the buffer outlives the call.
        unsafe {
            let Ok(child) = GetDlgItem(Some(hwnd), id) else {
                return String::new();
            };
            let mut buffer = [0u16; FIELD_CAPACITY];
            let written = GetWindowTextW(child, &mut buffer);
            String::from_utf16_lossy(&buffer[..written.max(0) as usize])
        }
    }

    extern "system" fn wndproc(hwnd: HWND, msg: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
        match msg {
            WM_COMMAND => {
                let (notification, id) = command(wparam);
                if id == BUTTON_ID && notification == BN_CLICKED {
                    report(&format!("pressed name={}", control_text(hwnd, NAME_ID)));
                }
                LRESULT(0)
            }
            WM_TIMER => {
                // SAFETY: our own window and our own timer id.
                unsafe {
                    let _ = KillTimer(Some(hwnd), 1);
                    PostQuitMessage(0);
                }
                LRESULT(0)
            }
            WM_DESTROY => {
                // SAFETY: ends this thread's message loop.
                unsafe { PostQuitMessage(0) };
                LRESULT(0)
            }
            // SAFETY: default handling for everything else.
            _ => unsafe { DefWindowProcW(hwnd, msg, wparam, lparam) },
        }
    }

    fn child(
        parent: HWND,
        class: PCWSTR,
        title: PCWSTR,
        style: u32,
        id: i32,
        rect: [i32; 4],
    ) -> windows::core::Result<HWND> {
        // SAFETY: a child window of our own top-level window.
        unsafe {
            CreateWindowExW(
                WINDOW_EX_STYLE(0),
                class,
                title,
                WS_CHILD | WS_VISIBLE | WINDOW_STYLE(style),
                rect[0],
                rect[1],
                rect[2],
                rect[3],
                Some(parent),
                Some(HMENU(id as isize as *mut _)),
                None,
                None,
            )
        }
    }

    fn label(parent: HWND, text: PCWSTR, rect: [i32; 4], id: i32) -> windows::core::Result<HWND> {
        child(parent, w!("STATIC"), text, 0, id, rect)
    }

    fn edit(parent: HWND, text: PCWSTR, style: u32, id: i32, rect: [i32; 4]) -> windows::core::Result<HWND> {
        child(parent, w!("EDIT"), text, (WS_BORDER | WS_TABSTOP).0 | style, id, rect)
    }

    /// The window itself: borderless, so the accessibility tree starts with the
    /// controls instead of a title bar and a system menu.
    fn frame(instance: windows::Win32::Foundation::HINSTANCE) -> windows::core::Result<HWND> {
        let class = w!("FreefallFixture");
        let wc = WNDCLASSW {
            lpfnWndProc: Some(wndproc),
            hInstance: instance,
            lpszClassName: class,
            hCursor: unsafe { LoadCursorW(None, IDC_ARROW)? },
            hbrBackground: HBRUSH((COLOR_WINDOW.0 + 1) as isize as *mut _),
            ..Default::default()
        };
        // SAFETY: a class of ours, registered once on this thread before any
        // window uses it.
        unsafe { RegisterClassW(&wc) };
        unsafe {
            CreateWindowExW(
                WINDOW_EX_STYLE(0),
                class,
                w!("Freefall Fixture"),
                WS_POPUP | WS_BORDER | WS_VISIBLE,
                120,
                120,
                440,
                200,
                None,
                None,
                Some(instance),
                None,
            )
        }
    }

    /// The three controls, in the order a person reads them.
    fn controls(hwnd: HWND) -> windows::core::Result<()> {
        label(hwnd, w!("Name"), [12, 16, 80, 20], 100)?;
        edit(hwnd, w!(""), ES_AUTOHSCROLL as u32, NAME_ID, [100, 12, 300, 26])?;
        label(hwnd, w!("Password"), [12, 56, 80, 20], 101)?;
        // The secret is a title, not a value typed later: the password field
        // holds it from the first frame, so a capture that runs too early still
        // has something that must not leak.
        let secret: Vec<u16> = SECRET.encode_utf16().chain(Some(0)).collect();
        edit(
            hwnd,
            PCWSTR(secret.as_ptr()),
            (ES_PASSWORD | ES_AUTOHSCROLL) as u32,
            PASSWORD_ID,
            [100, 52, 300, 26],
        )?;
        child(
            hwnd,
            w!("BUTTON"),
            w!("Press me"),
            WS_TABSTOP.0 | BS_PUSHBUTTON as u32,
            BUTTON_ID,
            [100, 110, 140, 34],
        )?;
        Ok(())
    }

    pub fn run() -> windows::core::Result<()> {
        // SAFETY: a plain Win32 window and its message loop on this thread.
        unsafe {
            let instance = GetModuleHandleW(None)?;
            let hwnd = frame(instance.into())?;
            controls(hwnd)?;
            let _ = ShowWindow(hwnd, SW_SHOW);
            SetTimer(Some(hwnd), 1, LIFETIME_MS, None);
            report(&format!("ready pid={}", std::process::id()));
            let mut msg = MSG::default();
            // 0 is WM_QUIT and -1 an error: both end the loop, so a dead window
            // is never spun on.
            while freefall_windows::hooks::pumped(GetMessageW(&mut msg, None, 0, 0).0)
                == freefall_windows::hooks::Pumped::Message
            {
                let _ = TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }
        Ok(())
    }
}
