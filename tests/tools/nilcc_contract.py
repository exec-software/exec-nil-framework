"""Exercise the installed driver, including the freestanding ABI."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, required=True)
    driver = parser.parse_args().driver.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="nilcc build ") as directory:
        root = Path(directory)

        def invoke(*args, success=True, stdin="", **overrides):
            env = os.environ.copy()
            env.pop("NIL_CLANG", None)
            env.update(overrides)
            result = subprocess.run([driver, *args], input=stdin, text=True, cwd=root,
                                    capture_output=True, timeout=30, env=env)
            if (result.returncode == 0) != success:
                raise AssertionError(f"{args} exited {result.returncode}\n{result.stdout}{result.stderr}")
            return result

        usage = invoke("--help").stdout
        assert usage.startswith("Usage: nilcc ") and "--static-lifetimes" in usage
        assert "--x87-sse2" in usage and "-include FILE" in usage and "--rtti" in usage
        assert "--exceptions" in usage and "--unwind-tables" in usage
        assert invoke("--version").stdout.startswith("nilcc ")
        assert invoke("rust", success=False).returncode == 2
        c = "checked; echo unexpected.c"
        cpp = "call checked.cpp"
        (root / c).write_text("""
#include <stdint.h>
#include <stdckdint.h>
static_assert(__STDC_VERSION__ >= 202311L);
int checked(int x) {
    int sum;
    return ckd_add(&sum, x, 1) ? -1 : sum;
}
""", encoding="ascii")
        (root / cpp).write_text("""
#include <array>
#include <bit>
#include <limits>
#include <vector>
static_assert(__cplusplus >= 202302L);
extern "C" int checked(int);
int main() {
    const std::vector<int> values = {41, std::numeric_limits<int>::max()};
    const std::array<int, 2> sums = {checked(values.at(0)), checked(values.at(1))};
    return sums[0] == 42 && sums[1] == -1 && std::popcount(42u) == 3 ? 0 : 1;
}
""", encoding="ascii")
        invoke("cc", "-c", c, "-o", "C object.o")
        invoke("c++", cpp, "C object.o", "-o", "C++ app")
        subprocess.run([root / "C++ app"], cwd=root, check=True, timeout=10)
        assert not (root / "unexpected.c").exists()

        def target(language, *args, **kwargs):
            return invoke(language, "--freestanding", *args, **kwargs)

        target("cc", "-c", c, "-o", "checked.o")
        header = (root / "checked.o").read_bytes()
        assert header[:6] == b"\x7fELF\x02\x01" and header[16:20] == b"\x01\x00\x3e\x00"
        for language, standard in (("cc", "__STDC_VERSION__ 202311L"), ("c++", "__cplusplus 202302L")):
            defines = target(language, "-E", "-dM", "-").stdout
            assert standard in defines and "#define __STDC_HOSTED__ 0" in defines
            for macro in ("__linux__", "__SSE__", "__MMX__", "__PIC__", "__cpp_exceptions", "__cpp_rtti"):
                assert f"#define {macro} " not in defines, macro
        # Keep the baseline ABI unchanged. An explicit target mode allows
        # scalar results and passes an injected target header to both frontends.
        forced = root / "target header.h"
        forced.write_text("#define TARGET_FLOAT 1\n", encoding="ascii")
        arithmetic = """
