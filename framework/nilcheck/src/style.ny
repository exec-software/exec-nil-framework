@pragma once
# Formatting rules, and the cleanup that fixes them.
#
# Every rule here is mechanical: it is about bytes, not about meaning. That is
# the line this module will not cross. A rule that cannot be fixed without
# understanding the code belongs in an analyzer that parses, not in a formatter
# that rewrites, and putting one here would make `--fix` something a person has
# to review rather than something they can trust.
#
# Each rule therefore comes in two halves that must agree: a check that reports
# where the defect is, and a fix that removes it. If a fix leaves a file that
# still fails its own check, the fix is wrong -- which is a property worth
# testing, and `nilcheck self-test` does.

module nilcheck.style

import nil.std.core
import nil.std.collections
import nil.std.text
import nilcheck.findings


# The UTF-8 byte-order mark, written as the three bytes it is. Ny has no
# \u{...} escape, and byte_at and from_byte are interpreter-only, so a
# literal is the only spelling that works on both routes.
const byte_order_mark: text = "﻿"


# A formatting profile: the knobs a project sets.
#
# A record rather than loose parameters, because every one of these is read
# from a NILData profile and a caller should pass the profile rather than
# unpack it.
pub struct StyleProfile
    indent_width: i32
    max_line_length: i32
    allow_tab_indent: bool
    require_final_newline: bool
    allow_trailing_whitespace: bool
    allow_carriage_return: bool
end struct

# The house defaults, which are the Anomalous and NIL conventions: four-space
# indentation, no tabs, LF only, a final newline, no trailing whitespace. The
# line length is a suggestion rather than an error; see severity_for below.
pub fn house_profile() -> StyleProfile
    return StyleProfile {
        indent_width: 4,
        max_line_length: 100,
        allow_tab_indent: false,
        require_final_newline: true,
        allow_trailing_whitespace: false,
        allow_carriage_return: false
    }
end fn


# --- Checking ----------------------------------------------------------------

# A tab inside a line's leading whitespace.
#
# Returns the one-based column, or 0 when there is none. Leading whitespace
# only: a tab used for alignment inside a line is a different argument, and a
# formatter that reflowed those would change what aligned code looks like.
fn leading_tab_column(line: text) -> i32
    let width = line.len()
    let mut index: i64 = 0
    while index < width
        let ch = substring(line, index, 1)
        if ch == "\t" then
            return (index as i32) + 1
        end if
        if ch != " " then
            return 0
        end if
        index = index + 1
    end while
    return 0
end fn

# Where trailing whitespace begins, one-based, or 0 when there is none.
fn trailing_whitespace_column(line: text) -> i32
    let width = line.len()
    if width == 0 then
        return 0
    end if
    let mut index: i64 = width
    while index > 0
        let ch = substring(line, index - 1, 1)
        if ch != " " and ch != "\t" and ch != "\r" then
            if index == width then
                return 0
            end if
            return (index as i32) + 1
        end if
        index = index - 1
    end while
    # The whole line is whitespace, which still counts from the first column.
    return 1
end fn

