# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
module nilcc_driver

import nil.std.core
import nil.std.io
import nil.std.system
import nil.std.system.process
import nil.std.text

fn usage()
    writeln("Usage: nilcc cc|c++ [--freestanding] [options] input...")
    writeln("Hosted builds forward Clang options and default to C23 or C++23.")
    writeln("Use NIL_CLANG to select a Clang executable (default: clang).")
    writeln("With --freestanding, compile one x86_64-unknown-none-elf source:")
    writeln("  -c | -S | -E | -fsyntax-only   select one phase (no hosted link)")
    writeln("  -c and -S require -o FILE. Use -o - for standard output.")
    writeln("  -o file  -emit-llvm  -std=...  -O0..3  -Os  -Oz  -I dir  -isystem dir")
    writeln("  -D name[=value]  -U name  -Wall  -Wextra  -Werror  -pedantic-errors")
    writeln("  --x87-sse2   use the x86-64 floating-point ABI when the target saves CPU state")
    writeln("  -include FILE   include a target header before the source")
    writeln("  --exceptions   C++ only, enable DWARF exceptions, unwind tables and RTTI")
    writeln("  --unwind-tables   keep synchronous unwind metadata for C or C++")
    writeln("  --rtti   C++ only, target supplies type information and dynamic casts")
    writeln("  --static-lifetimes   C++ only, target supplies constructors, destructors and guards")
    writeln("  -ffunction-sections -fdata-sections   give functions or data separate sections")
    writeln("  -g -g0..3 -gline-tables-only -gdwarf-4 -gdwarf-5 -ffile-prefix-map=OLD=NEW")
    writeln("  -MD|-MMD -MF FILE [-MT TARGET|-MQ TARGET] [-MP]   Make dependencies")
end fn

fn fail(reason: text) -> i32
    write_error("nilcc: " + reason + "\n")
    return 2
end fn

fn launch(options: array<text>) -> i32
    let driver = get_environment_variable("NIL_CLANG").unwrap_or("clang")
    let status = run_foreground(driver, options)
    if status.is_error() then
        write_error("nilcc: cannot run " + driver + ": " + status.unwrap_error() + "\n")
        return 127
    end if
    return status.unwrap() as i32
end fn

fn hosted(cxx: bool) -> i32
    let mut flags: array<text> = []
    if cxx then
        flags.push("--driver-mode=g++")
        flags.push("-std=c++23")
    else
        flags.push("--driver-mode=gcc")
        flags.push("-std=c23")
    end if
    let mut i: i64 = 1
    while i < arg_count()
        flags.push(arg(i))
        i = i + 1
    end while
    return launch(flags)
end fn

# Clang response files, forwarded driver options and a second target can
# change the object ABI or start a hosted link.
fn allowed_flag(value: text) -> bool
    for option in ["-Wall", "-Wextra", "-Werror", "-Wpedantic", "-pedantic", "-pedantic-errors",
                   "-Wconversion", "-Wshadow", "-Wundef", "-Wunused", "-Wstrict-prototypes",
                   "-O0", "-O1", "-O2", "-O3", "-Os", "-Oz", "-Og", "-dM", "-P", "-v",
                   "-ffunction-sections", "-fdata-sections", "-g", "-g0", "-g1", "-g2", "-g3",
                   "-gline-tables-only", "-gdwarf-4", "-gdwarf-5"]
        if value == option then return true end if
    end for
    return starts_with(value, "-ffile-prefix-map=") or
        starts_with(value, "-std=") or starts_with(value, "-I") or
        starts_with(value, "-D") or starts_with(value, "-U")
end fn