#ifndef TARGET_FLOAT
#error missing target header
#endif
double quotient(double a, double b) { return a / b; }
float product(float a, float b) { return a * b; }
long double sum(long double a, long double b) { return a + b; }
"""
        fp = "--x87-sse2"
        for lang in ("cc", "c++"):
            defines = target(lang, fp, "-E", "-dM", "-").stdout
            for macro in ("__SSE__", "__SSE2__"):
                assert f"#define {macro} 1" in defines
            for macro in ("__AVX__", "__MMX__", "__SSE3__", "__cpp_exceptions", "__cpp_rtti"):
                assert f"#define {macro} " not in defines
            opts = [fp, "-include", forced.name]
            asm = target(lang, *opts, "-S", "-", "-o", "-", stdin=arithmetic).stdout
            assert "divsd" in asm and "mulss" in asm and "fadd" in asm
            ir = target(lang, *opts, "-S", "-emit-llvm", "-", "-o", "-", stdin=arithmetic).stdout
            assert "noredzone" in ir and "x86_fp80" in ir and "fdiv double" in ir
            target(lang, *opts, "-c", "-", "-o", "fp.o", stdin=arithmetic)
            assert (root / "fp.o").read_bytes()[:4] == b"\x7fELF"
            for switches in ((fp, fp), ("-include", "@response"), ("-include", "-mavx"), ("-mavx",)):
                assert target(lang, *switches, "-fsyntax-only", "-", success=False).returncode == 2
            assert target(lang, *opts, "-c", "-", "-o", forced, stdin=arithmetic,
                          success=False).returncode == 2
        assert forced.read_text() == "#define TARGET_FLOAT 1\n"
        target("cc", "-std=c11", "-fsyntax-only", "-", stdin='_Static_assert(__STDC_VERSION__ == 201112L, "C11");')
        target("c++", "-std=c++20", "-fsyntax-only", "-", stdin="static_assert(__cplusplus == 202002L);")
        source = 'extern "C" int checked(int); extern "C" int answer() { return checked(41); }'
        ir = target("c++", "-S", "-emit-llvm", "-", "-o", "-", stdin=source).stdout
        assert 'target triple = "x86_64-unknown-none-elf"' in ir and "noredzone" in ir
        assert '"Code Model", i32 4' in ir and "@checked" in ir
        target("c++", "-c", "-emit-llvm", "-", "-o", "app.bc", stdin=source)
        assert (root / "app.bc").read_bytes()[:4] == b"BC\xc0\xde"

        for mode, unit in (("cc", "int answer(void) { return 42; }"), ("c++", source)):
            target(mode, "-ffunction-sections", "-S", "-", "-o", "answer.s", stdin=unit)
            assembly = (root / "answer.s").read_text()
            section = ".ltext.answer" if ".ltext.answer" in assembly else ".text.answer"
            assert section in assembly and "@llvm_linker_options" not in assembly
            if platform.machine() == "x86_64" and shutil.which("as"):
                subprocess.run(["as", "--64", "--fatal-warnings", "answer.s", "-o", "answer.o"],
                               cwd=root, check=True, timeout=10)
            target(mode, "-ffunction-sections", "-c", "-", "-o", "answer.o", stdin=unit)
            assert section.encode() + b"\0" in (root / "answer.o").read_bytes()

        # Keep debug data in the object and remap machine-local source
        # paths. Split DWARF would write an additional, unstaged file.
        debug_source = root / "debug code.c"
        debug_source.write_text("int counter; const char *where(void) { ++counter; return __FILE__; }\n",
                                encoding="ascii")
        for mode, version in (("cc", "-gdwarf-4"), ("c++", "-gdwarf-5")):
            target(mode, "-c", str(debug_source), "-g", version, "-fdata-sections",
                   f"-ffile-prefix-map={root}=/sources", "-o", "debug.o")
            data = (root / "debug.o").read_bytes()
            assert b".bss.counter\0" in data or b".lbss.counter\0" in data
            for section in (b".debug_line", b".debug_info"):
                assert section + b"\0" in data, section
            assert b"/sources/debug code.c\0" in data and os.fsencode(root) not in data
            target(mode, "-c", debug_source.name, "-gline-tables-only", "-o", "lines.o")
            assert b".debug_line\0" in (root / "lines.o").read_bytes()
            target(mode, "-c", debug_source.name, "-g", "-g0", "-o", "plain.o")
            assert b".debug_line\0" not in (root / "plain.o").read_bytes()
        for flag in ("-gsplit-dwarf", "-gmodules", "-gunknown", "-gdwarf-99"):
            assert target("cc", "-c", debug_source.name, flag, "-o", "debug.o", success=False).returncode == 2
            assert (root / "debug.o").read_bytes() == data
        assert not list(root.glob("*.dwo"))

        # A host search path must not supply an implicit target library.
        include = root / "external headers"
        include.mkdir()
        (include / "only_here.h").write_text("#define TEST_VALUE 17\n", encoding="ascii")
        probe = "#include <only_here.h>\nstatic_assert(TEST_VALUE == VALUE);\n"
        target("cc", "-fsyntax-only", "-", stdin=probe, CPATH=str(include),
               C_INCLUDE_PATH=str(include), success=False)
        target("cc", "-I", str(include), "-DVALUE=17", "-fsyntax-only", "-", stdin=probe)

        # Exercise Make quoting, the distinction between system and local
        # headers, and final target names even though outputs are staged.
        unit = root / "dep input.c"
        unit.write_text('#include "user header.h"\n#include <only_here.h>\n'
                        'int value(void) { return TEST_VALUE + OFFSET; }\n', encoding="ascii")
        local = root / "user header.h"
        local.write_text("#define OFFSET 7\n", encoding="ascii")
        obj, dep = root / "dep out.o", root / "dep out.d"
        common = ("-isystem", include.name, unit.name)
        compile_args = (*common, "-c", "-o", obj.name)
        target("cc", *compile_args, "-MMD", "-MF", dep.name, "-MP")
        saved = obj.read_bytes(), dep.read_bytes()
        assert saved[0].startswith(b"\x7fELF")
        assert dep.read_text().splitlines() == [r"dep\ out.o: dep\ input.c user\ header.h", r"user\ header.h:"]
        for option, expected in (("-MT", "one two$:"), ("-MQ", r"one\ two$$:")):
            target("c++", "-MD", option, "one two$", "-MF", "asm.d", "-o", "asm.s", "-S", *common)
            rule = (root / "asm.d").read_text().replace("\\\n", "")
            assert rule.startswith(expected) and r"external\ headers/only_here.h" in rule
            assert ".nilcc-" not in rule and (root / "asm.s").stat().st_size

        os.link(obj, root / "same-object")
        os.link(unit, root / "same-source")
        for flags in (("-MD",), ("-MF", dep.name), ("-MP",), ("-MT", "target"),
                      ("-MD", "-MMD", "-MF", dep.name), ("-MD", "-MF", dep.name, "-MF", "other.d"),
                      ("-MD", "-MF", dep.name, "-MT", "one", "-MQ", "two")):
            assert target("cc", *compile_args, *flags, success=False).returncode == 2, flags
        deps = ("-MD", "-MF", dep.name)
        for args in (("-E", "-o", obj.name), ("-fsyntax-only",), ("-c", "-o", "-")):
            assert target("cc", *common, *args, *deps, success=False).returncode == 2, args
        for path in ("-", include.name, obj.name, "same-object", unit.name, "same-source"):
            assert target("cc", *compile_args, "-MD", "-MF", path, success=False).returncode == 2, path
        assert target("cc", *common, "-c", "-o", "new.o", "-MD", "-MF", "./new.o",
                      success=False).returncode == 2
        assert not (root / "new.o").exists()
        local.unlink()
        failed = target("cc", *compile_args, *deps, success=False)
        assert "user header.h" in failed.stderr
        assert (obj.read_bytes(), dep.read_bytes()) == saved

        target("cc", "-fsyntax-only", "-", stdin="#include <stdio.h>", success=False)
        target("c++", "-fsyntax-only", "-", stdin="#include <iostream>", success=False)
        target("c++", "-c", "-", "-o", "bad.o", stdin="void f() { throw 42; }", success=False)
        target("c++", "-c", "-", "-o", "bad.o", stdin="int f(); int number = f();", success=False)
        # A runtime must explicitly opt in to the ABI for dynamic static
        # initialization, one-time guards and teardown. Other restrictions stay.
        lifetimes = """
