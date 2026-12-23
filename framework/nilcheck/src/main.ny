# nilcheck -- formatting, analysis and secret scanning for NIL source trees.
#
# Runs per file or per project, and is meant to be run from CI. Exit status is
# the contract there:
#
#     0   nothing found, or only findings below the failing level
#     1   at least one finding at or above the failing level
#     2   the invocation or a profile was wrong
#
# A tool that exits 0 when it could not read its own profile is a tool that
# passes CI by failing to run, so a bad profile is status 2 and loud.

module nilcheck.main

import nil.std.core
import nil.std.collections
import nil.std.text
import nil.std.io
import nil.std.system
import nilcheck.findings
import nilcheck.secrets
import nilcheck.scan
import nilcheck.style
import nilcheck.walk
import nilcheck.profile


const tool_version: text = "0.1.0"

# A file larger than this is reported and skipped rather than read. The pattern
# engine caps its input at 1 MiB, so a larger file could not be scanned whole
# anyway, and reading it to find that out wastes the memory twice.
const max_source_bytes: i64 = 1048576


pub struct Options
    fix: bool
    scan_secrets: bool
    check_style: bool
    ci_format: bool
    show_help: bool
    failing_level: text
    profile_path: text
    path_count: i32
    invalid: text
end struct

# The path arguments are NOT kept in Options. A native struct field cannot hold
# a vec<text>, and unlike the disabled-rule list these cannot be flattened into
# one delimited string: a file path may contain a space. argv is the source of
# truth and re-reading it is cheap, so the paths are read from there at the one
# point they are needed.
pub fn path_arguments() -> vec<text>
    let mut paths = vec_new<text>()
    let total = arg_count()
    let mut index: i64 = 0
    while index < total
        let current = arg(index)
        if not starts_with(current, "-") then
            paths = vec_push(paths, current)
        end if
        index = index + 1
    end while
    return paths
end fn

fn default_options() -> Options
    return Options {
        fix: false,
        scan_secrets: true,
        check_style: true,
        ci_format: false,
        show_help: false,
        failing_level: "warning",
        profile_path: "",
        path_count: 0,
        invalid: ""
    }
end fn


fn parse_options() -> Options
    let mut options = default_options()
    let total = arg_count()
    let mut index: i64 = 0
    while index < total
        let current = arg(index)
        if current == "--help" or current == "-h" then
            options.show_help = true
        elseif current == "--version" then
            options.show_help = true
        elseif current == "--fix" then
            options.fix = true
        elseif current == "--no-secrets" then
            options.scan_secrets = false
        elseif current == "--no-style" then
            options.check_style = false
        elseif current == "--format=ci" then
            options.ci_format = true
        elseif current == "--format=human" then
            options.ci_format = false
        elseif current == "--fail-on=hint" then
            options.failing_level = "hint"
        elseif current == "--fail-on=suggestion" then
            options.failing_level = "suggestion"
        elseif current == "--fail-on=warning" then
            options.failing_level = "warning"
        elseif current == "--fail-on=error" then
            options.failing_level = "error"
        elseif starts_with(current, "--profile=") then
            options.profile_path = substring(current, 10, current.len() - 10)
        elseif starts_with(current, "-") then
            options.invalid = current
        else
            options.path_count = options.path_count + 1
        end if
        index = index + 1
    end while
    return options
end fn


fn usage()
    writeln("nilcheck " + tool_version + " -- formatting, analysis and secret scanning")
    writeln("")
    writeln("  nilcheck [options] <path>...")
    writeln("")
    writeln("A path is a file or a directory. A directory is walked for .ny and")
    writeln(".matrix sources, skipping build output and vendored trees.")
    writeln("")
    writeln("  --fix              rewrite files to satisfy the formatting profile")
    writeln("  --no-secrets       skip secret scanning")
    writeln("  --no-style         skip formatting checks")
    writeln("  --format=ci        one finding per line, nothing else")
    writeln("  --profile=PATH     a nilcheck.profile.v1 NILData profile")
    writeln("  --fail-on=LEVEL    hint | suggestion | warning | error (default warning)")
    writeln("  --help             this text")
    writeln("")
    writeln("Exit status is 0 when clean, 1 when something at or above the failing")
    writeln("level was found, and 2 when the invocation or a profile was wrong.")
    writeln("")
    writeln("Suppress one rule on one line with a trailing comment:")
    writeln("    nilcheck:allow secret.assigned-credential")
    writeln("")
    writeln("Run interpreted, the interpreter needs its own arguments terminated")
    writeln("first:   nilcheck -- --fix src/")
end fn


# Check one file and return what was found.
fn check_file(path: text, options: Options, armed: vec<ArmedRule>,
              loaded: LoadedProfile) -> vec<Finding>
    let mut collected = vec_new<Finding>()

    match size(path)
        Result.Error(why) ->
            collected = vec_push(collected, finding_at("nilcheck.unreadable",
                Severity.Error, path, 1, 1, "cannot size the file: " + why))
            return collected
        Result.Ok(bytes) ->
            if bytes > max_source_bytes then
                collected = vec_push(collected, finding_at("nilcheck.too-large",
                    Severity.Warning, path, 1, 1,
                    "the file is " + Convert.i64_to_text(bytes)
                    + " bytes, over the 1 MiB scanning limit, and was skipped"))
                return collected
            end if
    end match

    match read_text(path)
        Result.Error(why) ->
            collected = vec_push(collected, finding_at("nilcheck.unreadable",
                Severity.Error, path, 1, 1, "cannot read the file: " + why))
        Result.Ok(content) ->
            if options.check_style then
                let styled = check_content(path, content, loaded.style)
                let count = vec_length(styled)
                let mut index: i32 = 0
                while index < count
                    match vec_get(styled, index)
                        Option.None -> index = index
                        Option.Some(item) -> collected = vec_push(collected, item)
                    end match
                    index = index + 1
                end while
            end if
            if options.scan_secrets then
                let found = scan_content(path, content, armed)
                let count = vec_length(found)
                let mut index: i32 = 0
                while index < count
                    match vec_get(found, index)
                        Option.None -> index = index
                        Option.Some(item) -> collected = vec_push(collected, item)
                    end match
                    index = index + 1
                end while
            end if
    end match
    return collected