# Check one file's text against a profile.
pub fn check_content(path: text, content: text, profile: StyleProfile) -> vec<Finding>
    let mut collected = vec_new<Finding>()

    # A UTF-8 byte-order mark. Checked before anything else, because every other
    # rule would see it as part of the first line's indentation.
    if starts_with(content, byte_order_mark) then
        collected = vec_push(collected, finding_at("style.byte-order-mark",
            Severity.Warning, path, 1, 1,
            "the file begins with a UTF-8 byte-order mark"))
    end if

    let lines = split_lines(content)
    let total = vec_length(lines)
    let mut index: i32 = 0
    while index < total
        match vec_get(lines, index)
            Option.None -> index = index
            Option.Some(line) ->
                let number = index + 1

                if not profile.allow_tab_indent then
                    let tab_at = leading_tab_column(line)
                    if tab_at > 0 then
                        collected = vec_push(collected, finding_at("style.tab-indent",
                            Severity.Warning, path, number, tab_at,
                            "indentation uses a tab; this tree indents with "
                            + Convert.i32_to_text(profile.indent_width) + " spaces"))
                    end if
                end if

                if not profile.allow_trailing_whitespace then
                    let trailing_at = trailing_whitespace_column(line)
                    if trailing_at > 0 then
                        collected = vec_push(collected, finding_at("style.trailing-whitespace",
                            Severity.Suggestion, path, number, trailing_at,
                            "the line ends with whitespace"))
                    end if
                end if

                if not profile.allow_carriage_return then
                    if contains(line, "\r") then
                        collected = vec_push(collected, finding_at("style.carriage-return",
                            Severity.Warning, path, number, 1,
                            "the line ends with CRLF; this tree uses LF"))
                    end if
                end if

                if profile.max_line_length > 0 then
                    let width = line.len() as i32
                    if width > profile.max_line_length then
                        collected = vec_push(collected, finding_at("style.line-length",
                            Severity.Hint, path, number, profile.max_line_length + 1,
                            "the line is " + Convert.i32_to_text(width)
                            + " columns, over the profile's "
                            + Convert.i32_to_text(profile.max_line_length)))
                    end if
                end if
        end match
        index = index + 1
    end while

    if profile.require_final_newline then
        if content.len() > 0 and not ends_with(content, "\n") then
            collected = vec_push(collected, finding_at("style.final-newline",
                Severity.Suggestion, path, total, 1,
                "the file does not end with a newline"))
        end if
    end if

    return collected
end fn


# --- Fixing -------------------------------------------------------------------

# Rewrite one file's text so it satisfies the profile.
#
# Returns the corrected text. Every transform here is byte-level and reversible
# in the sense that matters: none of them changes what the program means. A
# tab inside a string literal is NOT touched, because only leading whitespace
# is rewritten, and a string literal cannot begin a line's indentation.
pub fn fix_content(content: text, profile: StyleProfile) -> text
    let mut working = content

    if starts_with(working, byte_order_mark) then
        # THREE bytes, not one. `substr` and `len` are byte-indexed -- measured,
        # not assumed: a 3-byte mark on "abc" gives len 6, and substr(1, 5) gave
        # back 5 bytes. So stripping one unit left \xBB\xBF at the head of the
        # file, and because the result no longer starts with the WHOLE mark, the
        # corrupted file then PASSED check_content. `--fix` produced a file that
        # was both broken and clean, which is worse than either alone and breaks
        # this module's rule that check and fix agree.
        let mark_bytes = byte_order_mark.len()
        working = working.substr(mark_bytes, working.len() - mark_bytes)
    end if

    if not profile.allow_carriage_return then
        working = replace(working, "\r\n", "\n")
        working = replace(working, "\r", "\n")
    end if

    let lines = split_lines(working)
    let total = vec_length(lines)
    let mut rebuilt = vec_new<text>()
    let mut index: i32 = 0
    while index < total
        match vec_get(lines, index)
            Option.None -> index = index
            Option.Some(line) ->
                let mut current = line
                if not profile.allow_tab_indent then
                    current = expand_leading_tabs(current, profile.indent_width)
                end if
                if not profile.allow_trailing_whitespace then
                    current = trim_end(current)
                end if
                rebuilt = vec_push(rebuilt, current)
        end match
        index = index + 1
    end while

    working = join(rebuilt, "\n")

    if profile.require_final_newline then
        if working.len() > 0 and not ends_with(working, "\n") then
            working = working + "\n"
        end if
    end if

    return working
end fn

# Replace tabs in a line's leading whitespace with the profile's indent width.
#
# Only the leading run: a tab further into the line is left exactly where it is.
fn expand_leading_tabs(line: text, width: i32) -> text
    let total = line.len()
    let mut index: i64 = 0
    let mut indent = ""
    while index < total
        let ch = substring(line, index, 1)
        if ch == "\t" then
            let mut spaces: i32 = 0
            while spaces < width
                indent = indent + " "
                spaces = spaces + 1
            end while
        elseif ch == " " then
            indent = indent + " "
        else
            return indent + substring(line, index, total - index)
        end if
        index = index + 1
    end while
    return indent
end fn
