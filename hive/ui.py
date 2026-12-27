"""Inspect and operate the current live VM's own native controls."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import struct
import time

from .session import LiveError


@dataclass(frozen=True)
class Widget:
    """Immutable point-in-time view. Use ui.read(widget) to refresh it."""
    _owner: object = field(repr=False)
    id: int
    kind: str
    parent: int = 0
    text: str | None = None
    visible: bool | None = None
    enabled: bool | None = None
    checked: bool | None = None
    focused: bool | None = None
    selected: int | None = None
    value: int | None = None
    minimum: int | None = None
    maximum: int | None = None
    truncated: bool = False
    redacted: bool = False


def _remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("UI request timed out")
    return left


class Controls:
    def __init__(self, session):
        self._vm = session

    def tree(self, *, timeout=120):
        """Return all pages in handle order. Parent IDs describe the layout."""
        deadline = time.monotonic() + timeout
        after, widgets = 0, []
        while True:
            page = self._vm._ui_request(struct.pack("!Bq", 0, after), _remaining(deadline))
            for record in page["widgets"]:
                item = Widget(self._vm, **record)
                if item.id <= after:
                    raise LiveError({"message": "out-of-order UI widget page"})
                widgets.append(item)
                after = item.id
            if not page["more"]:
                return tuple(widgets)
            if not page["widgets"]:
                raise LiveError({"message": "empty UI page with more results pending"})

    def _act(self, action, widget, arg=None, *, timeout=120):
        if not isinstance(widget, Widget):
            raise TypeError("expected a Widget from ui.tree() or ui.find()")
        if widget._owner is not self._vm:
            raise ValueError("widget belongs to another live session")
        data = struct.pack("!Bq", action, widget.id)
        if action in (3, 4):
            if not isinstance(arg, str):
                raise TypeError("expected text for this widget")
            if "\0" in arg:
                raise ValueError("widget text cannot contain NUL")
            data += arg.encode("utf-8")
        elif action in (6, 7):
            if type(arg) is not int:
                raise TypeError("expected an integer for this widget")
            if not -(1 << 63) <= arg < (1 << 63):
                raise ValueError("widget input outside signed i64")
            data += struct.pack("!q", arg)
        result = self._vm._ui_request(data, timeout)["widget"]
        if result["id"] != widget.id:
            raise LiveError({"message": "UI response refers to a different widget"})
        return Widget(self._vm, **result)

    def read(self, widget, *, timeout=120): return self._act(1, widget, timeout=timeout)
    def click(self, widget, *, timeout=120): return self._act(2, widget, timeout=timeout)
    def fill(self, widget, text, *, timeout=120): return self._act(3, widget, text, timeout=timeout)
    def type(self, widget, text, *, timeout=120): return self._act(4, widget, text, timeout=timeout)
    def focus(self, widget, *, timeout=120): return self._act(5, widget, timeout=timeout)
    def select(self, widget, number, *, timeout=120): return self._act(6, widget, number, timeout=timeout)
    def slide(self, widget, number, *, timeout=120): return self._act(7, widget, number, timeout=timeout)

    def _match(self, kind, text, deadline):
        if not isinstance(kind, str) or not kind or (text is not None and not isinstance(text, str)):
            raise TypeError("expected a widget kind and optional exact text")
        matches = []
        for item in self.tree(timeout=_remaining(deadline)):
            if item.kind != kind:
                continue
            if text is not None:
                if item.redacted:
                    continue
                if item.truncated and text.startswith(item.text or ""):
                    item = self.read(item, timeout=_remaining(deadline))
                if item.truncated or item.text != text:
                    continue
            matches.append(item)
        if len(matches) > 1:
            raise LookupError(f"ambiguous {kind!r} selector matched {len(matches)} widgets. "
                              "Choose one by parent or ID from ui.tree()")
        return matches[0] if matches else None

    def find(self, kind, text=None, *, timeout=120):
        """Require one widget with this kind and optional exact text."""
        item = self._match(kind, text, time.monotonic() + timeout)
        if item is None:
            detail = "" if text is None else f" with text {text!r}"
            raise LookupError(f"no {kind!r} widget{detail}")
        return item

    def wait_for(self, kind, text=None, *, advance=False, timeout=5):
        """Poll for a unique widget. Only advance=True releases cooperative frames."""
        if type(advance) is not bool:
            raise TypeError("advance must be a boolean")
        if not math.isfinite(timeout) or timeout < 0:
            raise ValueError("expected a finite nonnegative timeout")
        deadline = time.monotonic() + timeout
        try:
            while True:
                item = self._match(kind, text, deadline)
                if item is not None:
                    return item
                time.sleep(min(0.025, _remaining(deadline)))
                if advance and self._vm._cooperative is True:
                    self._vm.rerun(timeout=_remaining(deadline))
        except TimeoutError as error:
            raise TimeoutError(f"timed out waiting for a matching {kind!r} widget") from error