struct object { object(); ~object(); };
object global;
object &get() { static object local; return local; }
"""
        option = "--static-lifetimes"
        target("c++", "-c", "-", "-o", "bad.o", stdin=lifetimes, success=False)
        for mode, options in (("cc", [option]), ("c++", [option, option])):
            error = target(mode, *options, "-fsyntax-only", "-", stdin="int a;", success=False)
            assert error.returncode == 2 and option in error.stderr
        ir = target("c++", option, "-S", "-emit-llvm", "-", "-o", "-", stdin=lifetimes).stdout
        combined = target("c++", fp, option, "-S", "-emit-llvm", "-", "-o", "-", stdin=lifetimes)
        assert "@llvm.global_ctors" in combined.stdout and "@__cxa_atexit" in combined.stdout
        for name in ("llvm.global_ctors", "__cxa_guard_acquire", "__cxa_guard_release",
                     "__cxa_atexit", "__dso_handle"):
            assert "@" + name in ir, name
        assert "noredzone" in ir and "personality" not in ir
        target("c++", "-c", "-", option, "-o", "static.o", stdin=lifetimes)
        assert b".init_array" in (root / "static.o").read_bytes()
        target("c++", option, "-fsyntax-only", "-", stdin="void f() { throw 42; }", success=False)
        target("c++", option, "-fsyntax-only", "-", stdin="#ifdef __cpp_rtti\n#error RTTI\n#endif")
        # A freestanding target supplies its own type_info header and ABI.
        # A forward declaration suffices to check the compiler's references.
        types = """
