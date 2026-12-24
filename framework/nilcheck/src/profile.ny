@pragma once
# Loading a profile from NILData.
#
# A profile is data, not code, so it is NILData like every other configuration
# in this SDK, and it uses the same `schema is` discipline as nil.project.v1.
#
# Two rules govern how a profile is read, and they pull in opposite directions
# on purpose:
#
#   A key that is absent falls back to the house default. A profile should be
#   able to say only what it changes.
#
#   A key that is PRESENT but the wrong shape is an error, not a fallback.
#   Silently ignoring `maxLineLength is "one hundred"` would mean a profile that
#   does not do what it says, and the person who wrote it would never find out.

module nilcheck.profile

import nil.std.core
import nil.std.collections
import nil.std.text
import nil.std.io
import nil.std.nildata
import nilcheck.findings
import nilcheck.style


const profile_schema: text = "nilcheck.profile.v1"


# A loaded profile: the formatting knobs plus the rule overrides.
pub struct LoadedProfile
    name: text
    style: StyleProfile
    # The disabled rule ids, space separated and space delimited at both ends,
    # so `" " + id + " "` is an exact membership test.
    #
    # Text rather than vec<text> because a native struct field cannot hold a
    # vec: the backend accepts i32, i64, bool, u8, f64, known enums, acyclic
    # structs, text, scalar arrays and ptr, and refuses the rest. A rule id
    # contains no spaces, so this representation loses nothing, and it keeps
    # one profile type working on both routes instead of two.
    disabled: text
end struct

pub fn default_loaded_profile() -> LoadedProfile
    return LoadedProfile {
        name: "house",
        style: house_profile(),
        disabled: " "
    }
end fn


# Read one boolean, defaulting when absent and refusing when misshapen.
fn boolean_field(holder: Value, key: text, fallback: bool) -> Result<bool, text>
    match object_get(holder, key)
        Result.Error(why) -> return Result.Error(key + ": " + why)
        Result.Ok(slot) ->
            match slot
                Option.None -> return Result.Ok(fallback)
                Option.Some(found) ->
                    match bool_value(found)
                        Result.Error(why2) ->
                            return Result.Error("'" + key + "' must be true or false")
                        Result.Ok(value) -> return Result.Ok(value)
                    end match
            end match
    end match
end fn

# Read one integer, defaulting when absent and refusing when misshapen.
fn integer_field(holder: Value, key: text, fallback: i32) -> Result<i32, text>
    match object_get(holder, key)
        Result.Error(why) -> return Result.Error(key + ": " + why)
        Result.Ok(slot) ->
            match slot
                Option.None -> return Result.Ok(fallback)
                Option.Some(found) ->
                    match as_i64(found)
                        Result.Error(why2) ->
                            return Result.Error("'" + key + "' must be a whole number")
                        Result.Ok(value) ->
                            if value < 0 or value > 100000 then
                                return Result.Error("'" + key + "' is out of range")
                            end if
                            return Result.Ok(value as i32)
                    end match
            end match
    end match
end fn

# Read an array of text, defaulting to empty when absent.
fn text_array_field(holder: Value, key: text) -> Result<vec<text>, text>
    let mut collected = vec_new<text>()
    match object_get(holder, key)
        Result.Error(why) -> return Result.Error(key + ": " + why)
        Result.Ok(slot) ->
            match slot
                Option.None -> return Result.Ok(collected)
                Option.Some(found) ->
                    # Walked with array_get until it answers None, rather than
                    # asking for the length: `size` is exported by BOTH
                    # nil.std.io (a file's size, taking text) and
                    # nil.std.nildata (a Value's size), the io one wins, and a
                    # qualified call does not resolve across modules. Walking
                    # is the same work and needs no disambiguation.
                    let mut index: i64 = 0
                    let mut walking = true
                    while walking and index < 4096
                        match array_get(found, index)
                            Result.Error(why3) ->
                                return Result.Error("'" + key + "' must be an array")
                            Result.Ok(entry) ->
                                match entry
                                    Option.None -> walking = false
                                    Option.Some(item) ->
                                        match text_value(item)
                                            Result.Error(why4) ->
                                                return Result.Error("'" + key
                                                    + "' must hold only text")
                                            Result.Ok(value) ->
                                                collected = vec_push(collected, value)
                                        end match
                                end match
                        end match
                        index = index + 1
                    end while
                    return Result.Ok(collected)
            end match
    end match
end fn


