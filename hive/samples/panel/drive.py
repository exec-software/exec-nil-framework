"""Edit a live postcard, or reopen a checked source revision in a fresh VM."""
from argparse import ArgumentParser
import json
from pathlib import Path
import time

from hive import LiveBuffer, LiveError


def _open(sdk, journal, resume, snapshot):
    options = dict(sdk=sdk, source="caption.hvb", probe=("postcard", 17))
    if resume is not None:
        from hive import LiveJournal

        if journal is not None:
            raise ValueError("choose a new journal or resume an existing one")
        saved = LiveJournal(resume)
        if saved.entry != "main.matrix":
            raise ValueError("expected a postcard journal with entry main.matrix")
        caption = saved.files(snapshot)["caption.hvb"]
        return saved.resume(snapshot=snapshot, **options), caption
    if snapshot is not None:
        raise ValueError("a snapshot requires a journal to resume")
    if journal is not None:
        options["journal"] = journal
    here = Path(__file__).resolve().parent
    files = {name: (here / name).read_bytes()
             for name in ("main.matrix", "caption.hvb", "nil.project.nildata")}
    return LiveBuffer("main.matrix", files, **options), files["caption.hvb"]


def exercise(destination=None, *, sdk=None, observe=None, journal=None, resume=None, snapshot=None):
    session, expected = _open(sdk, journal, resume, snapshot)
    with session as live:
        pid = live.wait()["pid"]
        vm, ui = live.vm, live.vm.ui
        if (vm.generation, vm.run) != (1, 1) or not vm.probe:
            raise RuntimeError("expected a fresh VM at the first postcard")
        if bytes(live.source("caption.hvb")) != expected:
            raise RuntimeError("the loaded caption differs from the selected source")
        # Node 3 holds the chosen location. A cold start resets the form and counter.
        location = vm.probe["values"]["3"] if resume is not None else "Stillwater"
        entry = ui.find("entry")
        apply = ui.find("button", "Apply")
        light = ui.find("checkbox", "At sunset")
        preview = ui.find("label", f"Greetings from {location} at sunrise, Mira!")

        def record(edition, place, recipient, sunset):
            text = f"Greetings from {place} at {'sunset' if sunset else 'sunrise'}, {recipient}!"
            card = ui.wait_for("label", text, advance=True, timeout=10)
            ui.find("label", f"Edition {edition}")
            if (vm.pid != pid or card.id != preview.id or ui.read(entry).text != recipient
                    or ui.read(light).checked != sunset or not vm.probe
                    or vm.probe["values"].get("3") != place or vm.probe["values"].get("16") != text):
                raise RuntimeError("widget, process or graph value disagrees with the expected card")
            event = {"pid": pid, "generation": vm.generation, "run": vm.run,
                     "node": 17, "edition": edition, "text": text}
            if journal is not None or resume is not None:
                event["revision"] = live.revision
            print(json.dumps(event, ensure_ascii=False), flush=True)
            if observe:
                observe(live, edition)

        record(1, location, "Mira", False)
        ui.focus(entry)
        ui.fill(entry, "Zoë")
        ui.type(entry, " 雪")
        ui.click(light)
        ui.click(apply)
        record(2, location, "Zoë 雪", True)

        chosen = vm.generation
        if resume is None:
            edit = live.source("caption.hvb").edit("postcard", {3: "Windfall"})
            chosen = live.push("caption.hvb", edit)["generation"]
            ui.click(apply)
            record(3, "Windfall", "Zoë 雪", True)

            # Rewind the sources without undoing the form's text, selection or edition.
            live.restore(1)
            ui.click(apply)
            record(4, "Stillwater", "Zoë 雪", True)
        if destination is not None:
            live.freeze(destination, snapshot=chosen)

        ui.click(ui.find("button", "Close"))
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                vm.rerun(timeout=10)
            except LiveError as error:
                if error.event["event"] == "stopped" and error.event["status"] == 0:
                    return
                raise
            time.sleep(0.025)
        raise TimeoutError("Close did not end the application")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--journal", type=Path, help="store accepted sources in a new journal")
    mode.add_argument("--resume", type=Path, help="run a trusted postcard journal in a new VM")
    parser.add_argument("--snapshot", type=int, help="revision to resume (default: latest)")
    parser.add_argument("--freeze", type=Path, help="export Windfall or the resumed sources to a new folder")
    args = parser.parse_args()
    if args.snapshot is not None and (args.resume is None or args.snapshot < 1):
        parser.error("--snapshot requires --resume and a positive revision number")
    try:
        exercise(args.freeze, journal=args.journal, resume=args.resume, snapshot=args.snapshot)
    except (LookupError, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, json.dumps({"event": "error", "message": str(error)}) + "\n")