fn freestanding(cxx: bool) -> i32
    let mut flags: array<text> = ["--driver-mode=gcc", "--no-default-config",
        "--target=x86_64-unknown-none-elf", "-ffreestanding", "-nostdlibinc",
        "-mno-red-zone", "-mcmodel=large", "-fno-pic", "-fno-pie",
        "-fno-stack-protector", "-fno-asynchronous-unwind-tables",
        "-fno-ident", "-fno-addrsig", "-Os", "-x"]
    if cxx then
        for flag in ["c++", "-std=c++23", "-nostdinc++", "-fno-autolink"]
            flags.push(flag)
        end for
    else
        flags.push("c")
        flags.push("-std=c23")
    end if

    let mut x87_sse2 = false
    let mut exceptions = false
    let mut unwind_tables = false
    let mut rtti = false
    let mut static_lifetimes = false
    let mut phase = ""
    let mut source = ""
    let mut output = ""
    let mut llvm = false
    let mut dependencies = false
    let mut depfile = false
    let mut target = false
    let mut phony = false
    let mut i: i64 = 2
    while i < arg_count()
        let value = arg(i)
        i = i + 1
        if value == "-c" or value == "-S" or value == "-E" or value == "-fsyntax-only" then
            if phase != "" then return fail("select one compilation phase") end if
            phase = value
        else if value == "--x87-sse2" then
            if x87_sse2 then return fail("duplicate --x87-sse2") end if
            x87_sse2 = true
        else if value == "--exceptions" then
            if not cxx then return fail("--exceptions requires freestanding C++") end if
            if exceptions then return fail("duplicate --exceptions") end if
            exceptions = true
        else if value == "--unwind-tables" then
            if unwind_tables then return fail("duplicate --unwind-tables") end if
            unwind_tables = true
        else if value == "--rtti" then
            if not cxx then return fail("--rtti requires freestanding C++") end if
            if rtti then return fail("duplicate --rtti") end if
            rtti = true
        else if value == "--static-lifetimes" then
            if not cxx then return fail("--static-lifetimes requires freestanding C++") end if
            if static_lifetimes then return fail("duplicate --static-lifetimes") end if
            static_lifetimes = true
        else if value == "-emit-llvm" then
            llvm = true
        else if value == "-MD" or value == "-MMD" then
            if dependencies then return fail("select one dependency mode") end if
            dependencies = true
            flags.push(value)
        else if value == "-MP" then
            if phony then return fail("duplicate -MP") end if
            phony = true
            flags.push(value)
        else if value == "-o" or value == "-I" or value == "-D" or value == "-U" or value == "-isystem" or value == "-include" or
                value == "-MF" or value == "-MT" or value == "-MQ" then
            let operand = try_arg(i).unwrap_or("")
            if operand == "" or starts_with(operand, "@") or (starts_with(operand, "-") and operand != "-") then
                return fail("expected a value for " + value)
            end if
            if value == "-o" then
                if output != "" then return fail("duplicate -o") end if
                output = operand
            else if value == "-MF" then
                if depfile or operand == "-" then return fail("expected one named -MF file") end if
                depfile = true
            else if value == "-MT" or value == "-MQ" then
                if target then return fail("select one dependency target") end if
                target = true
            end if
            flags.push(value)
            flags.push(operand)
            i = i + 1
        else if allowed_flag(value) then
            flags.push(value)
        else if value == "" or starts_with(value, "@") or (value != "-" and starts_with(value, "-")) then
            return fail("unsupported freestanding argument: " + value)
        else
            if source != "" then return fail("expected one freestanding source file") end if
            source = value
        end if
    end while
    if phase == "" then return fail("freestanding builds require -c, -S, -E or -fsyntax-only") end if
    if source == "" then return fail("missing source file") end if
    if (phase == "-c" or phase == "-S") and output == "" then return fail("specify -o FILE or -o -") end if
    if phase == "-fsyntax-only" and output != "" then return fail("-fsyntax-only has no output file") end if
    if dependencies or depfile or target or phony then
        if not dependencies or not depfile then return fail("use -MD or -MMD with -MF FILE") end if
        if (phase != "-c" and phase != "-S") or output == "-" then
            return fail("dependencies require -c or -S with a named output")
        end if
    end if
    if llvm and phase != "-c" and phase != "-S" then return fail("-emit-llvm requires -c or -S") end if
    if x87_sse2 then
        for flag in ["-march=x86-64", "-mno-avx", "-mno-mmx", "-ffp-contract=off"]
            flags.push(flag)
        end for
    else
        flags.push("-mgeneral-regs-only")
    end if
    if exceptions or unwind_tables then
        flags.push("-funwind-tables")
    else
        flags.push("-fno-unwind-tables")
    end if
    if cxx then
        if exceptions then
            for flag in ["-fexceptions", "-fcxx-exceptions", "-fdwarf-exceptions"]
                flags.push(flag)
            end for
        else
            flags.push("-fno-exceptions")
        end if
        if rtti or exceptions then
            flags.push("-frtti")
        else
            flags.push("-fno-rtti")
        end if
    end if
    if cxx and not static_lifetimes then
        flags.push("-fno-threadsafe-statics")
        flags.push("-Werror=global-constructors")
        flags.push("-Werror=exit-time-destructors")
    end if
    if llvm then flags.push("-emit-llvm") end if
    flags.push(phase)
    flags.push(source)

    # Explicit -I and -isystem directories are the caller's responsibility.
    # Do not import host search paths or flag overrides inherited by Clang.
    for name in ["CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH",
                 "OBJCPLUS_INCLUDE_PATH", "CCC_OVERRIDE_OPTIONS"]
        if unset_environment_variable(name).is_error() then return fail("could not clear " + name) end if
    end for
    return launch(flags)
end fn

fn main() -> i32
    let mode = try_arg(0).unwrap_or("--help")
    if mode == "--help" or mode == "-h" then
        usage()
        return 0
    end if
    if mode != "cc" and mode != "c++" then return fail("expected cc or c++ (try --help)") end if
    if try_arg(1).unwrap_or("") == "--freestanding" then return freestanding(mode == "c++") end if
    return hosted(mode == "c++")
end fn
