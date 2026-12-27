@pragma once
module nil.std.nilmarkup

import nil.std.core
import nil.std.text
import nil.std.nildata
import nil.std.io

# NILMarkup: a document notation that is read, never run. NIL-0037.
#
# THE GUARANTEE, and the reason this module is shaped the way it is:
# nothing here executes anything. There is no execution path to reach --
# not a disabled one, not a flagged one, not one behind a capability. A
# `run` block DECLARES code; parsing and rendering it only ever move its
# text around. NILData's promise that loading a document never evaluates,
# expands or interpolates therefore extends to documents unbroken, and it
# holds by construction rather than by care.
#
# What that buys is the feature NIL-0037 calls the point of the whole
# thing: a `result` records the hash of the source it came from, so a
# recorded output rots VISIBLY. check_results compares each result's `of`
# against the current source and says so. Hand-pasted output rots in
# silence; this does not.
#
# ONE VALUE MODEL. A named block's body is NILData fields, parsed by
# nil.std.nildata, not by a second grammar invented here.
#
# The language a `run` block declares is NOT checked here. NIL-0037 makes
# the executable set closed -- NIL and Python to begin with -- and puts
# that set on the executor, which does not exist. This reader records
# whatever a block declares.
#
# One deviation from the record, measured rather than assumed. NIL-0037
# says literal text "uses the `begin text` form already in the language".
# That form is Matrix's; NILData does not have it, and refuses it:
#
#     nildata 1
#     object
#       source begin text
#     print("hello")
#       end text
#     end object
#
#   -> REFUSED: expected 'is' followed by a value at line 4
#
# while the quoted spelling of the same value loads and round-trips. So
# this reader lifts `begin text` spans itself and re-encodes each as a
# quoted NILData string before handing the body to `loads`. NILData stays
# the only value model and the only escaping implementation for values;
# nilmarkup handles only the literal-block SPELLING that NILData lacks.
# Whether NILData should gain the form instead is a question for the
# record, and is noted there.

# The dialect this implementation reads. A document states its own, and a
# document that states another is refused rather than guessed at.
pub const DIALECT: i64 = 1

# A block's kind. Prose is everything between named blocks.
pub const KIND_PROSE: text = "prose"
pub const KIND_FIGURE: text = "figure"
pub const KIND_RUN: text = "run"
pub const KIND_RESULT: text = "result"

pub struct block
    pub kind: text
    # A `run` block's language, or a `result` block's id. "" otherwise.
    pub name: text
    # Prose text for a prose block; "" for a named one.
    pub prose: text
    # The named block's fields, as NILData parsed them.
    pub fields: Value
    pub has_fields: bool
    # The 1-based line the block opened on.
    pub line: i64
end struct

pub struct document
    pub ok: bool
    pub problem: text
    # The line the problem was found on, or 0.
    pub problem_line: i64
    pub dialect: i64
    pub blocks: array<block>
end struct

fn empty_value() -> Value
    return Value { encoded: "" }
end fn

fn fail(why: text, line: i64) -> document
    let empty: array<block> = []
    return document { ok: false, problem: why, problem_line: line,
        dialect: 0, blocks: empty }
end fn

# The first whitespace-delimited word of a line, from an offset.
fn word_at(line: text, start: i64) -> text
    let mut index = start
    let total = length(line)
    let mut out = ""
    while index < total
        let code = byte_at(line, index)
        if code == 32 || code == 9 then
            return out
        end if
        out = out + from_byte(code)
        index = index + 1
    end while
    return out
end fn

fn is_indented(line: text) -> bool
    if length(line) == 0 then
        return false
    end if
    let code = byte_at(line, 0)
    return code == 32 || code == 9
end fn

# A NILData string literal, JSON escapes, quotes included. NILData rejects
# a literal newline inside quotes, so a lifted text block's newlines have
# to become \n here or the document it is folded into will not load.
fn quoted(s: text) -> Result<text, text>
    let quote = from_byte(34)
    let slash = from_byte(92)
    let mut out = quote
    let mut index: i64 = 0
    let total = length(s)
    while index < total
        let code = byte_at(s, index)
        if code == 34 then
            out = out + slash + quote
        else
            if code == 92 then
                out = out + slash + slash
            else
                if code == 10 then
                    out = out + slash + "n"
                else
                    if code == 13 then
                        out = out + slash + "r"
                    else
                        if code == 9 then
                            out = out + slash + "t"
                        else
                            if code < 32 then
                                # Deliberately refused rather than encoded.
                                # A control byte in a document's literal text
                                # is far more likely to be a mistake than an
                                # intention, and silently encoding it would
                                # hide it.
                                return Result.Error("literal text holds a control byte this reader will not encode")
                            else
                                out = out + from_byte(code)
                            end if
                        end if
                    end if
                end if
            end if
        end if
        index = index + 1
    end while
    return Result.Ok(out + quote)
