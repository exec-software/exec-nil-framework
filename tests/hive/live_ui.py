#!/usr/bin/env python3
"""Run live GTK control tests exclusively on an authenticated private X server."""

import argparse
from contextlib import ExitStack
import ctypes
from dataclasses import FrozenInstanceError, replace
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(ROOT / "tests/tools")]
from hive import LiveError, LiveJournal, LiveSession
from hive.samples.panel.drive import exercise
from hive_sdk import write_hive_zip
from ui_display_contract import isolated_display


LONG = "雪" * 410 + "α"
# No cooperative points. The app drains real toolkit notifications and
# reports their target and payload through a label, never through SDK calls.
CONTROLS = """book controls
read nil.std.ui
read nil.std.core.option
read nil.std.core.result
read nil.std.threading

checked-result of type T receives outcome as Result of T, text returns T begin paragraph
    consider outcome
        when Result.Ok holding item then give item
        when Result.Error holding failure then evaluate panic with failure
    end consider
end paragraph

main returns override integer begin paragraph
    value surface is checked-result of Window with (create-window with "Live controls", 440, 360)
    value root is window-root with surface
    value file is checked-result of Widget with (create-menu with surface, "File")
    value wrap is checked-result of Widget with (create-menu-check with file, "Wrap lines", "")
    value secret is checked-result of Widget with (create-password-entry with root, "private seed")
    value choices is checked-result of Widget with (create-drop-down with root, "One" plus newline plus "Two" plus newline plus "Three")
    value volume is checked-result of Widget with (create-slider with root, "Volume", -10, 10)
    value disabled is checked-result of Widget with (create-button with root, "Disabled")
    evaluate checked-result of boolean with (set-sensitive with disabled, no)
    value hidden is checked-result of Widget with (create-column with root)
    evaluate checked-result of boolean with (set-visible with hidden, no)
    value blocked is checked-result of Widget with (create-button with hidden, "Hidden")
    variable count as number is 0
    repeat while count is less than 36
        evaluate checked-result of Widget with (create-label with hidden, "duplicate")
        set count to count plus 1
    end repeat
    value detail is checked-result of Widget with (create-label with hidden, "LONG_LABEL")
    value finish is checked-result of Widget with (create-button with root, "Finish")
    value status is checked-result of Widget with (create-label with root, "Pending")
    evaluate checked-result of boolean with (show-window with surface)
    evaluate checked-result of boolean with (set-widget-text with status, "Ready")
    variable running as boolean is yes
    repeat while running and (hotreload.is-enabled with nothing)
        value pending is checked-result of PendingEvent with (poll-event with surface)
        consider pending
            when Option.None then evaluate sleep-ms with 2
            when Option.Some holding notification then begin block
                when (is-click with notification) and (event-for with notification, finish) then
                    set running to no
                otherwise when (is-toggle with notification) and (event-for with notification, wrap) and notification.checked then
                    evaluate checked-result of boolean with (set-widget-text with status, "Wrapped")
                otherwise when (is-text-change with notification) and (event-for with notification, secret) then
                    evaluate checked-result of boolean with (set-widget-text with status, "Edited")
                otherwise when (is-selection-change with notification) and (event-for with notification, choices) then
                    evaluate checked-result of boolean with (set-widget-text with status, formatted "Choice {notification.position}")
                otherwise when (is-value-change with notification) and (event-for with notification, volume) then
                    evaluate checked-result of boolean with (set-widget-text with status, formatted "Volume {notification.position}")
                end when
            end block
        end consider
    end repeat
    evaluate checked-result of boolean with (close-window with surface)
    give 0
end paragraph
""".replace("LONG_LABEL", LONG)


def fails(exception, call):
    try:
        call()
    except exception as error:
        return error
    raise AssertionError(f"expected {exception.__name__}")


