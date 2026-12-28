#!/usr/bin/env python3
"""Verify default Unicode lowercase, word extraction, and literal search in the VM."""

import argparse
from pathlib import Path
import subprocess
import tempfile


NY = """
import nil.std.core
import nil.std.text
fn main() -> i32
    println(lowercase_unicode("ÉCOLE İ ΣΟΣ ΟΣ.Α 𐐏"))
    let words = unicode_words("aa Café、καφές！𐐷𐐷 𐐷𐐷𐐷；Ⅻ٢０ a_1 👥", 3)
    for index in range(words.len())
        println(words[index])
    end for
    assert_true(unicode_words("", 1).len() == 0, "Empty input has no words")
    assert_true(contains_literal("Café", "fé"), "Finds UTF-8 literally")
    assert_true(contains_literal("Café", ""), "Empty text matches")
    assert_true(contains_literal("CAFÉ", "fé") == false, "Contains is case sensitive")
    let framed = "π" + from_byte(0) + "π"
    assert_true(index_of_literal_from(framed, from_byte(0), 0) == 2, "Search finds the embedded NUL byte")
    assert_true(index_of_literal_from(framed, "π", 1) == 3, "Offsets count bytes through a multi-byte scalar")
    assert_true(index_of_literal_from(framed, "π", -10) == 0, "Negative offsets clamp to zero")
    assert_true(index_of_literal_from(framed, "", 100) == 5, "An empty needle matches at clamped EOF")
    assert_true(index_of_literal_from(framed, "π", 5) == -1, "A nonempty needle does not match EOF")
    assert_true(trim_ascii(" " + from_byte(9) + framed + from_byte(13)) == framed, "Whitespace trim preserves the frame")
    let mut long = " "
    for index in range(20)
        long = long + long
    end for
    assert_true(index_of_literal_from(long + "π", "π", 4096) == 1048576, "A long unbroken prefix is searched natively")
    assert_true(trim_ascii(long) == "", "A long blank record is trimmed natively")
    return 0
end fn
"""

MATRIX = """
book validation.unicode-text
read everything from nil.std.core
read everything from nil.std.text
main returns override integer begin paragraph
    say lowercase-unicode with "ÉCOLE İ ΣΟΣ ΟΣ.Α 𐐏"
    value words is unicode-words with "aa Café、καφές！𐐷𐐷 𐐷𐐷𐐷；Ⅻ٢０ a_1 👥", 3
    repeat for each term in words
        say term
    end repeat
    value empty is unicode-words with "", 1
    evaluate assert-true with condition being ((the length of empty) equals 0), message being "Empty input has no words"
    evaluate assert-true with condition being (contains-literal with "Café", "fé"), message being "Finds UTF-8 literally"
    evaluate assert-true with condition being (contains-literal with "Café", ""), message being "Empty text matches"
    evaluate assert-true with condition being (not (contains-literal with "CAFÉ", "fé")), message being "Contains is case sensitive"
    value framed is "π" plus (from-byte with 0) plus "π"
    evaluate assert-true with condition being ((index-of-literal-from with framed, (from-byte with 0), 0) equals 2),
        message being "Search finds the embedded NUL byte"
    evaluate assert-true with condition being ((index-of-literal-from with framed, "π", 1) equals 3),
        message being "Search offsets count bytes"
    evaluate assert-true with condition being ((index-of-literal-from with framed, "", 100) equals 5),
        message being "An empty needle matches at clamped EOF"
    evaluate assert-true with condition being ((trim-ascii with (" " plus framed plus (from-byte with 10))) equals framed),
        message being "Whitespace trim preserves the frame"
    give 0
end paragraph
"""

EXPECTED = "école i\u0307 σος οσ.α 𐐷\nCafé\nκαφές\n𐐷𐐷𐐷\nⅫ٢０\na_1\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("compiler", "interpreter", "stdlib"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    vm = args.interpreter.resolve(strict=True)
    stdlib = args.stdlib.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="nil-unicode-text-") as temporary:
        root = Path(temporary)
        for extension, code in (("ny", NY), ("matrix", MATRIX)):
            source = root / f"unicode.{extension}"
            source.write_text(code.lstrip(), encoding="utf-8")
            for flags in ([], ["--emit-binary-nil"]):
                artifact = root / "unicode.nil"
                subprocess.run(
                    [compiler, "--quiet", "--no-bundle", "--no-stdlib", "--sdk-path", stdlib,
                     *flags, "-o", artifact, source],
                    cwd=root, check=True, timeout=30,
                )
                program = subprocess.run([vm, "--no-ai", artifact], cwd=root, check=True,
                                         capture_output=True, encoding="utf-8", timeout=8)
                assert program.stdout == EXPECTED and not program.stderr, program
    print("NIL Unicode text passed with Ny and Matrix source and both bytecode formats.")


if __name__ == "__main__":
    main()