namespace std { class type_info; }
struct base { virtual int value() const = 0; };
struct item : base { int value() const override { return 42; } };
item *down(base *p) { return dynamic_cast<item *>(p); }
item &as_item(base &b) { return dynamic_cast<item &>(b); }
const std::type_info &describe(base *p) { return typeid(*p); }
const std::type_info &number() { return typeid(int); }
"""
        rtti = "--rtti"
        target("c++", "-fsyntax-only", "-", stdin=types, success=False)
        for lang, switches in (("cc", [rtti]), ("c++", [rtti, rtti]),
                               ("c++", ["-frtti"]), ("c++", [rtti, "-fno-rtti"])):
            failed = target(lang, *switches, "-fsyntax-only", "-", stdin="int a;", success=False)
            assert failed.returncode == 2 and switches[-1] in failed.stderr
        for opts in ([rtti], [fp, rtti, option]):
            defines = target("c++", *opts, "-E", "-dM", "-").stdout
            assert "#define __cpp_rtti 199711L" in defines and "#define __GXX_RTTI 1" in defines
            assert ("#define __SSE2__ 1" in defines) == (fp in opts)
            assert "#define __cpp_exceptions " not in defines
            ir = target("c++", *opts, "-S", "-emit-llvm", "-", "-o", "-", stdin=types).stdout
            assert "noredzone" in ir and "personality" not in ir
            target("c++", *opts, "-c", "-", "-o", "types.o", stdin=types)
            obj = (root / "types.o").read_bytes()
            for name in ("_ZTI4base", "_ZTI4item", "_ZTIi", "__dynamic_cast",
                         "__cxa_bad_cast", "__cxa_bad_typeid"):
                assert "@" + name in ir and name.encode() + b"\0" in obj, name
        target("c++", rtti, "-fsyntax-only", "-", stdin="void f() { throw 42; }", success=False)
        target("c++", rtti, "-c", "-", "-o", "bad.o", stdin=lifetimes, success=False)
        target("c++", rtti, option, "-c", "-", "-o", "combined.o", stdin=lifetimes + types)
        assert b".init_array" in (root / "combined.o").read_bytes()
        # Plain C and nonthrowing C++ frames need unwind records to let
        # an exception cross them. The metadata switch does not enable throw.
        unwind, eh = "--unwind-tables", "--exceptions"
        bridge = "extern void before(void), after(void); void bridge(void) { before(); after(); }"
        for lang in ("cc", "c++"):
            target(lang, "-c", "-", "-o", "plain.o", stdin=bridge)
            assert b".eh_frame\0" not in (root / "plain.o").read_bytes()
            target(lang, unwind, "-c", "-", "-o", "unwind.o", stdin=bridge)
            data = (root / "unwind.o").read_bytes()
            assert b".eh_frame\0" in data and b".gcc_except_table" not in data
            ir = target(lang, unwind, "-S", "-emit-llvm", "-", "-o", "-", stdin=bridge).stdout
            assert "uwtable(sync)" in ir and "personality" not in ir
            assert target(lang, unwind, unwind, "-fsyntax-only", "-", success=False).returncode == 2
        defines = target("c++", unwind, "-E", "-dM", "-").stdout
        assert "__cpp_rtti" not in defines and "__cpp_exceptions" not in defines
        target("c++", unwind, "-fsyntax-only", "-", stdin="void f() { throw 1; }", success=False)
        for lang, switches in (("cc", [eh]), ("c++", [eh, eh]), ("c++", ["-fexceptions"]),
                               ("c++", ["-fcxx-exceptions"]), ("c++", ["-fdwarf-exceptions"]),
                               ("cc", ["-funwind-tables"]), ("c++", [eh, "-fno-exceptions"]),
                               ("c++", [eh, "-fno-unwind-tables"])):
            failed = target(lang, *switches, "-fsyntax-only", "-", stdin="int a;", success=False)
            assert failed.returncode == 2 and switches[-1] in failed.stderr
        throwing = """