end fn

# The dialect this implementation reads. A `pub const` does not cross into
# Matrix; a function does, so callers in either language get at it the
# same way.
pub fn dialect() -> i64
    return DIALECT
end fn

fn nl() -> text
    return from_byte(10)
end fn

# Whether a line at column 0 opens SOME block: its first word has a
# matching `end <word>` at column 0 later in the document.
#
# This is how an unknown block is told from prose, and it has to be
# decided by the document rather than by a list of known kinds. A header
# this dialect does not know is NOT prose: rendering it as paragraphs
# would silently turn structure into text, and the author would get a
# plausible-looking document with their block spelled out inside it. But
# a paragraph that happens to begin with a lone word is not a block
# either, and nothing distinguishes the two except whether the document
# closes it.
fn opens_a_block(lines: array<text>, at: i64) -> text
    let first = word_at(trim(lines[at]), 0)
    if length(first) == 0 then
        return ""
    end if
    let closer = "end " + first
    let mut scan = at + 1
    while scan < lines.len()
        if not is_indented(lines[scan]) && trim(lines[scan]) == closer then
            return first
        end if
        scan = scan + 1
    end while
    return ""
end fn

# True when the line after `at` is indented, which is what a block's field
# body looks like. Used as evidence that a header was MEANT as a block.
fn fields_follow(lines: array<text>, at: i64) -> bool
    let next = at + 1
    if next >= lines.len() then
        return false
    end if
    if length(trim(lines[next])) == 0 then
        return false
    end if
    return is_indented(lines[next])
end fn

# Which named block a header opens, or "" when it opens none.
fn block_kind_of(header: text) -> text
    let first = word_at(header, 0)
    if first == KIND_FIGURE then
        return KIND_FIGURE
    end if
    if first == KIND_RUN then
        return KIND_RUN
    end if
    if first == KIND_RESULT then
        return KIND_RESULT
    end if
    return ""
end fn

# A header's own argument: `run python` gives "python", and
# `result "area-table"` gives area-table with its quotes removed.
fn header_name(header: text, kind: text) -> text
    let after = length(kind)
    let rest = trim(substring(header, after, length(header) - after))
    if length(rest) >= 2 && byte_at(rest, 0) == 34 && byte_at(rest, length(rest) - 1) == 34 then
        return substring(rest, 1, length(rest) - 2)
    end if
    return rest
end fn

# Fold a named block's body into a NILData document.
#
# `begin text` spans are lifted here and re-encoded as quoted strings,
# because NILData has no such form -- see the note at the top of this
# module. Everything else passes through untouched, so NILData's own
# parser reports NILData's own errors against the author's own spelling.
fn fold_body(lines: array<text>, opened_at: i64) -> Result<text, text>
    let mut out = "nildata 1" + nl() + "object" + nl()
    let mut index: i64 = 0
    while index < lines.len()
        let line = lines[index]
        let tidy = trim(line)
        if nil::std::io::ends_with(tidy, " begin text") then
            let field = trim(substring(tidy, 0, length(tidy) - 11))
            if length(field) == 0 then
                return Result.Error("a 'begin text' block has no field name")
            end if
            # Collect verbatim until a line that is exactly 'end text'. The
            # content is NOT de-indented: a literal is literal, and guessing
            # how much of its leading space is decoration would change code
            # and output, which is the one thing a literal must not do.
            let mut literal = ""
            let mut first = true
            let mut cursor = index + 1
            let mut closed = false
            while cursor < lines.len() && not closed
                if trim(lines[cursor]) == "end text" then
                    closed = true
                else
                    if not first then
                        literal = literal + nl()
                    end if
                    literal = literal + lines[cursor]
                    first = false
                    cursor = cursor + 1
                end if
            end while
            if not closed then
                return Result.Error("a 'begin text' block for '" + field + "' is never closed by 'end text'")
            end if
            let encoded = quoted(literal)
            if encoded.is_error() then
                return Result.Error(encoded.unwrap_error())
            end if
            out = out + "  " + field + " is " + encoded.unwrap() + nl()
            index = cursor + 1
        else
            out = out + line + nl()
            index = index + 1
        end if
    end while
    return Result.Ok(out + "end object" + nl())