# Parse a profile from NILData source.
pub fn parse_profile(source: text) -> Result<LoadedProfile, text>
    match loads(source)
        Result.Error(why) -> return Result.Error("not valid NILData: " + why)
        Result.Ok(root) ->
            # The schema is checked first and hard. A profile for a different
            # tool, or a future version of this one, must not be read as though
            # its keys meant what they mean here.
            match object_get(root, "schema")
                Result.Error(why2) -> return Result.Error("cannot read 'schema'")
                Result.Ok(slot) ->
                    match slot
                        Option.None ->
                            return Result.Error("the profile has no 'schema'; expected '"
                                + profile_schema + "'")
                        Option.Some(found) ->
                            match text_value(found)
                                Result.Error(why3) ->
                                    return Result.Error("'schema' must be text")
                                Result.Ok(declared) ->
                                    if declared != profile_schema then
                                        return Result.Error("the profile declares schema '"
                                            + declared + "'; this build reads '"
                                            + profile_schema + "'")
                                    end if
                            end match
                    end match
            end match

            let mut loaded = default_loaded_profile()

            match object_get(root, "name")
                Result.Error(why4) -> return Result.Error("cannot read 'name'")
                Result.Ok(slot2) ->
                    match slot2
                        Option.None -> loaded.name = "unnamed"
                        Option.Some(found2) ->
                            match text_value(found2)
                                Result.Error(why5) -> return Result.Error("'name' must be text")
                                Result.Ok(value) -> loaded.name = value
                            end match
                    end match
            end match

            match object_get(root, "style")
                Result.Error(why6) -> return Result.Error("cannot read 'style'")
                Result.Ok(slot3) ->
                    match slot3
                        Option.None -> loaded.name = loaded.name
                        Option.Some(style_object) ->
                            let base = house_profile()
                            match integer_field(style_object, "indentWidth",
                                                base.indent_width)
                                Result.Error(e1) -> return Result.Error(e1)
                                Result.Ok(v1) -> loaded.style.indent_width = v1
                            end match
                            match integer_field(style_object, "maxLineLength",
                                                base.max_line_length)
                                Result.Error(e2) -> return Result.Error(e2)
                                Result.Ok(v2) -> loaded.style.max_line_length = v2
                            end match
                            match boolean_field(style_object, "allowTabIndent",
                                                base.allow_tab_indent)
                                Result.Error(e3) -> return Result.Error(e3)
                                Result.Ok(v3) -> loaded.style.allow_tab_indent = v3
                            end match
                            match boolean_field(style_object, "requireFinalNewline",
                                                base.require_final_newline)
                                Result.Error(e4) -> return Result.Error(e4)
                                Result.Ok(v4) -> loaded.style.require_final_newline = v4
                            end match
                            match boolean_field(style_object, "allowTrailingWhitespace",
                                                base.allow_trailing_whitespace)
                                Result.Error(e5) -> return Result.Error(e5)
                                Result.Ok(v5) -> loaded.style.allow_trailing_whitespace = v5
                            end match
                            match boolean_field(style_object, "allowCarriageReturn",
                                                base.allow_carriage_return)
                                Result.Error(e6) -> return Result.Error(e6)
                                Result.Ok(v6) -> loaded.style.allow_carriage_return = v6
                            end match
                    end match
            end match

            match object_get(root, "rules")
                Result.Error(why7) -> return Result.Error("cannot read 'rules'")
                Result.Ok(slot4) ->
                    match slot4
                        Option.None -> loaded.name = loaded.name
                        Option.Some(rules_object) ->
                            match text_array_field(rules_object, "disabled")
                                Result.Error(e7) -> return Result.Error(e7)
                                Result.Ok(v7) -> loaded.disabled = joined_ids(v7)
                            end match
                    end match
            end match

            return Result.Ok(loaded)
    end match
end fn


# Load a profile from a file.
pub fn load_profile(path: text) -> Result<LoadedProfile, text>
    match read_text(path)
        Result.Error(why) -> return Result.Error("cannot read '" + path + "': " + why)
        Result.Ok(source) ->
            match parse_profile(source)
                Result.Error(why2) -> return Result.Error("'" + path + "': " + why2)
                Result.Ok(loaded) -> return Result.Ok(loaded)
            end match
    end match
end fn


# Join rule ids into the delimited form the record stores.
#
# A rule id carrying a space would break the membership test, so one is
# rejected here rather than silently matching the wrong rule.
fn joined_ids(ids: vec<text>) -> text
    let mut joined = " "
    let total = vec_length(ids)
    let mut index: i32 = 0
    while index < total
        match vec_get(ids, index)
            Option.None -> index = index
            Option.Some(current) ->
                if not contains(current, " ") then
                    joined = joined + current + " "
                end if
        end match
        index = index + 1
    end while
    return joined
end fn

# Whether a rule is switched off by the profile.
pub fn rule_disabled(loaded: LoadedProfile, rule_id: text) -> bool
    return contains(loaded.disabled, " " + rule_id + " ")
end fn