struct cleanup { ~cleanup(); };
extern void cross();
void raise(int value) { throw value; }
int recover() {
    try { cleanup active; cross(); }
    catch (int error) { return error; }
    return 0;
}
"""
        for opts in ([eh], [unwind, eh, rtti, fp, option], [rtti, eh, unwind]):
            defines = target("c++", *opts, "-E", "-dM", "-").stdout
            for macro in ("__cpp_rtti", "__GXX_RTTI", "__cpp_exceptions", "__EXCEPTIONS"):
                assert f"#define {macro} " in defines, macro
            assert ("#define __SSE2__ 1" in defines) == (fp in opts)
            ir = target("c++", *opts, "-S", "-emit-llvm", "-", "-o", "-", stdin=throwing).stdout
            assert "noredzone" in ir and "uwtable(sync)" in ir and "landingpad" in ir
            target("c++", *opts, "-c", "-", "-o", "throw.o", stdin=throwing)
            data = (root / "throw.o").read_bytes()
            assert b".eh_frame\0" in data and b".gcc_except_table\0" in data
            for name in ("__gxx_personality_v0", "__cxa_allocate_exception", "__cxa_throw",
                         "__cxa_begin_catch", "__cxa_end_catch", "_ZTIi"):
                assert "@" + name in ir and name.encode() + b"\0" in data, name
        target("c++", eh, "-c", "-", "-o", "bad.o", stdin=lifetimes, success=False)
        target("c++", eh, option, "-c", "-", "-o", "combined.o", stdin=lifetimes + throwing)
        assert b".init_array" in (root / "combined.o").read_bytes()
        ir = target("c++", eh, option, "-S", "-emit-llvm", "-", "-o", "-", stdin=lifetimes).stdout
        assert "@__cxa_guard_abort" in ir and "@__cxa_guard_release" in ir
        # On an ABI-compatible host, run the freestanding objects against
        # the host unwinder. A call after helper prevents a tail call.
        if platform.system() == "Linux" and platform.machine() == "x86_64":
            target("cc", unwind, "-c", "-", "-o", "bridge.o", stdin="""
extern void helper(int), after(void);
void bridge(int value) { helper(value); after(); }
""")
            target("c++", eh, "-c", "-", "-o", "exceptions.o", stdin="""
extern "C" void bridge(int);
extern "C" void after() {}
struct failure { int status; };
struct child : failure {};
static int cleanups;
struct cleanup { ~cleanup() { ++cleanups; } };
extern "C" void helper(int value) {
    cleanup inner;
    if (value) throw child{value};
}
bool check(int value) {
    cleanups = 0;
    try {
        try {
            cleanup outer;
            bridge(value);
        } catch (child &issue) {
            ++issue.status;
            throw;
        }
    } catch (const failure &issue) {
        return issue.status == value + 1 && cleanups == 2;
    }
    return !value && cleanups == 2;
}
extern "C" int main() { return !(check(42) && check(0) && check(7)); }
""")
            invoke("c++", "-no-pie", "bridge.o", "exceptions.o", "-o", "unwind")
            subprocess.run([root / "unwind"], cwd=root, check=True, timeout=10)
        (root / "override").write_text("-mred-zone\n", encoding="ascii")
        for args in (("-c", "@override"), ("-c", "-I", "@override"), ("-c", "-Xclang"),
                     ("-c", "-fPIC"), ("-c", "--target=x86_64-linux-gnu"), ("-c", "-mred-zone"),
                     ("-c", "-I"), ("-c", "-o"), ("-c", "-S"), ("-c", "-o", c),
                     ("-c", "more.c"), ("-emit-llvm", "-E"), ("-c",), ("-S",),
                     ("-fsyntax-only", "-o", "checked.o"), ()):
            assert target("cc", c, *args, success=False).returncode == 2, args
        assert not (root / "a.out").exists()
        original = (root / c).read_bytes()
        os.link(root / c, root / "alias")
        (root / "link").symlink_to(c)
        for alias in ("./" + c, "alias", "link"):
            assert target("cc", "-c", "-o", alias, c, success=False).returncode == 2
            assert (root / alias).read_bytes() == original
        failed = target("cc", "-c", "-", "-o", "checked.o", stdin="return;", success=False)
        assert "error:" in failed.stderr
        target("cc", "-c", c, "-o", "checked.o", success=False, NIL_CLANG="/bin/true")
        assert (root / "checked.o").read_bytes() == header
        target("cc", "-E", "-P", "-", "-o", "checked.o", stdin="int result;")
        assert (root / "checked.o").read_text().strip() == "int result;"
        assert not list(root.glob(".nilcc-*"))
        missing = invoke("cc", "-c", c, success=False, NIL_CLANG=str(root / "no such clang"))
        assert missing.returncode == 127 and "no such clang" in missing.stderr
        print("nilcc passed hosted C/C++ execution and freestanding object, IR, isolation and error checks")


if __name__ == "__main__":
    main()