def polling(root, sdk, foreign):
    entry = root / "controls.matrix"
    entry.write_text(CONTROLS, encoding="utf-8")
    with LiveSession(entry, cwd=root, sdk=sdk, wait_for_fix=False) as vm:
        ready = vm.wait("ready", timeout=30)
        assert ready["live_ui"] and not ready["cooperative"], ready
        ui = vm.ui
        status = ui.wait_for("label", "Ready", timeout=10)
        pages = ui.tree()
        ids = [w.id for w in pages]
        assert ids == sorted(set(ids)) and len(ids) > 32
        assert sum(w.text == "duplicate" for w in pages) == 36
        fails(LookupError, lambda: ui.find("label", "duplicate"))
        fails(LookupError, lambda: ui.find("button", "Missing"))
        fails(ValueError, lambda: ui.read(foreign))
        fails(FrozenInstanceError, lambda: setattr(status, "text", "altered"))
        preview, = (w for w in pages if w.truncated)
        assert preview.text == LONG[:341] and len(preview.text.encode()) == 1023
        full = ui.find("label", LONG)
        assert full == vm.ui.read(preview) and not full.truncated and full.text == LONG

        hidden, disabled = ui.find("button", "Hidden"), ui.find("button", "Disabled")
        assert hidden.visible is False and disabled.enabled is False
        assert hidden.parent == ui.find("column").id
        slider, choices = ui.find("slider"), ui.find("select")
        for operation, reason in (
            (lambda: ui.click(hidden), "hidden"),
            (lambda: ui.click(disabled), "disabled"),
            (lambda: ui.read(replace(status, id=2**62)), "handle"),
            (lambda: ui.slide(slider, 11), "range"),
            (lambda: ui.fill(status, "wrong kind"), "kind"),
        ):
            event = fails(LiveError, operation).event
            assert event["event"] == "ui_rejected" and reason in event["message"], event

        secret = ui.find("password")
        assert secret.redacted and secret.text is None and "private seed" not in repr(pages)
        fails(ValueError, lambda: ui.type(secret, "a\0b"))
        updated = ui.fill(secret, "never in a snapshot")
        assert updated.redacted and updated.text is None and "text" not in vm.last["widget"]
        assert ui.read(secret).redacted and "never in a snapshot" not in repr(vm.last)
        assert ui.wait_for("label", "Edited").id == status.id
        wrap = ui.find("menu_check", "Wrap lines")
        assert not wrap.checked and wrap.parent == ui.find("menu", "File").id
        ui.click(wrap)
        assert ui.wait_for("label", "Wrapped").id == status.id and ui.read(wrap).checked
        assert choices.selected == 0 and ui.select(choices, 2).selected == 2
        assert ui.wait_for("label", "Choice 2").id == status.id
        assert (slider.minimum, slider.maximum, slider.value) == (-10, 10, -10)
        assert ui.slide(slider, -3).value == -3
        assert ui.wait_for("label", "Volume -3", advance=True).id == status.id
        assert (vm.generation, vm.run, vm.pid) == (1, 1, ready["pid"])
        ui.click(ui.find("button", "Finish"))
        assert vm.wait(timeout=10)["exitCode"] == 0
    assert vm.status == 0


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    parser.add_argument("--xvfb", default=shutil.which("Xvfb"))
    args = parser.parse_args()
    if args.xvfb and args.xvfb.endswith("-NOTFOUND"):
        args.xvfb = shutil.which("Xvfb")
    if (sys.platform != "linux" or not args.xvfb or not os.access(args.xvfb, os.X_OK)
            or not shutil.which("xauth")):
        print("SKIP: live UI needs Linux, private Xvfb and xauth")
        return 77
    with ExitStack() as resources:
        try:
            ctypes.CDLL("libgtk-4.so.1")
            env = resources.enter_context(isolated_display(Path(args.xvfb).resolve()))
        except (AssertionError, OSError, subprocess.SubprocessError) as error:
            print("SKIP: private GTK display unavailable", error)
            return 77
        resources.enter_context(patch.dict(os.environ, env, clear=True))
        root = Path(resources.enter_context(tempfile.TemporaryDirectory(prefix="live UI "))).resolve()
        sdk = root / "sdk"
        sdk.mkdir()
        for tool in ("compiler", "assembler", "interpreter"):
            (sdk / ("nil" + tool)).symlink_to(getattr(args, tool).resolve(strict=True))
        (sdk / "nilstd").symlink_to(ROOT / "nilstd", target_is_directory=True)
        write_hive_zip(ROOT, sdk / "hive.zip")

        def observe(live, edition):
            if edition == 1:
                foreign.append(live.vm.ui.find("entry"))

        foreign = []
        saved = root / "frozen"
        journal = root / "postcards.hivejournal"
        exercise(sdk=sdk, destination=saved, observe=observe, journal=journal)
        assert b"Windfall" in (saved / "caption.hvb").read_bytes()
        assert (saved / "main.matrix").read_bytes() == (ROOT / "hive/samples/panel/main.matrix").read_bytes()
        # Reopen the middle source revision in a fresh VM. The driver checks
        # the first edition, name and light setting before entering text.
        assert LiveJournal(journal).history == (1, 2, 3)
        restored = root / "resumed"
        exercise(sdk=sdk, resume=journal, snapshot=2, destination=restored)
        history = LiveJournal(journal)
        assert history.history == (1, 2, 3, 4)
        assert history.files(4) == history.files(2)
        for name, data in history.files(2).items():
            assert (saved / name).read_bytes() == (restored / name).read_bytes() == data
        polling(root, sdk, foreign[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
