"""Standalone UI Automation probe for Windows (no imports from drishti).

Steps 1-10 are isolated so a failure in one does not stop the next.
Each step prints:
    STEP <n> OK <value>
    STEP <n> FAIL <exception type>: <message>
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import uuid

COINIT_APARTMENTTHREADED = 0x2
CLSCTX_INPROC_SERVER = 0x1
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

CLSID_CUIAutomation = "{FF48DBA4-60EF-4201-AA87-54103EEF594E}"
IID_IUIAutomation = "{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}"

CONTROL_TYPES = {
    50000: "Button",
    50001: "Calendar",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50006: "Image",
    50007: "ListItem",
    50008: "List",
    50009: "Menu",
    50010: "MenuBar",
    50011: "MenuItem",
    50012: "ProgressBar",
    50013: "RadioButton",
    50014: "ScrollBar",
    50015: "Slider",
    50016: "Spinner",
    50017: "StatusBar",
    50018: "Tab",
    50019: "TabItem",
    50020: "Text",
    50021: "ToolBar",
    50022: "ToolTip",
    50023: "Tree",
    50024: "TreeItem",
    50025: "Custom",
    50026: "Group",
    50027: "Thumb",
    50028: "DataGrid",
    50029: "DataItem",
    50030: "Document",
    50031: "SplitButton",
    50032: "Window",
    50033: "Pane",
    50034: "Header",
    50035: "HeaderItem",
    50036: "Table",
    50037: "TitleBar",
    50038: "Separator",
    50039: "SemanticZoom",
    50040: "AppBar",
}


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, text: str) -> "GUID":
        u = uuid.UUID(text)
        g = cls()
        g.Data1 = u.time_low
        g.Data2 = u.time_mid
        g.Data3 = u.time_hi_version
        for i, b in enumerate(u.bytes[8:]):
            g.Data4[i] = b
        return g


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wt.LONG),
        ("top", wt.LONG),
        ("right", wt.LONG),
        ("bottom", wt.LONG),
    ]


def _vtbl(ptr: ctypes.c_void_p) -> ctypes.POINTER(ctypes.c_void_p):
    return ctypes.cast(
        ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p)).contents,
        ctypes.POINTER(ctypes.c_void_p),
    )


def _method(ptr: ctypes.c_void_p, index: int, restype, *argtypes):
    fn_type = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    addr = _vtbl(ptr)[index]
    return fn_type(addr)


def _bstr_to_str(bstr: ctypes.c_void_p) -> str:
    if not bstr or not bstr.value:
        return ""
    val = ctypes.wstring_at(bstr.value)
    ctypes.windll.oleaut32.SysFreeString(bstr)
    return val


def _release(ptr: ctypes.c_void_p) -> None:
    if ptr and ptr.value:
        fn = _method(ptr, 2, wt.ULONG)
        fn(ptr)


def _elem_info(elem: ctypes.c_void_p) -> tuple[str, str, str, str]:
    ctype_val = ctypes.c_int(0)
    hr = _method(elem, 21, ctypes.c_long, ctypes.POINTER(ctypes.c_int))(elem, ctypes.byref(ctype_val))
    ctype_name = CONTROL_TYPES.get(ctype_val.value, str(ctype_val.value)) if hr == 0 else f"HR=0x{hr & 0xFFFFFFFF:08X}"

    name_bstr = ctypes.c_void_p()
    hr = _method(elem, 23, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(elem, ctypes.byref(name_bstr))
    name = _bstr_to_str(name_bstr) if hr == 0 else f"HR=0x{hr & 0xFFFFFFFF:08X}"

    aid_bstr = ctypes.c_void_p()
    hr = _method(elem, 29, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(elem, ctypes.byref(aid_bstr))
    aid = _bstr_to_str(aid_bstr) if hr == 0 else f"HR=0x{hr & 0xFFFFFFFF:08X}"

    rect = RECT()
    hr = _method(elem, 43, ctypes.c_long, ctypes.POINTER(RECT))(elem, ctypes.byref(rect))
    if hr == 0:
        rect_str = f"({rect.left},{rect.top},{rect.right},{rect.bottom})"
    else:
        rect_str = f"HR=0x{hr & 0xFFFFFFFF:08X}"

    return ctype_name, name, aid, rect_str


def main() -> int:
    ole32 = ctypes.windll.ole32
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    user32.GetForegroundWindow.restype = wt.HWND
    user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD
    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.OpenProcess.restype = wt.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    kernel32.CloseHandle.restype = wt.BOOL
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wt.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(GUID),
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.c_long

    # STEP 1
    try:
        hr = ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
        u_hr = hr & 0xFFFFFFFF
        print(f"STEP 1 OK HRESULT={hr} hex=0x{u_hr:08X}")
    except Exception as exc:
        print(f"STEP 1 FAIL {type(exc).__name__}: {exc}")

    # STEP 2
    comtypes_mod = None
    try:
        import comtypes.client  # type: ignore

        comtypes_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        print(f"STEP 2 OK {comtypes_mod}")
    except Exception as exc:
        print(f"STEP 2 FAIL {type(exc).__name__}: {exc}")

    # STEP 3
    uia_ptr = ctypes.c_void_p()
    try:
        clsid = GUID.from_str(CLSID_CUIAutomation)
        iid = GUID.from_str(IID_IUIAutomation)
        hr = ole32.CoCreateInstance(
            ctypes.byref(clsid),
            None,
            CLSCTX_INPROC_SERVER,
            ctypes.byref(iid),
            ctypes.byref(uia_ptr),
        )
        u_hr = hr & 0xFFFFFFFF
        if hr == 0 and uia_ptr.value:
            print(f"STEP 3 OK HRESULT={hr} hex=0x{u_hr:08X} ptr=0x{uia_ptr.value:X}")
        else:
            print(f"STEP 3 FAIL COMError: HRESULT={hr} hex=0x{u_hr:08X}")
    except Exception as exc:
        print(f"STEP 3 FAIL {type(exc).__name__}: {exc}")

    # STEP 4
    hwnd = None
    try:
        hwnd = user32.GetForegroundWindow()
        hwnd_int = int(hwnd or 0)
        gt32 = hwnd_int > (2**32)
        print(f"STEP 4 OK hwnd={hwnd_int} hex=0x{hwnd_int:X} gt_2pow32={gt32}")
    except Exception as exc:
        print(f"STEP 4 FAIL {type(exc).__name__}: {exc}")

    # STEP 5
    try:
        buf = ctypes.create_unicode_buffer(512)
        n = user32.GetWindowTextW(hwnd, buf, 512) if hwnd else 0
        title = buf.value
        print(f"STEP 5 OK title={title!r} len={n}")
    except Exception as exc:
        print(f"STEP 5 FAIL {type(exc).__name__}: {exc}")

    # STEP 6
    try:
        buf = ctypes.create_unicode_buffer(256)
        n = user32.GetClassNameW(hwnd, buf, 256) if hwnd else 0
        cls_name = buf.value
        print(f"STEP 6 OK class={cls_name!r} len={n}")
    except Exception as exc:
        print(f"STEP 6 FAIL {type(exc).__name__}: {exc}")

    # STEP 7
    try:
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe_path = ""
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if hproc:
            try:
                pbuf = ctypes.create_unicode_buffer(1024)
                sz = wt.DWORD(1024)
                if kernel32.QueryFullProcessImageNameW(hproc, 0, pbuf, ctypes.byref(sz)):
                    exe_path = pbuf.value
            finally:
                kernel32.CloseHandle(hproc)
        print(f"STEP 7 OK pid={pid.value} exe={exe_path!r}")
    except Exception as exc:
        print(f"STEP 7 FAIL {type(exc).__name__}: {exc}")

    # STEP 8
    root_elem = ctypes.c_void_p()
    try:
        if not uia_ptr.value:
            raise RuntimeError("IUIAutomation object not created")
        if not hwnd:
            raise RuntimeError("no foreground window handle")
        fn = _method(uia_ptr, 6, ctypes.c_long, wt.HWND, ctypes.POINTER(ctypes.c_void_p))
        hr = fn(uia_ptr, hwnd, ctypes.byref(root_elem))
        u_hr = hr & 0xFFFFFFFF
        if hr == 0 and root_elem.value:
            print(f"STEP 8 OK HRESULT={hr} hex=0x{u_hr:08X} elem=0x{root_elem.value:X}")
        else:
            print(f"STEP 8 FAIL COMError: HRESULT={hr} hex=0x{u_hr:08X}")
    except Exception as exc:
        print(f"STEP 8 FAIL {type(exc).__name__}: {exc}")

    # STEP 9
    total = 0
    try:
        if not uia_ptr.value or not root_elem.value:
            raise RuntimeError("missing IUIAutomation or root element")
        walker_ptr = ctypes.c_void_p()
        hr = _method(uia_ptr, 14, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
            uia_ptr, ctypes.byref(walker_ptr)
        )
        if hr != 0 or not walker_ptr.value:
            raise RuntimeError(f"get_ControlViewWalker failed HR=0x{hr & 0xFFFFFFFF:08X}")

        get_first_child = _method(walker_ptr, 4, ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
        get_next_sibling = _method(walker_ptr, 6, ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))

        def walk(parent: ctypes.c_void_p, depth: int) -> None:
            nonlocal total
            if depth > 3:
                return
            child = ctypes.c_void_p()
            hr_c = get_first_child(walker_ptr, parent, ctypes.byref(child))
            if hr_c != 0 or not child.value:
                print(f"STEP 9 FAIL no children at depth {depth}")
                return
            current = child
            while current.value:
                total += 1
                ctype_name, name, aid, rect_str = _elem_info(current)
                print(
                    f"STEP 9 OK depth={depth} type={ctype_name} name={name!r} "
                    f"automation_id={aid!r} rect={rect_str}"
                )
                if depth < 3:
                    walk(current, depth + 1)
                nxt = ctypes.c_void_p()
                hr_n = get_next_sibling(walker_ptr, current, ctypes.byref(nxt))
                _release(current)
                if hr_n != 0 or not nxt.value:
                    break
                current = nxt

        walk(root_elem, 1)
        _release(walker_ptr)
    except Exception as exc:
        print(f"STEP 9 FAIL {type(exc).__name__}: {exc}")
    finally:
        _release(root_elem)
        _release(uia_ptr)

    # STEP 10
    print(f"TOTAL {total} elements")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
