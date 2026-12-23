@pragma once
# Applying rules to text.
#
# Scanning is per line. A finding then carries a line and a column a person can
# jump to, rather than a byte offset into a file, and a rule that would be
# ambiguous across a line boundary cannot accidentally match across one.
#
# Suppression lives here rather than in each rule. A line carrying
#
#     nilcheck:allow secret.assigned-credential
#
# suppresses exactly that rule on exactly that line, and a bare
#
#     nilcheck:allow
#
# suppresses every rule on it. Suppression is per line and never per file: a
# file-wide switch is how a scanner stops being read, and the broad rules here
# are broad on purpose.

module nilcheck.scan

import nil.std.core
import nil.std.collections
import nil.std.text
import nilcheck.findings
import nilcheck.secrets


# The marker a suppression comment carries. Deliberately not a pattern: it is a
# fixed string, and `contains` says so more plainly than a declaration would.
const suppression_marker: text = "nilcheck:allow"


# A rule paired with the pattern it compiled to.
#
# Compiling once and carrying the result matters: a project scan applies every
# rule to every line, and recompiling per line would dominate the run.
pub struct ArmedRule
    id: text
    severity: text
    message: text
    matcher: Pattern
end struct


# Compile a rule set. A rule whose pattern does not compile is reported as a
# finding against the profile rather than dropped, because a security rule that
# silently did not run is worse than one that failed loudly.
pub fn arm_rules(rules: vec<SecretRule>) -> Result<vec<ArmedRule>, text>
    let mut armed = vec_new<ArmedRule>()
    let total = vec_length(rules)
    let mut index: i32 = 0
    while index < total
        match vec_get(rules, index)
            Option.None -> index = index
            Option.Some(current) ->
                match compile_pattern(current.source)
                    Result.Error(why) ->
                        return Result.Error("rule '" + current.id
                            + "' has an invalid pattern: " + why)
                    Result.Ok(matcher) ->
                        # The SEVERITY NAME is checked here, beside the pattern,
                        # because this is where a bad rule can still be refused.
                        # scan_line_with used to call severity_from_name per line
                        # and `return collected` on None, so a rule whose
                        # severity was misspelled in a profile matched nothing,
                        # reported nothing, and looked exactly like a rule that
                        # found no secrets. A security rule that silently did not
                        # run is worse than one that fired noisily, which is this
                        # module's own stated reason for refusing a bad pattern.
                        match severity_from_name(current.severity)
                            Option.None ->
                                return Result.Error("rule '" + current.id
                                    + "' has an unknown severity '"
                                    + current.severity
                                    + "'; use hint, suggestion, warning or error")
                            Option.Some(known) -> index = index
                        end match
                        armed = vec_push(armed, ArmedRule {
                            id: current.id,
                            severity: current.severity,
                            message: current.message,
                            matcher: matcher
                        })
                end match
        end match
        index = index + 1
    end while
    return Result.Ok(armed)
end fn


# Whether this line suppresses this rule.
fn suppressed(line: text, rule_id: text) -> bool
    if not contains(line, suppression_marker) then
        return false
    end if
    # A bare marker suppresses everything on the line; a marker naming a rule
    # suppresses only that one. Checking the named form first means
    # "nilcheck:allow secret.github-token" does not also hide a private key.
    if contains(line, suppression_marker + " " + rule_id) then
        return true
    end if
    return not contains(line, suppression_marker + " ")
end fn


# The column a match begins at, one-based, or 1 when the engine does not say.
fn match_column(found: PatternMatch) -> i32
    match capture_start(found, 0)
        Option.Some(at) -> return (at as i32) + 1
        Option.None -> return 1
    end match
end fn


# Apply one armed rule to one line, appending every match.
#
# Every match, not just the first: a line holding two tokens is a line holding
# two problems, and reporting one of them invites a fix that leaves the other.
fn scan_line_with(rule: ArmedRule, path: text, line_number: i32, line: text,
                  into: vec<Finding>) -> vec<Finding>
    let mut collected = into
    if suppressed(line, rule.id) then
        return collected
    end if
    let level = severity_from_name(rule.severity)
    match level
        # Unreachable: arm_rules refuses an unknown severity, so no ArmedRule
        # carries one. Kept as a branch because the match must be total, and
        # silent here is survivable only BECAUSE of that refusal upstream.
        Option.None -> return collected
        Option.Some(severity) ->
            match first_match(rule.matcher, line)
                Result.Error(why) -> return collected
                Result.Ok(start) ->
                    let mut cursor = start
                    let mut guard: i32 = 0
                    while guard < 64
                        match cursor
                            Option.None -> guard = 64
                            Option.Some(found) ->
                                collected = vec_push(collected, finding_at(
                                    rule.id, severity, path, line_number,
                                    match_column(found), rule.message))
                                match next_match(found)
                                    Result.Error(why2) -> guard = 64
                                    Result.Ok(following) ->
                                        cursor = following
                                        guard = guard + 1
                                end match
                        end match
                    end while
            end match
    end match
    return collected
end fn


# Apply every armed rule to a whole file's text.
pub fn scan_content(path: text, content: text, rules: vec<ArmedRule>) -> vec<Finding>
    let mut collected = vec_new<Finding>()
    let lines = split_lines(content)
    let line_total = vec_length(lines)
    let rule_total = vec_length(rules)
    let mut line_index: i32 = 0
    while line_index < line_total
        match vec_get(lines, line_index)
            Option.None -> line_index = line_index
            Option.Some(line) ->
                let mut rule_index: i32 = 0
                while rule_index < rule_total
                    match vec_get(rules, rule_index)
                        Option.None -> rule_index = rule_index
                        Option.Some(rule) ->
                            collected = scan_line_with(rule, path, line_index + 1,
                                                       line, collected)
                    end match
                    rule_index = rule_index + 1
                end while
        end match
        line_index = line_index + 1
    end while
    return collected
end fn