end fn

# The document's lines, as a plain array.
#
# split_lines answers a `vec`, whose accessors are Option-returning and
# whose length is i32; this reader looks ahead (to find a literal's
# closing line) and counts in i64, so it builds its own array and keeps
# one integer width throughout.
fn to_lines(source: text) -> array<text>
    let mut out: array<text> = []
    let newline = nl()
    let total = length(source)
    let mut position: i64 = 0
    let mut going = true
    while going
        let cut = index_of_from(source, newline, position)
        if cut < 0 then
            out.push(substring(source, position, total - position))
            going = false
        else
            out.push(substring(source, position, cut - position))
            position = cut + 1
        end if
    end while
    return out
end fn

fn prose_block(body: text, line: i64) -> block
    return block { kind: KIND_PROSE, name: "", prose: body,
        fields: empty_value(), has_fields: false, line: line }
end fn

# Read a document.
#
# Nothing is executed. This function reads text and produces values; there
# is no path from here to running anything, which is the guarantee rather
# than a policy about it.
pub fn parse(source: text) -> document
    let lines = to_lines(source)
    let mut blocks: array<block> = []

    # The version line comes first, as NILData's does. A document that
    # states another dialect is refused, not read with this one's rules
    # and hoped for.
    let mut cursor: i64 = 0
    while cursor < lines.len() && length(trim(lines[cursor])) == 0
        cursor = cursor + 1
    end while
    if cursor >= lines.len() then
        return fail("the document is empty; it must begin with a 'nilmarkup <dialect>' line", 0)
    end if
    let version_line = trim(lines[cursor])
    if not starts_with(version_line, "nilmarkup ") then
        return fail("the document must begin with a 'nilmarkup <dialect>' line, not '" + version_line + "'", cursor + 1)
    end if
    let stated = trim(substring(version_line, 10, length(version_line) - 10))
    match Convert.try_to_i64(stated)
        Result.Error(why) -> return fail("'" + stated + "' is not a dialect number", cursor + 1)
        Result.Ok(found) ->
            if found != DIALECT then
                return fail("this reader reads nilmarkup " + int_to_string_i64(DIALECT)
                    + "; the document states " + int_to_string_i64(found), cursor + 1)
            end if
    end match
    cursor = cursor + 1

    let mut prose = ""
    let mut prose_line: i64 = cursor + 1
    while cursor < lines.len()
        let line = lines[cursor]
        # `let` inside the branch would shadow, not assign, and every line
        # would read as prose.
        let mut kind = ""
        if not is_indented(line) then
            kind = block_kind_of(trim(line))
            if length(kind) > 0 then
                # A KNOWN block word at column 0 is not enough. Prose wraps,
                # and a wrapped line whose first word happens to be `run` or
                # `figure` was being captured as a block -- so where a
                # paragraph broke decided whether the document parsed. That is
                # a real page: "a small probe\nrun against the real thing"
                # in this repository's own experiments page.
                #
                # So a known word opens a block on the same terms as an
                # unknown one -- the document closes it by name -- or when
                # indented fields follow it, which is evidence the author
                # meant a block and lets an UNCLOSED one still be reported
                # rather than silently becoming prose. Without that second
                # arm, a typo'd closer would turn structure into text with no
                # complaint, which is the failure this reader exists to
                # refuse.
                if length(opens_a_block(lines, cursor)) == 0 && not fields_follow(lines, cursor) then
                    kind = ""
                end if
            end if
            if length(kind) == 0 then
                let opened = opens_a_block(lines, cursor)
                if length(opened) > 0 then
                    return fail("'" + opened + "' is not a block this dialect knows"
                        + "; nilmarkup " + int_to_string_i64(DIALECT)
                        + " has figure, run and result", cursor + 1)
                end if
            end if
        end if
        if length(kind) == 0 then
            if length(prose) > 0 then
                prose = prose + nl()
            end if
            prose = prose + line
            cursor = cursor + 1
        else
            if length(trim(prose)) > 0 then
                blocks.push(prose_block(prose, prose_line))
            end if
            prose = ""

            let opened_at = cursor + 1
            let header = trim(line)
            let name = header_name(header, kind)
            let closer = "end " + kind
            let mut body: array<text> = []
            let mut closed = false
            cursor = cursor + 1
            while cursor < lines.len() && not closed
                if not is_indented(lines[cursor]) && trim(lines[cursor]) == closer then
                    closed = true
                else
                    body.push(lines[cursor])
                end if
                cursor = cursor + 1
            end while
            if not closed then
                return fail("the " + kind + " block opened here is never closed by '" + closer + "'", opened_at)
            end if
            let folded = fold_body(body, opened_at)
            if folded.is_error() then
                return fail(kind + " block: " + folded.unwrap_error(), opened_at)
            end if
            match loads(folded.unwrap())
                Result.Error(why) ->
                    # NILData counts lines in the document this reader folded
                    # the body into, not in the author's file, so say so
                    # rather than letting a number look like a line they can
                    # go to.
                    return fail(kind + " block: its fields are not NILData ("
                        + why + ", counted within the block)", opened_at)
                Result.Ok(fields) ->
                    blocks.push(block { kind: kind, name: name, prose: "",
                        fields: fields, has_fields: true, line: opened_at })
            end match
            prose_line = cursor + 1
        end if
    end while
    if length(trim(prose)) > 0 then
        blocks.push(prose_block(prose, prose_line))
    end if

    return document { ok: true, problem: "", problem_line: 0,
        dialect: DIALECT, blocks: blocks }
