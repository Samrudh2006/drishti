

def test_the_app_name_is_the_process_name_lowercased_and_without_its_exe() -> None:
    """The brain compares this against what it opened, so the shape is fixed."""
    from drishti.client.win_input import app_name_from_path

    assert app_name_from_path("C:\\Program Files\\Notepad\\notepad.exe") == "notepad"
    assert app_name_from_path("C:/Windows/System32/notepad.EXE") == "notepad"
    assert app_name_from_path("msedge.exe") == "msedge"
    assert app_name_from_path("C:\\tools\\code") == "code"


def test_an_unreadable_path_is_empty_rather_than_a_guess() -> None:
    from drishti.client.win_input import app_name_from_path

    assert app_name_from_path("") == ""
    assert app_name_from_path("   ") == ""
    assert app_name_from_path("C:\\") == ""


def test_off_windows_there_is_no_frontmost_app_and_that_is_not_a_guess() -> None:
    import sys

    from drishti.client.win_input import foreground_app

    if sys.platform == "win32":
        assert isinstance(foreground_app(), str)
    else:
        assert foreground_app() == ""