end fn


# Rewrite one file if the profile says it should change. Returns whether it did.
fn fix_file(path: text, profile: StyleProfile) -> bool
    match read_text(path)
        Result.Error(why) -> return false
        Result.Ok(content) ->
            let corrected = fix_content(content, profile)
            if corrected == content then
                return false
            end if
            match write_text(path, corrected)
                Result.Error(why2) -> return false
                Result.Ok(written) -> return written
            end match
    end match
end fn


# Expand the given paths into the files to check.
fn gather(options: Options) -> Result<vec<text>, text>
    let mut files = vec_new<text>()
    let extensions = default_extensions()
    let skipped = default_skipped_directories()
    let requested = path_arguments()
    let total = vec_length(requested)
    let mut index: i32 = 0
    while index < total
        match vec_get(requested, index)
            Option.None -> index = index
            Option.Some(target) ->
                if directory_exists(target) then
                    match source_files(target, extensions, skipped)
                        Result.Error(why) -> return Result.Error(why)
                        Result.Ok(found) ->
                            let count = vec_length(found)
                            let mut inner: i32 = 0
                            while inner < count
                                match vec_get(found, inner)
                                    Option.None -> inner = inner
                                    Option.Some(one) -> files = vec_push(files, one)
                                end match
                                inner = inner + 1
                            end while
                    end match
                elseif exists(target) then
                    # An explicitly named file is checked whatever its
                    # extension. The caller said which file they meant.
                    files = vec_push(files, target)
                else
                    return Result.Error("'" + target + "' is neither a file nor a directory")
                end if
        end match
        index = index + 1
    end while
    return Result.Ok(files)
end fn


fn main() -> i32
    let options = parse_options()

    if options.show_help then
        usage()
        return 0
    end if
    if options.invalid != "" then
        write_error("nilcheck: unknown option '" + options.invalid + "'\n")
        return 2
    end if
    if options.path_count == 0 then
        write_error("nilcheck: no path given; try --help\n")
        return 2
    end if

    let threshold = severity_from_name(options.failing_level)
    let mut fail_at: i32 = 2
    match threshold
        Option.None ->
            write_error("nilcheck: unknown failing level\n")
            return 2
        Option.Some(level) -> fail_at = severity_rank(level)
    end match

    let armed_result = arm_rules(builtin_rules())
    let mut armed = vec_new<ArmedRule>()
    match armed_result
        Result.Error(why) ->
            write_error("nilcheck: " + why + "\n")
            return 2
        Result.Ok(ready) -> armed = ready
    end match

    # A profile is loaded before anything is read, and a bad one is fatal.
    # A scanner that fell back to defaults when its profile would not parse
    # would pass CI by not doing what the profile said.
    let mut loaded = default_loaded_profile()
    if options.profile_path != "" then
        match load_profile(options.profile_path)
            Result.Error(why) ->
                write_error("nilcheck: " + why + "\n")
                return 2
            Result.Ok(ready) -> loaded = ready
        end match
    end if

    let gathered = gather(options)
    let mut files = vec_new<text>()
    match gathered
        Result.Error(why) ->
            write_error("nilcheck: " + why + "\n")
            return 2
        Result.Ok(found) -> files = found
    end match

    let file_total = vec_length(files)
    let mut reported: i32 = 0
    let mut failing: i32 = 0
    let mut fixed: i32 = 0

    let mut index: i32 = 0
    while index < file_total
        match vec_get(files, index)
            Option.None -> index = index
            Option.Some(path) ->
                if options.fix then
                    if fix_file(path, loaded.style) then
                        fixed = fixed + 1
                        if not options.ci_format then
                            writeln("fixed " + path)
                        end if
                    end if
                end if
                let found = check_file(path, options, armed, loaded)
                let count = vec_length(found)
                let mut inner: i32 = 0
                while inner < count
                    match vec_get(found, inner)
                        Option.None -> inner = inner
                        Option.Some(item) ->
                            if not rule_disabled(loaded, item.rule) then
                                writeln(describe(item))
                                reported = reported + 1
                                if severity_rank(item.severity) >= fail_at then
                                    failing = failing + 1
                                end if
                            end if
                    end match
                    inner = inner + 1
                end while
        end match
        index = index + 1
    end while

    if not options.ci_format then
        writeln("")
        writeln("nilcheck: " + Convert.i32_to_text(file_total) + " file(s), "
                + Convert.i32_to_text(reported) + " finding(s), "
                + Convert.i32_to_text(failing) + " at or above "
                + options.failing_level)
        if options.fix then
            writeln("nilcheck: " + Convert.i32_to_text(fixed) + " file(s) rewritten")
        end if
    end if

    if failing > 0 then
        return 1
    end if
    return 0
end fn