end fn

# ------------------------------------------------------------------
# Reading a block's fields
# ------------------------------------------------------------------

# A named block's field as text, or "" when it is absent or not text.
pub fn field_text(b: block, key: text) -> text
    if not b.has_fields then
        return ""
    end if
    match object_get(b.fields, key)
        Result.Error(why) -> return ""
        Result.Ok(found) ->
            match found
                Option.None -> return ""
                Option.Some(inner) ->
                    match text_value(inner)
                        Result.Error(why) -> return ""
                        Result.Ok(t) -> return t
                    end match
            end match
    end match
end fn

pub fn field_number(b: block, key: text) -> i64
    if not b.has_fields then
        return 0
    end if
    match object_get(b.fields, key)
        Result.Error(why) -> return 0
        Result.Ok(found) ->
            match found
                Option.None -> return 0
                Option.Some(inner) ->
                    match as_i64(inner)
                        Result.Error(why) -> return 0
                        Result.Ok(n) -> return n
                    end match
            end match
    end match
end fn

# ------------------------------------------------------------------
# Staleness: the reason the notation exists
# ------------------------------------------------------------------

# The digest a `result` must carry to be current: sha256 of the exact
# source text of the run block it came from, spelled the way the record
# writes it.
pub fn source_digest(source: text) -> Result<text, text>
    match sha256_hex(to_bytes(source))
        Result.Error(why) -> return Result.Error(why)
        Result.Ok(hex) -> return Result.Ok("sha256:" + hex)
    end match
end fn

pub const RESULT_CURRENT: text = "current"
pub const RESULT_STALE: text = "stale"
pub const RESULT_MISSING: text = "no-result"
pub const RESULT_ORPHAN: text = "orphan-result"
pub const RESULT_UNDIGESTED: text = "no-digest"

pub struct result_state
    # The run block's id, or the result's id for an orphan.
    pub id: text
    pub state: text
    # What the result says it came from, and what the run block hashes to
    # now. Both are reported, because "stale" with no digests is a verdict
    # a reader cannot check.
    pub recorded: text
    pub current: text
    pub line: i64
end struct

