"""Regenerate the typed postcard formatter with the Hivemind SDK."""

from pathlib import Path

from hive import current, fn, format_text, module, unit


@fn(public=True)
def postcard(recipient: "text", sunset: "bool") -> "text":
    place = current()("Stillwater")  # Node 3 is the live-editable location.
    light = sunset.select("sunset", "sunrise")
    greeting = (recipient == "").select("", ", " + recipient)
    return format_text("Greetings from ", place, " at ", light, greeting, "!")


if __name__ == "__main__":
    Path(__file__).with_name("caption.hvb").write_bytes(unit(module("caption"), postcard))
