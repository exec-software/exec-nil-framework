"""Snapshot-based Hivemind edits, checked by the same compiler as a build.

Use Source(path).edit("main", {2: 9}).save() for a checked constant edit.
An edit returns a separate snapshot. Nothing is published on a failed check.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import islice
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import tempfile

if __package__:
    from .author import _fragment, state
    from .graph import OP, instruction, literal, uint
    from .hvb import field, emit
else:
    from author import _fragment, state
    from graph import OP, instruction, literal, uint
    from hvb import field, emit


class Rejected(ValueError):
    def __init__(self, diagnostics):
        self.diagnostics = diagnostics
        super().__init__("\n".join(
            f"{d.get('code')} at byte {d.get('start')}: {d['message']}" for d in diagnostics
        ))


@dataclass(frozen=True)
class Call:
    """Call a different target using existing IDs. Omit args to keep the inputs."""
    name: str
    args: tuple | None = None


@dataclass(frozen=True)
class Binary:
    operator: str
    left: int
    right: int


# No && or ||: a graph instruction's operands are already-evaluated bindings,
# so the short-circuiting spelled by 28 and 30 cannot happen. The decoder
# rejects them too. Trace deferred operands with all_of or any_of.
_BINARY = {"+": 13, "-": 14, "*": 15, "/": 16, "%": 17, "==": 19, "!=": 20,
           "<": 21, ">": 22, "<=": 23, ">=": 24, "<<": 25, ">>": 26, "&": 27,
           "|": 29, "^": 85}


def _replacement(span, value):
    key = span["id"]
    op = span["name"]
    if isinstance(value, Call):
        if op not in ("g_call", "g_invoke"):
            raise TypeError("call edits require an existing direct call")
        args = span["inputs"] if value.args is None else value.args
        return instruction(op, key, uint(span["effect"]), field(value.name),
                           uint(len(args)), *map(uint, args))
    if isinstance(value, Binary):
        if op != "g_binary":
            raise TypeError("binary edits require an existing binary operation")
        if value.operator not in _BINARY:
            extra = (" short-circuiting is unavailable on evaluated inputs; build"
                     " deferred operands with all_of or any_of" if value.operator in ("&&", "||") else "")
            raise ValueError(f"unsupported graph operator {value.operator!r}.{extra}")
        return instruction(op, key, bytes([_BINARY[value.operator]]),
                           uint(value.left), uint(value.right))
    if op not in ("g_int", "g_real", "g_bool", "g_text"):
        raise TypeError("scalar edits require a literal")
    replacement, raw = literal(value)
    return instruction(replacement, key, raw)


def _uint(data, offset):
    """Read one operand after the assembler has validated its bounds."""
    result = shift = 0
    while True:
        b = data[offset]
        offset += 1
        result |= (b & 127) << shift
        if b < 128:
            return result, offset
        shift += 7


def _string(data, offset):
    width = 1 if data[offset] == OP["str"] else 4
    start = offset + width + 1
    length = int.from_bytes(data[offset + 1:start], "little")
    return data[start:start + length].decode("utf-8")


def _name(data, offset):
    return _string(data, offset).replace("-", "_")


def _function_name(data, span):
    offset = span["offset"] + 1
    while data[offset] in (0xf4, 0xf7, 0xf8, 0xf9):
        offset += 1
    return _name(data, offset)


def _sdk_root():
    """Use tools beside hive.zip, or the source checkout when developing."""
    archive = getattr(__loader__, "archive", None)
    default = Path(archive).resolve().parent if archive else Path(__file__).resolve().parents[1]
    return Path(os.environ.get("NIL_SDK") or default).expanduser().resolve()


class Source:
    """Immutable file snapshot with a queryable graph and transactional edits."""

    def __init__(self, path, *, compiler=None, assembler=None, includes=()):
        self.path = Path(path).resolve(strict=True)
        if self.path.suffix.lower() != ".hvb":
            raise ValueError("expected a .hvb source")
        sdk = _sdk_root()
        bin_dir = sdk / "build/bin" if (sdk / "build/bin").is_dir() else sdk
        self.compiler = compiler or bin_dir / "nilcompiler"
        self.assembler = assembler or bin_dir / "nilassembler"
        self.includes = tuple(includes)
        self._original = self._data = self.path.read_bytes()
        self._index()

    def __bytes__(self):
        return self._data

    def _index(self):
        # Disassemble the exact snapshot, even if the working file has changed.
        with tempfile.TemporaryDirectory(prefix="hvb-index-") as root:
            path = Path(root) / "snapshot.hvb"
            path.write_bytes(self._data)
            run = subprocess.run([self.assembler, "--hvb-dump", path],
                                 capture_output=True, timeout=30)
        if run.returncode:
            raise ValueError(run.stderr.decode("utf-8", "replace"))
        self._nodes = json.loads(run.stdout)["nodes"]
        self._functions = {}
        self._parameters = {}
        self._region_exits = {}
        self._incoming = {}
        last_effect = {}
        parents = []
        active = []
        for span in self._nodes:
            # Keep each control's direct region exits in wire order. Empty
            # regions still consume an index. A nested control is itself the
            # parent region's effect, not the final instruction of its last arm.
            while parents and parents[-1]["end"] <= span["offset"]:
                parents.pop()
            if span["name"] == "g_region":
                last_effect[span["offset"]] = parents[-1]["effect"]
                self._region_exits.setdefault(parents[-1]["offset"], []).append(None)
            elif "effect" in span and parents[-1]["name"] == "g_region":
                self._region_exits[parents[-2]["offset"]][-1] = span["id"]
            if "id" in span:
                region = parents[-1]["offset"]
                self._incoming[span["offset"]] = last_effect.get(region, 0)
                if "effect" in span:
                    last_effect[region] = span["id"]
            parents.append(span)
            while active and active[-1][0] <= span["offset"]:
                active.pop()
            test = span["name"] == "test_block"
            if test or span["name"] == "function_decl":
                if test:
                    name = "test:" + _string(self._data, span["offset"] + 1)
                else:
                    name = _function_name(self._data, span)
                nodes = {}
                self._functions.setdefault(name, []).append(nodes)
                self._parameters[name] = []
                active.append((span["end"], name, nodes, span["depth"]))
            elif (span["name"] == "param" and active
                  and span["depth"] == active[-1][3] + 1):
                self._parameters[active[-1][1]].append(_name(self._data, span["offset"] + 1))
            if "id" in span:
                span["function"] = active[-1][1]
                active[-1][2][span["id"]] = span

    def _graph(self, name):
        found = self._functions.get(name, ())
        if len(found) != 1:
            raise KeyError(f"expected one function named {name!r}, found {len(found)}")
        return found[0]

    def parameters(self, function):
        """Return source names in graph ID order. The first parameter has ID 1."""
        self._graph(function)
        return tuple(self._parameters[function])

    def nodes(self, function):
        """Return one function's ordered records, without dumping its source."""
        return tuple({k: tuple(v) if isinstance(v, list) else v for k, v in record.items()}
                     for record in self._graph(function).values())

    def listing(self, function=None, *, limit=None, skip=0):
        """Page through definitions or one function's slice-style rows.

        Skip counts rows in the snapshot. IDs can be sparse and out of order.
        Only decode operation details for the requested window.
        """
        if limit is not None and (type(limit) is not int or limit < 0):
            raise ValueError("listing limit must be a nonnegative integer")
        if type(skip) is not int or skip < 0:
            raise ValueError("listing skip must be a nonnegative integer")
        if function is None:
            rows = self.functions()
            total = len(rows)
        else:
            records = self._graph(function)
            total = len(records)
        start = min(skip, total)
        end = total if limit is None else min(start + limit, total)
        result = {"total": total, "truncated": end < total}
        if function is None:
            result["functions"] = rows[start:end]
        else:
            result["function"] = function
            result["nodes"] = [self._row(n) for n in islice(records.values(), start, end)]
        return result

    def users(self, function, key):
        """Immediate consumers, including the effect edge."""
        return tuple(n["id"] for n in self.nodes(function)
                     if key in n["inputs"] or n.get("effect") == key)

    def functions(self):
        """Function names and counts. Multiple definitions are never guessed."""
        return [(name, len(records)) for name, groups in self._functions.items()
                for records in groups]

    def node(self, function, key):
        """Inspect one operation. Raw data stays out of diagnostic JSON."""
        n = self._graph(function)[key]
        info = {"id": key, "op": n["name"][2:], "offset": n["offset"],
                "inputs": tuple(n["inputs"]), "users": self.users(function, key)}
        if "effect" in n:
            info["effect"] = n["effect"]
        info.update(self._details(n))
        return info

    def _row(self, n):
        """One node as a slice row: the ID, the operation, then its detail."""
        return [n["id"], n["name"][2:], *self._details(n).values()]

    def _details(self, n):
        """Operation-specific metadata shared by single-node and slice queries."""
        op = n["name"]
        info = {}
        data = self._data
        _, cursor = _uint(data, n["offset"] + 1)
        if "effect" in n:
            _, cursor = _uint(data, cursor)
        if op == "g_int":
            raw, _ = _uint(data, cursor)
            info["value"] = (raw >> 1) ^ -(raw & 1)
        elif op == "g_real":
            info["value"] = struct.unpack_from("<d", data, cursor)[0]
        elif op == "g_bool":
            info["value"] = bool(data[cursor])
        elif op == "g_text":
            info["bytes"], _ = _uint(data, cursor)
        elif op in ("g_binary", "g_unary"):
            operators = {value: name for name, value in _BINARY.items()}
            operators.update({11: "..", 84: "mod", 86: "~", 87: "not",
                              28: "&&", 30: "||"})
            # A reserved or future operator byte should read as itself, not
            # raise out of a query. 28 and 30 are named so an older file that
            # predates their rejection still describes itself.
            info["operator"] = operators.get(data[cursor], data[cursor])
        elif op in ("g_method", "g_do_method", "g_field", "g_set_field", "g_cast"):
            _, cursor = _uint(data, cursor)
            info["target"] = _name(data, cursor)
        elif op in ("g_call", "g_invoke", "g_alloc", "g_get_global", "g_set_global"):
            info["target"] = _name(data, cursor)
        elif op == "g_apply":
            flags = data[cursor]
            cursor += 1
            if flags & 2:  # Receiver precedes the method name.
                _, cursor = _uint(data, cursor)
            info["target"] = _name(data, cursor)
        elif op in ("g_struct", "g_asm", "g_owned", "g_typed_array"):
            info["target"] = _string(data, cursor)
        elif op == "g_live":
            info["target"] = ("point", "version", "is_enabled", "run")[data[cursor]]
        elif op == "g_handler":
            info["type"] = _string(data, cursor)
        return info

    def _diff_index(self):
        """Split each instruction around child regions, preserving its own operands."""
        for name in self._functions:
            self._graph(name)  # A stable ID only identifies a node in one definition.
        data = memoryview(self._data)
        outside, cursor = [], 0
        parents, regions, locations, order = [], {}, {}, {}
        for record in self._nodes:
            while parents and parents[-1]["end"] <= record["offset"]:
                parents.pop()
            if record["name"] == "graph":
                outside.append(data[cursor:record["offset"]])
                cursor = record["end"]
            elif record["name"] == "g_region":
                # Empty arms still have an ordinal. Some instructions have
                # metadata between regions, so retain every gap separately.
                parent = parents[-1]
                arms = regions.setdefault(parent["offset"], [])
                locations[record["offset"]] = (parent["id"], len(arms))
                arms.append(record)
            if "id" in record:
                scope = locations.get(parents[-1]["offset"])
                locations[record["offset"]] = scope
                order.setdefault((record["function"], scope), []).append(record["id"])
            parents.append(record)
        outside.append(data[cursor:])

        def own(record):
            start = record["offset"]
            parts = []
            for arm in regions.get(start, ()):
                parts.append(data[start:arm["offset"]])
                start = arm["end"]
            parts.append(data[start:record["end"]])
            return locations[record["offset"]], parts

        nodes = {(n["function"], n["id"]): (n, own(n)) for n in self._nodes if "id" in n}
        return nodes, order, outside

    def _diff_node(self, entry):
        if entry is None:
            return None
        n, (region, _) = entry
        op = n["name"][2:]
        result = {"op": op, "inputs": tuple(n["inputs"][:16])}
        if len(n["inputs"]) > 16:
            result["input_count"] = len(n["inputs"])
        if "effect" in n:
            result["effect"] = n["effect"]
        if region is not None:
            result["region"] = region
        # Keep raw strings, assembly and opaque payloads out of the report.
        if op in ("int", "real", "bool", "text", "binary", "unary", "live",
                  "call", "apply", "invoke", "method", "do_method", "get_global", "set_global"):
            result.update(self._details(n))
        return result

    def diff(self, other, *, limit=32):
        """Compare two indexed snapshots by function and ID without compiling or saving."""
        if not isinstance(other, Source):
            raise TypeError("compare with another Hivemind Source")
        if type(limit) is not int or limit < 1:
            raise ValueError("diff limit must be a positive integer")
        left, old_order, old_outer = self._diff_index()
        right, new_order, new_outer = other._diff_index()
        changes, total = [], 0
        for name, key in sorted(left.keys() | right.keys()):
            old, new = left.get((name, key)), right.get((name, key))
            if old and new and old[1] == new[1]:
                continue
            total += 1
            if len(changes) < limit:
                before, after = self._diff_node(old), other._diff_node(new)
                item = {"function": name, "id": key, "before": before, "after": after}
                if before == after:
                    item["payload_changed"] = True
                changes.append(item)

        # Pure reordering changes bytes without changing any instruction.
        # Insertion/removal alone does not reorder the surviving siblings.
        reordered = False
        for scope in old_order.keys() & new_order.keys():
            a, b = old_order[scope], new_order[scope]
            if a != b:
                shared = set(a).intersection(b)
                if [i for i in a if i in shared] != [i for i in b if i in shared]:
                    reordered = True
                    break
        return {"changed": self._data != other._data, "total": total,
                "truncated": total > len(changes), "changes": changes,
                "outside_graph": old_outer != new_outer, "reordered": reordered}

    def slice(self, function, key, direction="up", *, effects=False, limit=32):
        """Breadth-first dependencies (up) or users (down), capped at limit
        nodes and limit edges. Edges are [producer, consumer, slot] in either
        direction. Only integer slots are editable. 'y0' and 'y1' link true
        and false yields to a choice. With effects, 'e' is the predecessor
        and 'rN' is region N's final direct effect, numbered from zero in wire
        order. Nodes are [id, op, optional detail], where detail is a literal,
        text byte count, operator, target or handler type.
        """
        if direction not in ("up", "down"):
            raise ValueError("slice direction must be up or down")
        if type(limit) is not int or limit <= 0:
            raise ValueError("slice limit must be a positive integer")
        graph = self._graph(function)
        if type(key) is not int or (key not in graph and
                                    (not graph or not 0 < key <= len(self._parameters[function]))):
            raise KeyError(f"unknown node {key!r} in {function}")

        def inputs(n):
            for slot, producer in enumerate(n["inputs"]):
                yield [producer, n["id"], slot]
            choice = n["name"] == "g_choose"
            if choice or effects:
                for i, last in enumerate(self._region_exits.get(n["offset"], ())):
                    if last is not None:
                        yield [last, n["id"], f"y{i}" if choice else f"r{i}"]
            if effects and n.get("effect"):
                yield [n["effect"], n["id"], "e"]

        users = {}
        if direction == "down":
            for n in graph.values():
                for edge in inputs(n):
                    outgoing = users.setdefault(edge[0], [])
                    if len(outgoing) <= limit:  # One extra signals truncation.
                        outgoing.append(edge)

        def describe(node_id):
            n = graph.get(node_id)
            if n is None:  # Graph parameters have implicit IDs starting at 1.
                return [node_id, "param"]
            return self._row(n)

        nodes, edges = [describe(key)], []
        result = dict(function=function, root=key, direction=direction, effects=effects,
                      nodes=nodes, edges=edges, truncated=False)
        seen = {key}
        # Appending newly discovered nodes to the result also queues them.
        for current, *_ in nodes:
            if direction == "down":
                adjacent = users.get(current, ())
            elif current in graph:
                adjacent = inputs(graph[current])
            else:
                continue
            for edge in adjacent:
                other = edge[1] if direction == "down" else edge[0]
                if len(edges) == limit or (other not in seen and len(nodes) == limit):
                    result["truncated"] = True
                    return result
                edges.append(edge)
                if other not in seen:
                    seen.add(other)
                    nodes.append(describe(other))
        return result

    def locate(self, offset):
        """Resolve a zero-based byte offset to the innermost graph instruction."""
        if type(offset) is not int or not 0 <= offset < len(self._data):
            raise ValueError("expected a byte offset in the source")
        for n in reversed(self._nodes):
            if "id" in n and n["offset"] <= offset < n["end"]:
                return {"function": n["function"], "node": n["id"], "offset": n["offset"]}
        return None

    def check(self):
        args = [self.compiler, "--analyze", "--source-stdin"]
        for include in self.includes:
            args.extend(("-I", include))
        result = subprocess.run([*args, self.path], input=self._data,
                                capture_output=True, timeout=90)
        if result.returncode not in (0, 1) or not result.stdout:
            raise RuntimeError(result.stderr.decode("utf-8", "replace"))
        report = json.loads(result.stdout)
        for diagnostic in report["diagnostics"]:
            offset = diagnostic.get("start")
            if offset is None or diagnostic["path"] != str(self.path):
                continue
            if 0 <= offset < len(self._data):
                match = self.locate(offset)
                if match:
                    diagnostic.update(function=match["function"], node=match["node"])
        if result.returncode or not report["success"]:
            raise Rejected(report["diagnostics"])
        return report

    def with_state(self, *slots):
        """Add module state in memory. Chain splice() before a single save or apply.

        A module header and its imports stay first. The existing graph payloads
        keep their IDs, including probes on the return that will use the state.
        """
        if not slots or not all(isinstance(slot, state) for slot in slots):
            raise TypeError("expected one or more state declarations")
        if len({slot.name for slot in slots}) != len(slots):
            raise ValueError("duplicate state name")
        declarations = [n for n in self._nodes if n["depth"] == 0]
        headers = [n for n in declarations if n["name"] == "module_decl"]
        if len(headers) > 1 or (headers and headers[0] != declarations[0]):
            raise ValueError("state edits require a single module")
        pos = next((n["offset"] for n in declarations
                    if n["name"] not in ("module_decl", "import_decl", "namespace_alias")),
                   len(self._data))
        return self._apply([(pos, pos, b"".join(map(bytes, slots)))])

    def edit(self, function, changes):
        """Replace literals, operators or calls by ID, then validate the group."""
        graph = self._graph(function)
        edits = []
        for key, value in changes.items():
            if type(key) is not int or key not in graph:
                raise KeyError(f"unknown node {key!r} in {function}")
            span = graph[key]
            edits.append((span["offset"], span["end"], _replacement(span, value)))
        return self._apply(edits)

    def _slot(self, function, key, slot):
        graph = self._graph(function)
        if type(key) is not int or key not in graph:
            raise KeyError(f"unknown node {key!r} in {function}")
        span = graph[key]
        if type(slot) is not int or not 0 <= slot < len(span["inputs"]):
            raise ValueError(f"node {key} has no input slot {slot!r}")
        offsets = span.get("input_offsets")
        if not offsets or len(offsets) != len(span["inputs"]):
            raise RuntimeError("rewiring needs a nilassembler with graph input offsets")
        start = offsets[slot]
        if not span["offset"] < start < span["end"]:
            raise RuntimeError("input offset outside instruction")
        old, end = _uint(self._data, start)
        if old != span["inputs"][slot] or end > span["end"]:
            raise RuntimeError("input offset does not match the graph operand")
        return span, start, end, old

    def rewire(self, function, key, slot, target):
        """Replace just one zero-based data reference, preserving its instruction."""
        _, start, end, _ = self._slot(function, key, slot)
        if type(target) is not int or not 0 < target < 1 << 32:
            raise ValueError("target must be a nonzero u32 graph ID")
        # Re-read the entire candidate for scope, region and cell checks, then
        # have the compiler check types. Targets can include implicit parameters.
        return self._apply([(start, end, uint(target))])

    def splice(self, function, key, slot, build, *also):
        """Insert a computation on one input, preserving all previous IDs.

        The trusted callback receives the original producer followed by any
        extra producer IDs as symbolic values. Emitted effects execute just
        before the consumer in its own region. Compiler checks follow tracing.
        """
        span, start, end, old = self._slot(function, key, slot)
        graph = self._graph(function)
        arity = len(self._parameters[function])
        for extra in also:
            if type(extra) is not int or (extra not in graph and not 0 < extra <= arity):
                raise KeyError(f"unknown node {extra!r} in {function}")
        pos = span["offset"]
        previous = self._incoming[pos]
        code, target, last = _fragment(max(max(graph), arity) + 1, previous,
                                       build, (old, *also))
        edits = [(pos, pos, code), (start, end, target)]
        if last != previous:
            # The next direct effect receives the new tail. When that
            # instruction owns regions, their first effects inherit the
            # same incoming edge recursively, even through empty arms.
            boundary = None
            for item in self._nodes:
                if item["offset"] < pos:
                    continue
                if boundary is None:
                    if item["depth"] < span["depth"]:
                        break
                    if "effect" not in item:
                        continue
                    boundary = item["end"]
                if item["offset"] >= boundary:
                    break
                if item.get("effect") == previous:
                    _, begin = _uint(self._data, item["offset"] + 1)
                    encoded, finish = _uint(self._data, begin)
                    if encoded != previous:
                        raise RuntimeError("effect does not match the graph record")
                    edits.append((begin, finish, uint(last)))
        return self._apply(edits)

    def replace_operand(self, function, index, value):
        """Legacy tree helper for a function with exactly one binary expression."""
        self._graph(function)  # Reject ambiguous names.
        owner = next(n for n in self._nodes if n["name"] == "function_decl"
                     and _function_name(self._data, n) == function)
        ops = [n for n in self._nodes if n["name"] == "binary"
               and owner["offset"] < n["offset"] < owner["end"]]
        if len(ops) != 1 or index not in (0, 1):
            raise ValueError("expected one binary expression and operand 0 or 1")
        op = ops[0]
        children = [n for n in self._nodes if n["depth"] == op["depth"] + 1
                    and op["offset"] < n["offset"] < op["end"]]
        item = children[index]
        return self._apply([(item["offset"], item["end"], emit(value))])

    def _apply(self, edits):
        parts = []
        cursor = 0
        for start, end, replacement in sorted(edits):
            if start < cursor:
                raise ValueError("overlapping node edits")
            parts.extend((self._data[cursor:start], replacement))
            cursor = end
        parts.append(self._data[cursor:])
        candidate = object.__new__(Source)
        candidate.__dict__.update(self.__dict__)
        candidate._data = b"".join(parts)
        candidate._index()
        candidate.check()
        return candidate

    def save(self, output=None):
        """Publish in place with stale-source detection, or create a new file."""
        target = self.path if output is None else Path(output).absolute()
        if target.suffix.lower() != ".hvb":
            raise ValueError("expected .hvb output")
        if target.parent.resolve() != self.path.parent:
            raise ValueError("save beside the source to preserve import resolution")
        self.check()
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temp = Path(stream.name)
            try:
                stream.write(self._data)
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                stream.close()
                temp.unlink(missing_ok=True)
                raise
        try:
            if target == self.path:
                if self.path.is_symlink() or self.path.read_bytes() != self._original:
                    raise RuntimeError("source changed since inspection")
                temp.chmod(stat.S_IMODE(self.path.stat().st_mode))
                os.replace(temp, target)
            else:
                os.link(temp, target)  # exclusive publication, never overwrite
        finally:
            temp.unlink(missing_ok=True)
        return target