# Pair every run block with its result and say whether that result still
# describes the source.
#
# This is the whole point of NIL-0037, and it is why nothing here
# executes: a recorded result that no longer matches its source is
# reported as stale, so output rots VISIBLY. Hand-pasted output rots in
# silence. Detecting that is worth more than running the code would be.
pub fn check_results(doc: document) -> array<result_state>
    let mut states: array<result_state> = []
    let mut index: i64 = 0
    while index < doc.blocks.len()
        let b = doc.blocks[index]
        if b.kind == KIND_RUN then
            let id = field_text(b, "id")
            let source = field_text(b, "source")
            let digest = source_digest(source)
            let mut current = ""
            if digest.is_error() then
                current = ""
            else
                current = digest.unwrap()
            end if

            # Find the result that claims this id.
            let mut recorded = ""
            let mut seen = false
            let mut scan: i64 = 0
            while scan < doc.blocks.len()
                let other = doc.blocks[scan]
                if other.kind == KIND_RESULT && other.name == id then
                    seen = true
                    recorded = field_text(other, "of")
                end if
                scan = scan + 1
            end while

            let mut state = RESULT_MISSING
            if seen then
                # An `of` that is not a digest at all is NOT stale. Stale
                # means the output was produced from some source and that
                # source has since changed; a placeholder means it was never
                # produced. Calling the second one stale tells a reader to go
                # looking for a change that never happened. The first real
                # document written in this notation used `of is "unrecorded"`
                # to mean exactly that, which is how this distinction was
                # found.
                if not starts_with(recorded, "sha256:") then
                    state = RESULT_UNDIGESTED
                else
                    if recorded == current then
                        state = RESULT_CURRENT
                    else
                        state = RESULT_STALE
                    end if
                end if
            end if
            states.push(result_state { id: id, state: state,
                recorded: recorded, current: current, line: b.line })
        end if
        index = index + 1
    end while

    # A result whose run block is gone is not silently dropped. It is the
    # same failure as a stale one -- output in the document that nothing
    # in the document produces.
    let mut r: i64 = 0
    while r < doc.blocks.len()
        let b = doc.blocks[r]
        if b.kind == KIND_RESULT then
            let mut paired = false
            let mut scan: i64 = 0
            while scan < doc.blocks.len()
                let other = doc.blocks[scan]
                if other.kind == KIND_RUN && field_text(other, "id") == b.name then
                    paired = true
                end if
                scan = scan + 1
            end while
            if not paired then
                states.push(result_state { id: b.name, state: RESULT_ORPHAN,
                    recorded: field_text(b, "of"), current: "", line: b.line })
            end if
        end if
        r = r + 1
    end while
    return states
end fn

# ------------------------------------------------------------------
# Rendering to text
# ------------------------------------------------------------------

fn indent_lines(body: text, prefix: text) -> text
    let lines = to_lines(body)
    let mut out = ""
    let mut index: i64 = 0
    while index < lines.len()
        out = out + prefix + lines[index] + nl()
        index = index + 1
    end while
    return out
end fn

# Render a document as text.
#
# RENDERING NEVER EXECUTES. A `run` block is shown as declared source and
# is labelled as not run, so nobody reads a rendering and believes the
# output beneath it was produced just now. A `result` is shown with its
# standing: current, stale, or unpaired.
pub fn render_text(doc: document) -> text
    if not doc.ok then
        return "nilmarkup: " + doc.problem + nl()
    end if
    let states = check_results(doc)
    let mut out = ""
    let mut index: i64 = 0
    while index < doc.blocks.len()
        let b = doc.blocks[index]
        if b.kind == KIND_PROSE then
            out = out + b.prose + nl()
        end if
        if b.kind == KIND_FIGURE then
            let caption = field_text(b, "caption")
            let source = field_text(b, "source")
            let alt = field_text(b, "alt")
            out = out + nl() + "[figure] " + caption + nl()
            out = out + "         source: " + source + nl()
            if length(alt) > 0 then
                out = out + "         alt: " + alt + nl()
            end if
            out = out + nl()
        end if
        if b.kind == KIND_RUN then
            let id = field_text(b, "id")
            out = out + nl() + "[" + b.name + ", declared and NOT run"
            if length(id) > 0 then
                out = out + ", id " + id
            end if
            out = out + "]" + nl()
            out = out + indent_lines(field_text(b, "source"), "    ")
        end if
        if b.kind == KIND_RESULT then
            let mut standing = "unchecked"
            let mut scan: i64 = 0
            while scan < states.len()
                if states[scan].id == b.name then
                    standing = states[scan].state
                end if
                scan = scan + 1
            end while
            out = out + nl() + "[recorded output for " + b.name
            out = out + ", " + standing + "]" + nl()
            out = out + indent_lines(field_text(b, "output"), "    ")
            out = out + nl()
        end if
        index = index + 1
    end while
    return out
end fn
