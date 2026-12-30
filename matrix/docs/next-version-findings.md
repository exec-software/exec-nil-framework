# Matrix and NIL next-version findings

Started **2026-10-15**. This is a living record from building real standard
library code in Matrix and consuming the shared NIL APIs from both Matrix and
Ny. Update an entry when its reproducer, scope, or verification changes; retain
the evidence when a finding is closed.

**Fixed** means the cited implementation and focused checks passed. It does
not imply every library or execution route is certified. **In progress** means
implementation or verification is unfinished. **Open limitation** describes a
confirmed missing capability. **Design friction** and **Observation** record
usability costs without treating an intentional language rule as a compiler bug.

## SDK and cross-language behavior

### F01 — Matrix standard-library sources were omitted from SDK packaging

**Status:** Fixed in the current development worktree.

**Evidence:** The compiler already resolved `.matrix`/`.mat` imports and
retained source suffixes in embedded NIL library sources. Installation,
packaging inventory, module grouping, and SDK validation accepted only `.ny`.
Those paths now accept all three suffixes. Matrix `book`/`library` grouping
preserves declaration case, maps hyphens to underscores, and excludes comments
and raw text. See [the source helper](../../scripts/sdk_sources.py),
[packager](../../scripts/package-sdk.py), and
[validator](../../scripts/validate-sdk.py).

The [focused SDK tests](../../tests/sdk_matrix_sources_tests.py) passed **9
tests**, including **16 consumer execution combinations**: two packaged
fixtures × source-only/binary-only imports × Ny/Matrix consumers × VM/native.
The fixtures cover mixed-language and Matrix-only modules, `.matrix` and
`.mat`, manifest completeness, and rejection of colliding artifact aliases.
Existing SDK artifact validation also passed. No NIL wire-format change or
generated Ny interface stub is required.

**Next step / acceptance:** Keep these checks in CTest. On each SDK publication,
confirm the real `array_checked.matrix` source and its logical NIL library are
present and usable. Preserve the separate historical Validation SDK.

### F02 — Imported names do not receive the same folding as local names

**Status:** Confirmed interoperability boundary; design decision remains open
for richer Matrix import resolution.

**Evidence:** [Matrix name resolution](../../nilcompiler/src/matrix_parser.cpp)
folds references against declarations collected from the current page. An
imported or qualified name retains its written case, with hyphens lowered to
underscores. A direct compiler probe on 2026-10-15 exported `Fetch-Value` from
`book demo.api`: a Matrix consumer calling `Fetch-Value with nothing` compiled;
`fetch-value with nothing` failed with `Undefined identifier 'fetch_value'`.
This also affects Matrix-to-Matrix imports, not only Ny imports. The NIL symbol
must retain its declaration's case for Ny interoperability.

**Next step / acceptance:** Add permanent cross-page tests for exact case,
hyphen/underscore spelling, and ambiguous folded names. If import-aware folding
is added, resolve to the original exported symbol without changing NIL identity.
Until then, retain the exported case; lowercase hyphenated APIs map naturally
to lowercase snake_case Ny calls.

### F03 — Import discovery probes lowercase source extensions

**Status:** Open limitation.

**Evidence:** The compiler dispatches direct `.MATRIX`/`.MAT` inputs correctly,
and packaging accepts them, but [source import lookup](../../nilcompiler/src/main.cpp)
constructs candidates ending in lowercase `.ny`, `.matrix`, and `.mat`.
On the case-sensitive development filesystem, renaming `demo/api.matrix` to
`demo/api.MATRIX` caused its previously compiling consumer to fail with an
undefined imported symbol. The probe was repeated on 2026-10-15.

**Next step / acceptance:** Decide whether canonical lowercase filenames are
the supported contract or import lookup should discover case variants. Test
both suffixes and ambiguous files before broadening lookup. Keep standard
library filenames lowercase meanwhile.

## Collections and native execution

### F04 — Raw array indexing is lenient; callers need explicit checked APIs

**Status:** Existing raw-indexing contract; checked-library expansion fixed and
verified for the six exercised scalar types.

**Evidence:** [The array bounds fixture](../../tests/language/array-bounds-consistency.ny)
and its expected output preserve zero/default reads and ignored writes outside
the array for the exercised scalar cases. That can conceal a caller's bounds
error when a result does not distinguish failure from a legitimate zero.

[The new Matrix library](../../nilstd/src/collections/array_checked.matrix)
adds `try_get`, `try_set`, `try_fill_range`, and `try_copy_range`, spelled with
hyphens in Matrix. Invalid arguments return `None` or `false` before mutation;
empty endpoint windows succeed. Subtraction-based bounds checks avoid signed
addition overflow, and copy handles overlap in either direction. These APIs
do not change the raw-indexing contract or grow storage.

**Verification:** The paired
[Ny](../../tests/language/checked-array-runtime.ny) and
[Matrix](../../tests/language/checked-array-matrix-runtime.matrix) consumers on
textual/binary NIL, both bundle forms, LLVM JIT, and LLVM AOT passed all **12
route slots**. They cover all six scalar types, extreme offsets/counts, empty
windows, unequal array lengths, shared aliases, both overlap directions, and
no mutation on failure. Floating native coverage now passes after F05.

**Next step / acceptance:** Preserve these route checks and document any new
aggregate element support separately. Expansion must retain full-window
validation before writes and exact overlap behavior.

### F05 — Native `Option<f64>` blocked checked floating-array reads

**Status:** Fixed; focused native and cross-route checks passed.

**Evidence:** The checked-array consumers reached a pre-existing native
rejection for a floating payload in `Option<T>`. A minimal Ny reproducer is
`let sample: Option<f64> = Option.Some(0.5)` after importing `ny.lang.core`.
The other exercised scalar specializations passed individual AOT probes.
This is a native enum-payload capability gap, not a Matrix parsing error.

**Verification:** The expanded
[generic-enum fixture](../../tests/language/native-generic-enum-construction.ny)
passed all six routes, covering floating construction/matching, payload
extraction, function parameters/returns, generic `unwrap`, negative fractions,
large values, signed zero distinguished with `atan2`, and NaN from `sqrt(-1)`.
Both complete checked-array consumers also passed all six routes. Five new
handwritten NIL rejection cases passed in the
[native NIL validation suite](../../tests/tools/native_nil_validation.py),
and the standalone enum assembler/linker pipeline passed.

**Next step / acceptance:** Retain both valid floating-payload behavior and
strict rejection of incompatible metadata. Do not generalize this result to
arbitrary `Option<userstruct>` or every enum ABI shape; F13 tracks the broader
diagnostic-quality issue separately.

### F06 — Collection `copy_to` offset arithmetic could overflow

**Status:** Fixed; focused copy/bounds checks passed.

**Evidence:** A baseline copy from HEAD reproduced `List.copy_to` accepting an
`INT_MAX` offset instead of rejecting it. Guards in List, Queue, Stack, HashSet,
and Dictionary now check remaining capacity using subtraction.
[The focused harness](../../tests/tools/collection_copy_bounds.py) checks
19 cases: eight successful empty/start/middle/end/full copies and eleven
rejected negative/minimum/outside/undersized/overflow cases. List, Queue, and
Stack initially ran on VM/JIT/AOT while HashSet and Dictionary ran on VM,
for 209 checks. With the record-array work in F07, all five collections now run
on VM/JIT/AOT: **19 × 5 × 3 = 285 checks**. The harness checks panic text, exit
status, copied values/order, and surrounding sentinels.

**Next step / acceptance:** Keep `ny.collection-copy-bounds` green. These 285
checks are a specific copy/bounds proof, not blanket collection certification.

### F07 — Aggregate and nested array layouts limit native collections

**Status:** Implemented for the supported native storage profile; qualification is revision-bound.

**Original evidence:** Native HashSet compilation rejected the `items` field of
`vec<map_entry<i32,bool>>` because `array<map_entry<i32,bool>>` lacked a supported
native handle layout. Dictionary also relies on map-entry storage and
`array<key_value_pair<i32,i32>>` destinations; its native compile likewise
rejected the internal `array<map_entry<i32,i32>>` field before executable
emission. A direct probe of `let rows: array<array<i32>> = [[1, 2]]` compiled to
NIL but native compilation rejected `NEW_ARRAY_LITERAL` with
`pointer-valued array elements are not implemented`. The copy harness therefore
initially kept HashSet/Dictionary coverage on the VM.

**Implemented record slice:** Native arrays now carry exact declared non-class
record schemas, including concrete generic records and empty specialized arrays.
Element identity remains nominal and case-sensitive; structurally similar records
cannot be interchanged. Arrays hold shared mutable records: reads, fills and copies
retain identity, while replacing a slot leaves previously extracted records intact.
Array aliases survive reservation and growth; GC traces the record and its reachable
supported fields. Out-of-range or uninitialized record reads fail because there is
no default record. Out-of-range writes remain no-ops.

The paired [Ny](../../tests/language/record-arrays.ny) and
[Matrix record-array fixtures](../../tests/language/record-arrays-matrix.matrix), and
[contract harness](../../tests/tools/native_record_array_contract.py) specify
literal/intrinsic/indexed storage, generic identity, checked overlap copies,
retained values, GC and rejection of mismatched or uninitialized native storage.
The record-key HashMap and record-queue fixture now passes all six execution
routes, including queue elements without a default implementation. HashSet and
Dictionary copies now join List/Queue/Stack on VM/JIT/AOT: the focused bounds
harness passes 285 checks.

**Implemented enum and nested-array slice:** Native arrays now retain exact
concrete enum/choice schemas and nested-array element identities. Generic arguments
and nominal case remain significant. Enum elements preserve immutable variant and
payload values while contained record and array handles retain shared mutable
identity. Replacing a slot does not change an extracted enum. Nested arrays hold
live child-array handles, preserving aliases rather than cloning rows. Children
may have different lengths and capacities; their aliases survive outer replacement,
reservation and growth. GC follows child arrays and transitive enum payloads.

Empty arrays retain their schema without manufacturing an element. Nonempty
construction requires initialized values. Invalid or uninitialized enum/nested-array
reads fail explicitly; no zero enum or empty child is synthesized. Valid-value
out-of-bounds writes remain no-ops, and scalar read defaults are unchanged. The
shared runtime owns exact descriptors and validates child handles; compiler
admission proves complete nominal and tuple payload layouts. The VM additionally
checks exact enum variants/payloads and distinct typed child-array handles.

The paired Ny/Matrix [enum](../../tests/language/enum-arrays.ny) and
[nested-array fixtures](../../tests/language/nested-arrays.ny), together with
[the focused harness](../../tests/tools/enum_nested_array_contract.py), specify
source/binary execution, JIT/AOT, cross-frontend libraries, exact schema rejection,
initialized storage, aliases and GC. Runtime ABI tests cover owned descriptors,
foreign/stale child handles, wrong widths/types/depths and transitive reclamation.
Qualification results remain tied to the tested source revision and host; adding
these fixtures does not itself establish a completed platform campaign.

**Implemented class/reference and recursive slice:** Direct class arrays retain
checked ancestor views and virtual dispatch. Exact `ref<Record>` / `ref<Class>`
elements retain shared object identity; arrays and reference wrappers remain
invariant. Fresh class literals may apply checked element upcasts. Invalid reads
have no fabricated default. Finite recursive nominal schemas use initialized
handles, empty arrays and terminating enum variants; GC follows reachable cycles.
Required-field construction checks remain in force, as do checkpoint restrictions
for direct cyclic aggregates. Paired class/reference and recursive Ny/Matrix
fixtures specify these storage boundaries.

**Implemented binary32 slice:** `f32` scalar conversions, arithmetic and arrays
share a nearest/ties-even contract. Native arrays use four-byte elements;
interpreter arrays, ordinary function and aggregate carriers preserve the exact
widened binary32 value.
Ny and Matrix (`override single`) fixtures cover storage, calls and arithmetic.

**Next step / acceptance:** Keep these focused contracts and six-route fixtures
green. Supported schemas must be finite and use supported field/payload layouts.
Foreign float ABI, raw floating pointers, binding references, parallel workers
and new query profiles require separate contracts. Keep unsupported shapes diagnosed
explicitly and establish each new layout's identity, initialization, copy and
lifetime contract. These focused results do not certify all collection methods,
project queries or platform SDKs.

## Editor and authoring experience

### F08 — Debugger names expose lowered Matrix spelling

**Status:** Open debugger limitation.

**Evidence:** Matrix source breakpoints work, but Locals displays `local_count`
for a source binding named `local-count`; Watch requires `local_count`, and the
original hyphenated spelling does not resolve. This is recorded in the
[extension debugger limitations](../../vscode/README.md#source-debugging).
Compiler source maps and debugger expression-name mapping are separate issues.

**Next step / acceptance:** Preserve source spelling in debug metadata and
resolve watches against the paused lexical scope. Test hyphens, underscores,
ASCII case variants, and inner shadowing without changing NIL symbol identity
or breaking Ny watches.

### F09 — Completion is document-local and lacks call guidance

**Status:** Open language-server limitation.

**Evidence:** Matrix completion, hover, definitions, and outline now use a
tolerant local declaration index. Imported books/STL symbols, whole-project
inference, signature help, and named-argument assistance are not implemented.
See [the current LSP scope](../../vscode/README.md#current-language-server-limits)
and [the protocol tests](../../tests/lsp_matrix_protocol.py), including the
unknown-import receiver case. Local completion success does not prove imported
generic APIs such as `try-get` can be discovered or explained by the editor.

**Next step / acceptance:** Index SDK and workspace exports, resolve imported
symbols to their source or library metadata, and offer parameter names/order
from the actual declaration. Exercise Ny-authored and Matrix-authored generic
APIs, aliases, changed documents, and ambiguous imports; provide signature
help during an incomplete named call.

### F10 — Long prose signatures and calls need formatting support

**Status:** Authoring observation; no syntax change proposed yet.

**Evidence:** `try-copy-range` in
[the checked-array source](../../nilstd/src/collections/array_checked.matrix)
has five named parameters and a long declaration line. Bounds expressions and
fully named calls likewise become wide. The LSP currently has no formatter;
existing multiline highlighting/indexing tests establish only those editing
behaviors, not canonical layout or safe format-on-save.
Multiline named calls already compile: the wrapped checked-copy example in
[the library reference](../../docs/standard-library/index.md#checked-arrays)
was run successfully with output `1` and `3`. This is formatting ergonomics,
not an inability of the parser to accept wrapped calls.

**Next step / acceptance:** Collect representative long signatures, calls,
generic types, and conditions. Choose wrapping/indentation rules that preserve
comments, raw text, and declaration spelling; require formatting to be
idempotent and compiled behavior to remain unchanged.

### F11 — Reserved words constrain natural parameter and field names

**Status:** Confirmed design friction.

**Evidence:** A 2026-10-15 compiler probe of
`example receives value as number returns number begin paragraph` failed at
`value` with `expected a parameter name, found 'value'`. Capitalization does
not avoid a keyword because keyword matching folds ASCII case. The current
library uses names such as `item-value`; backtick identifiers are another
supported escape. The [naming design](../README.md#the-naming-tax-measured)
already records this tradeoff.

The text-ordering consumer adds a cross-language example: Ny's
`new_with_value<T>(size, value)` is callable from Matrix, but its named
argument must be written `` `value` being ... ``. Plain `value being ...`
produces MX0101 and cascading MX0101/MX0104 diagnostics. The consumer uses the
documented backtick escape; this is API naming friction rather than a failure
of the shared generic implementation.

The RNG consumer adds `seed(value)`: Matrix can call the Ny function with
`` seed with `value` being 1 `` or positionally. Bare `value being 1` collides
with the keyword. Local names `reference` and `shared` also collided while
writing these tests. The paired RNG fixture keeps the escaped named argument
as an executable cross-language example.

**Next step / acceptance:** Keep the structural keyword rule explicit in
documentation and completion. Improve collision diagnostics/suggestions where
needed, and test useful alternatives such as `item-value` and escaped names.
Gather repeated real API examples before proposing contextual keywords or
other language changes.

### F12 — Matrix editor integration, highlighting, and source maps

**Status:** Fixed in the preceding editor integration pass; regression baseline.

**Evidence:** `.matrix` and `.mat` now participate in the language server,
compiler/native/interpreter tasks, Problems, and F5. Matrix declarations retain
source metadata for debugging. **Nine**
[TextMate/Oniguruma checks](../../vscode/src/test/matrixGrammar.test.ts)
cover case, complete hyphenated names, declarations/parameters, raw text,
multiline recovery, indentation, and snippets. **Fifteen**
[Matrix LSP protocol checks](../../tests/lsp_matrix_protocol.py) cover local
completion/navigation and tolerant editing. The preceding pass also passed
**13 real VS Code host checks** for both suffixes, saved/untitled documents,
commands, diagnostics, and debugger entry/cleanup using
[the host suite](../../vscode/test/suite.cjs).

**Next step / acceptance:** Preserve these baselines while adding imported
completion, formatting, and original debugger names. Add a focused token or
protocol case for each newly observed display problem; prior passing examples
do not establish that every grammar context or theme is correct.

### F13 — Unsupported native layouts can produce misleading type diagnostics

**Status:** Open diagnostic-quality follow-up, separate from F05's native fix.

**Evidence:** Before the floating enum-payload patch, native rejection reported
`requires exact type 'f64', got 'f64'`. The frontend types agreed; the backend
could not represent the requested payload. Repeating identical expected and
actual types made the unsupported-layout cause difficult to identify.

**Next step / acceptance:** Distinguish type mismatch from unsupported backend
representation. Add a negative fixture for a still-unsupported layout and
assert that its diagnostic identifies the capability and affected type, while
real type mismatches continue to report their differing types.

### F14 — Compiler usage text advertises only Ny input files

**Status:** Open discoverability issue; low priority.

**Evidence:** `nilcompiler --help` still prints
`<input1.ny> [<input2.ny> ...]` in its usage examples even though the driver
accepts `.ny`, `.matrix`, and `.mat` together. The
[driver help text](../../nilcompiler/src/main.cpp) confirms the omission.

**Next step / acceptance:** Show language-neutral input placeholders and list
the supported source suffixes. Verify the displayed examples work for both
frontends without suggesting a separate Matrix compiler is required.

### F15 — An imported language changed the caller's diagnostic rendering

**Status:** Fixed for explicit-input renderer selection; regression checks
passed. Per-diagnostic source provenance remains open.

**Evidence:** The full CTest run after adding the Matrix standard-library page
found two Ny rejection fixtures whose diagnostics changed to Matrix style and
type vocabulary. They still rejected the same invalid programs, returned an
error, and emitted no artifact. The
[driver](../../nilcompiler/src/main.cpp) previously selected Matrix rendering
when *any* parsed unit used Matrix, including transitive standard-library
dependencies. A Ny caller importing a newly Matrix-authored implementation
therefore changed diagnostic language without changing its own source.

The current patch selects this fallback renderer from explicit primary inputs.
That isolates ordinary Ny callers from a dependency's source language, but it
does not determine which page actually produced each error when several pages
are checked together. The shared checker diagnostic carries a line number
without a file or column. Matrix rendering can consequently show `<input>`
instead of a navigable source location; a build with mixed explicit inputs
still has only one global renderer choice.

**Verification:** Four cases in the
[Matrix execution suite](../../tests/matrix/run_execution_tests.py) cover Ny
and Matrix callers with opposite-language dependencies through source-only and
binary-only imports. They check exact diagnostic vocabulary, failure exit,
empty stdout, and preservation of an existing output artifact. Both original
Ny rejection fixtures pass unchanged and confirm no new artifact is emitted.

**Next step / acceptance:** Carry file identity and start/end positions through
the shared AST/checker diagnostic path, as outlined in
[the diagnostic design](diagnostics-and-analyzers.md). Exercise errors in both
callers and imported pages, including mixed explicit inputs; render each error
using its originating language and valid source span without guessing a file.
This attribution work is separate from F13's unsupported-layout wording.

## Stable ordering of parallel data

### F16 — Value sorting does not preserve a shared order across 3D attributes

**Status:** Implemented and verified for integer/floating index ordering and
the six exercised scalar gather element types.

**Evidence:** The existing
[sorting library](../../nilstd/src/core/sorting.ny) sorts or returns
scalar values. It does not return their original positions. Sorting a depth
array alone therefore cannot reorder parallel position, object-ID, color, or
other attribute arrays while preserving the association between their rows.
Stable value sorting by itself does not supply this missing index mapping.
For example, keys `[5, 2, 5]` need ascending indices `[1, 0, 2]`; the two equal
keys retain their original relative order. Descending order should be
`[0, 2, 1]`, preserving that same tie order rather than reversing it.

The focused addition is `stable_sort_indices_i32(keys, descending)` and
`stable_sort_indices_f64(keys, descending)` in the Matrix
[index-ordering module](../../nilstd/src/core/sorting_indices.matrix)
under `ny.lang.core`, returning fresh
`array<i32>` index permutations without changing the keys. Equal keys are
stable; positive and negative zero compare equally. Floating NaNs sort last
in both directions, retaining their original relative order. This explicit
policy initially belonged to the new API; F17 separately tracks its deliberate
adoption by the existing numeric value-ordering APIs.

`try_gather<T>(items, indices) -> Option<array<T>>` in
[the checked-array module](../../nilstd/src/collections/array_checked.matrix)
applies an index order to any supported element type. Duplicates and subsets
are valid. Any invalid index yields `None`; the entire index array is checked
before result storage is created. Empty indices yield `Some` containing a
fresh empty array, including for empty input. Neither input is modified.
The result has fresh array storage with shallow element copies, not a promise
of recursive cloning for reference-containing elements.

**Verification:** An independent Python stable-sort oracle passed
48 ordering cases on all six execution routes. It covered lengths
`0, 1, 2, 3, 7, 16, 17, 31, 32, 33, 127, 257`, both directions, duplicate
integer extrema, and floating NaNs, infinities, signed zeros, and fractions.
The local scratch report is `build/ordering-work/oracle-report.json`; this is
development evidence in addition to the permanent fixtures. No new frontend or
ABI blocker arose in that implementation.

The permanent [Ny consumer](../../tests/language/stable-index-ordering.ny) and
[Matrix consumer](../../tests/language/stable-index-ordering-matrix.matrix)
passed all **12 route slots**: textual/binary NIL, both bundle forms, LLVM JIT,
and LLVM AOT for each language, with no skips or expected failures. They check
ascending/descending permutations, tie stability, signed zero, infinities,
NaNs, empty/singleton arrays, and unchanged input storage. Gather checks cover
all six scalar types, duplicates/subsets, invalid negative/extreme/one-past
indices, empty gathers, aliased inputs, and independent result storage,
including `Option<array<f64>>` and `Option<array<text>>`. Literal depth, draw-ID,
and material expectations verify that one stable order keeps parallel scene
attributes aligned, with NaNs last.

**Next step / acceptance:** Retain these route checks and repeat source-only
and binary-only SDK consumption on publication of the real Matrix library.
Keep this proof scoped to these APIs rather than claiming aggregate-array
support or general comparator-based sorting. F17 records the separate numeric
value-ordering policy change and its verification.

### F17 — Numeric floating ordering lacked a consistent NaN policy

**Status:** Implemented and source-verified for the numeric APIs described
below. The historical reproducer is retained as evidence of the original
behavior; installed-SDK checks are a separate verification scope.

**Evidence:** A 2026-10-15 temporary consumer created a NaN with the `math.sqrt`
intrinsic applied to `-1.0` and used the then-existing
[comparison](../../nilstd/src/core/ordering.ny) and
[sorting](../../nilstd/src/core/sorting.ny) functions. The same
results were reproduced on the VM, LLVM JIT, and LLVM AOT before the numeric
value-ordering change:

| Operation | Observed result |
| --- | --- |
| `compare_f64(NaN, 1.0)` | `ordering.equal` |
| `compare_f64(1.0, NaN)` | `ordering.equal` |
| `compare_f64(NaN, NaN)` | `ordering.equal` |
| `sort_f64([2.0, NaN, 1.0])` | `[2.0, NaN, 1.0]` |
| `is_sorted_f64` on that result | `true` |

Both less-than and greater-than comparisons are false for an unordered NaN
operand, so the former `compare_f64` fell through to equality. The small-array
insertion sort and adjacent-order check likewise did not establish an order
across the NaN. This was shared library policy, not evidence of a VM/native
discrepancy or incorrect IEEE floating comparison in the compiler.

**Current resolution:** Retain the public names and adopt an explicit numeric
library order. `compare_f64` places NaNs above numbers, treats two NaNs as equal,
and treats positive and negative zero as equal. `sort_f64` and `sort_f64_desc`
use stable index ordering with NaNs last in both directions; ties retain their
original order. Descending NaN-last order therefore is not a simple reversal
of the ascending result. Raw IEEE operators retain their existing behavior.

`insertion_sort_f64`, `is_sorted_f64`, and `binary_search_f64` share the
ascending NaN-last policy. `min_f64` selects a numeric minimum when any number
is present and otherwise the first NaN; `max_f64` selects the first NaN if any
is present. Ties preserve the first encountered value, including its zero
sign. Empty reductions keep their `None` contract. `sum_f64` and `average_f64`
retain ordinary arithmetic propagation; this work does not filter NaNs out
of reductions.

**Verification:** An independent Python value-ordering oracle passed 48 cases
on all six routes, covering lengths through 1025, repeated equal values,
signed zeros, NaNs, infinities, and input/return alias behavior. The local
development report is `build/ordering-work/value-oracle-report.json`.

The permanent [Ny consumer](../../tests/language/numeric-value-ordering.ny) and
[Matrix consumer](../../tests/language/numeric-value-ordering-matrix.matrix)
passed all **12 source-route slots** across textual/binary NIL, both bundle
forms, LLVM JIT, and LLVM AOT. They cover both comparison argument orders,
NaN searches, orderedness, min/max
selection, mixed finite/NaN arrays, repeated NaNs, signed zeros, infinities,
and lengths around the former small-array threshold. They are registered in
the six-route CTest matrix and the
[installed SDK consumer suite](../../scripts/check-sdk-routes.py).

**Next step / acceptance:** Keep stable ascending/descending value order and
original-array/return aliases in the permanent route checks. On SDK
publication, repeat consumption through source-only and binary-only libraries;
source-route evidence does not by itself certify those installed artifacts.

### F18 — Numeric quicksort degenerated on large runs of equal keys

**Status:** Numeric-sort implementation and focused execution/comparison-growth
checks passed. The subsequent text-sort extension is recorded under F19.

**Historical evidence:** In the earlier
[sorting library](../../nilstd/src/core/sorting.ny),
`sort_i32` and `sort_f64` selected quicksort when the input length exceeded 16.
For an all-equal numeric input, every partition comparison `arr[j] <= pivot`
succeeded, placing the pivot at `high`. The recursive call therefore processed
`n - 1` elements, then `n - 2`, and so on. This gave quadratic comparison
work and linear recursive depth for that case, despite the median-of-three
pivot selection. This conclusion follows from the implementation; no timing
measurement or observed stack failure is claimed.

Repeated depths and repeated integer grouping keys are plausible 3D workloads,
so this is relevant beyond random-input sorting. F16's separate bottom-up
stable merge implementation avoids recursive partitioning; its permanent
fixtures already exercise 257 equal integer keys. That size smoke alone is
not a measured comparison bound for the value-sorting APIs.

**Current resolution:** Route `sort_i32`, `sort_f64`, and their descending
variants through Matrix stable index ordering. Gather the ordered values into
temporary storage before writing them back to the original array, preserving
both caller-visible mutation and the returned array's alias identity. The
intended bound is O(n log n) ordering work and O(n) auxiliary storage, with no
comparison callback API. The named insertion-sort entry points retain their
O(n²) algorithm; this is not a claim that every sorting function changed.

**Verification:** A test-only
[VM execution observer](../../tests/tools/vm_execution_metrics.cpp) counts
executed `CMP_*` instructions, total instructions, and peak VM call depth
through the ordinary stepping API. It does not rewrite or instrument library
source. The [numeric complexity harness](../../tests/tools/numeric_sort_complexity.py)
passed **32 profiles**: i32/f64 × ascending/descending × all-equal,
duplicate-heavy, sorted, and reverse-sorted patterns × lengths 256/512. Each
consumer also checks exact values, mutation, and returned/shared aliases.

Every current profile had maximum call depth **5**. Doubling the input grew
executed comparisons by **2.150–2.190×**, below the deliberately generous 3×
regression bound. Counts include linear input setup and verification; they
are not isolated sort-comparison counts or native timing measurements.

As an optional historical control, the harness restored `sorting.ny` from
revision `e30437391c1471cf923124d21ce5ee0799dd273d` in a temporary library copy.
For equal i32 keys, lengths 256/512 produced call depths **258/514** and
comparison counts **68,358/267,782** (about **3.917×** growth), violating both
guards. Current and historical consumers still passed their value/alias
checks. The local report is `build/numeric-ordering-work/complexity-report.json`.
The Git-history control is optional; the regular CTest has no Git dependency.

Direct-file imports of `ny.lang.core.sorting` also now declare their trait,
Option/Result, and Matrix helper dependencies, rather than relying on package
import order. Direct leaf-import consumers passed all **six checks** across
Ny/Matrix and VM/JIT/AOT.

**Next step / acceptance:** Retain the whole-program comparison-growth and
bounded-depth regression alongside the permanent six-route value checks.
The guard permits alternative bounded algorithms without depending on a
private comparator's name. Keep the observer out of installed tools, preserve
F17's floating policy, and report installed-SDK evidence separately.

### F19 — Text sorting inherited quadratic partitioning and lacked native ordering

**Status:** Stable text implementation and native ordered comparisons are
implemented and source-verified. Installed-SDK checks are a separate scope.

**Historical evidence:** [The text sorting functions](../../nilstd/src/core/sorting.ny)
selected `quicksort_text_range` for more than 16 elements. Its `<= pivot`
partition had the same all-equal `n - 1` recursive reduction described in F18,
implying quadratic key comparisons and linear recursive depth by inspection.
No historical elapsed-time or stack-failure observation is claimed.

A direct Ny probe of `"apple" < "banana"` succeeded on the VM but was rejected
by both LLVM JIT and AOT with `pointer-valued comparisons are not implemented
for CMP_LT`. This concerned ordered text comparison; equality already had
its own [fixture](../../tests/language/native-unsupported-text-comparison.ny).

**Current resolution:** `sort_text` and `sort_text_desc` use the shared Matrix
stable merge implementation, preserving the original array and returned
aliases. `stable_sort_indices_text` adds an unchanged-key permutation API,
including stable equal-content ties in either direction. The bound is
O(n log n) key comparisons and O(n) temporary array storage; each text
comparison also depends on string length. Explicit insertion sort, reverse,
search, sortedness, and consecutive-duplicate removal retain their contracts.

Native `<`, `<=`, `>`, and `>=` now compare text contents using the sign of
`strcmp`, matching the VM's unsigned-byte lexicographic order on NUL-free
text. There is no locale collation or Unicode normalization. Only two typed
text values enter this path; existing typed-pointer and scalar predicates
remain separate. Embedded NUL remains outside the native text contract.

**Verification:** The [comparison consumer](../../tests/language/text-comparison-runtime.ny)
passes all six routes, covering literal/parameter/returned/indexed values,
independent allocations, UTF-8, prefixes, supported control bytes, and empty
array reads. Strict native NIL validation passes 177 rejected cases and 20
accepted controls, including 96 new mixed-value or unsupported comparison
cases. Pointer, floating-point, existing text equality, escape parity, and
aggregate rejection regressions pass.

The VM [complexity regression](../../tests/tools/numeric_sort_complexity.py)
now passes 52 profiles, including 20 text cases for equal, duplicate-heavy,
sorted, reversed, and 256-byte common-prefix keys. All text cases have peak
call depth 5; doubling input from 256 to 512 grows whole-program comparison
instructions by at most 2.199×. These counts include setup and verification
and do not measure bytes inspected by string comparison or native timings.
The local report is `build/text-ordering-work/sort-complexity.json`.

The paired [Ny](../../tests/language/text-value-ordering.ny) and
[Matrix](../../tests/language/text-value-ordering-matrix.matrix) consumers pass
all 12 source-route slots. They cover independent expected values and stable
index permutations, 2048 equal strings, merge-boundary sizes, aliases and
growth, 448-byte common prefixes, and text retained across helper returns
and two rounds of 1600 × 1024-element integer-array allocation churn.

**Next step / acceptance:** Retain Ny/Matrix value and stable-index consumers,
including aliases and dynamically allocated text surviving allocation churn.
Repeat installed source/binary consumption on SDK publication. Locale-aware
collation and general comparison callbacks remain separate future APIs.

### F20 — Ny silently consumes unsupported escapes, corrupting whitespace helpers

**Status:** `\f`/`\v` source and NIL decoding repaired and source-verified;
diagnostics for other unsupported Ny escapes remain an open follow-up.

**Evidence:** Ny's source lexer decoded `\t`, `\n`, and `\r`, but discarded
the backslash from `\f`, `\v`, and `\q`, producing `f`, `v`, and `q` without
a diagnostic. The existing [whitespace helpers](../../nilstd/src/text/string_utils.ny)
use `\f` and `\v`, so a VM probe reported `is_whitespace("f")` and
`is_whitespace("v")` as true while rejecting actual form-feed and vertical-tab
bytes. `split_whitespace("five velvet")` produced `i`, `e`, `el`, `et`.
The old text fixture used the same unsupported spellings, masking the defect.
Ny VM and native JIT agree on the escape-decoding error; it is not an ordering
backend discrepancy. Scratch evidence is in
`build/text-ordering-work/friction-probes/report.json`.

Matrix quoted literals deliberately have
[no escape syntax](types-and-text.md#ordinary-text-has-no-escape-syntax); `\n` remains
two bytes there, while named `newline` and `tab` produce control characters.
That documented difference is not a Matrix decoder defect.

**Current resolution:** The [Ny lexer](../../nilcompiler/src/lexer.cpp)
now decodes `\f` and `\v`. The [NIL writer](../../nilcompiler/src/codegen.cpp)
escapes those bytes, and the [textual NIL reader](../../nilcompiler/src/nil_loader.cpp)
decodes them. Binary NIL already stores the raw string bytes. Matrix's lexer
and raw-string semantics are unchanged.

**Verification:** The paired [Ny](../../tests/language/text-whitespace-escapes.ny)
and [Matrix](../../tests/language/text-whitespace-escapes-matrix.matrix)
consumers pass all 12 source-route slots. Literal U+000B/U+000C bytes serve as
independent expectations; spelling both sides with escapes would repeat the
original blind spot. Tests cover `is_whitespace`, `is_blank`, trim variants,
`split_whitespace`, intact `five velvet` words, and literal backslashes that
must survive exactly one decoding pass. Matrix raw `\f`/`\v` literals remain
two-byte strings. Both consumers are registered in the installed SDK suite.
The older Matrix execution suite's Ny path example also expected lost
backslashes. Its Ny source now uses doubled backslashes and matches the
Matrix path value; the execution fixture and its explanation were corrected.

**Next step / acceptance:** Retain the independent byte oracles and installed
source/binary checks. Define the supported Ny escape set and diagnose unknown
escapes at their source location instead of silently changing literal content.

### F21 — Uninitialized Ny locals fail after source checking

**Status:** Source diagnostic implemented on the November 26 hardening branch;
broader validation and SDK/platform qualification are recorded in the
[hardening notebook](../../notebook/2026-11-26-language-library-hardening.md).

**Evidence:** `let blank: text` followed by `println(blank)` compiles to textual
NIL with an uninitialized `LOAD_LOCAL`. Execution reports `Local not found`,
while native compilation reports `Undefined local blank`. This is not an
implicit empty-text initializer. The minimal probe is retained at
`build/text-comparison-agent/default-local.ny`. Array default/out-of-range text
reads are a separate supported behavior and do return empty text.
Matrix requires an initializer and rejects the corresponding declaration with
`expected 'is' before the value, found 'say'`; the Ny probe does not establish
an equivalent Matrix runtime gap.

**Implementation:** A shared lexical must-analysis diagnoses the read during
source checking and identifies its declaration line. Focused source/analyzer
rejections and Ny/Matrix execution controls cover branches, loops, early exits,
short-circuiting and fault/recover paths. Direct NIL still has independent
native admission checks. This does not infer effects of calls or alias writes.

## STL completeness audit — 2026-10-15

This inventory is a source review, not new runtime verification. Active SDK
sources, experimental sources, and opt-in packages are different scopes.
Existing VM fixtures and successful SDK packaging do not certify every API
on the native routes. The ordering below favors the 3D validation consumer.

| Priority | Gap | Evidence and proposed scope |
| --- | --- | --- |
| 1 | Native application-data storage | F07 now implements exact declared non-class records, enum/choice elements and nested arrays with finite supported schemas, including concrete generics and shared child identities. Class/reference elements and initialized recursive nominal schemas now have separate F07 storage contracts. `f32` now has scalar conversion/arithmetic and four-byte native array storage contracts; foreign ABI and other opt-in numeric boundaries remain separate. |
| 2 | Predictable buffers | [`vec.with_capacity`](../../nilstd/src/collections/vector.ny) now reserves real backing storage without changing logical length; `capacity()` reports reserved slots. Resizing, fresh clone/subrange and append-range operations, and checked slices/views remain gaps. A type-checker recognition of `resize` is not an implemented library contract. |
| 3 | Collections that scale | [`HashMap`](../../nilstd/src/collections/hash_map.ny) now uses buckets and collision chains; [`queue`](../../nilstd/src/collections/queue.ny) uses a ring buffer with O(1) dequeue and amortized O(1) enqueue. Focused fixtures cover growth, collisions, wraparound and aliases. [`map`](../../nilstd/src/collections/map.ny) still uses linear storage; a deque API and measured performance benchmarks remain work. HashMap removal remains O(n), and collisions can make lookup linear. |
| 4 | Strict serialization | The former NyData parser could return partially parsed objects/lists at EOF, skip child errors, and return a first value without validating the remaining input. Add checked parsing, source locations, input/depth limits, and malformed-input fixtures. The old experimental JSON module also lacked Unicode correctness. Superseded by F67 and the shared NILData engine. |
| 5 | Numerically robust math | F27 adds scaled norms, checked normalization, and finite-value helpers to [`vec2`/`vec3`](../../nilstd/src/math/vector.ny). Interpolation and relative-plus-absolute comparison remain gaps; existing `approx_eq` uses absolute tolerance. Dot/cross products and squared lengths still use ordinary arithmetic. |
| 6 | Reusable sequence algorithms | `vec.map`, `vec.filter`, and container-specific iterators exist. A common iterator contract, sequence zip/fold/chunks/windows, and comparator/key-based sorting remain gaps. Existing stable numeric/text sorts and checked copy/fill/gather should be reused. |
| 7 | Asset binary and text utilities | Extend checked integer binary helpers with floating-point encoding and cursor readers. Add an efficient text builder, formatting, and explicitly defined UTF-8 operations; current text utilities are predominantly byte/ASCII based. The experimental builder currently concatenates on append, so promotion alone would not provide amortized growth. |
| 8 | IO and independent state | Complete buffered/exact stream helpers, directory/metadata/temp-file operations and native IO parity. Add independent seeded RNG instances alongside the current global generator. Existing secure whole-file byte APIs already have narrow native evidence. |

The [engine math package](../../packages/ny.engine/src/math.ny) already
contains matrix, projection, and camera-transform code; its quaternion API
needs further work. Qualify and complete that package instead of adding a
second incompatible matrix implementation to the STL. General-purpose
vector correctness belongs in the shared math foundation.

Broader missing shipped capabilities include subprocess management,
network/TLS and database execution providers, general threads/channels/locks,
calendar/duration APIs, cryptography/CSPRNG, and compression. Some have
experimental declarations or implementations, which is not a supported SDK
contract. Language-level `parallel_map` already exists; HTTP/SQL builders,
Base64/hex, CRC, path helpers, and basic file APIs also already exist.

### Validation consumer evidence needs a refresh

The current `/Incubator/Execute/Validation/ny-3d-validation` source differs
from its recorded baseline. Its current scene/procedural sine tables each
contain 400 entries while indexing modulo 512, and scene hierarchy code adds
Euler angles instead of composing rotations. The scene-player oracle still
checks older translation/scale behavior. These are consumer source-review
findings, not reproduced STL/compiler regressions. Repair and independently
verify the current consumer before using it as evidence for new math work;
do not relabel historical baseline results as current-source results.

## Framework identity and layout checkpoint — 2026-10-15

The checkout is now `exec-nil-framework`. Component directories (`nilcompiler`,
`nilinterpreter`, `nildebugger`, `nilassembler`, `nillinker`, `nillsp`, `nilschema`,
`nilagent`, `nilaix`, `nilstd`, and `packages`) live directly under its root.
`ny` and `matrix` are language entry points; `vscode` contains the editor
extension. The `code` and `ext` wrapper directories are removed.

The SDK helper publishes to `<checkout>/sdk`, with source libraries in `nilstd`
and compiled modules in `nillib`. Linux runtime artifacts are `libnil.so` and
`libnil.a` under `nillib/native`; native AOT still selects the static companion.
The new `nil.sdk.v1` manifest seals both runtime forms and validates the shared
ABI in an isolated process. Build work remains under `build`, including retained
pre-move artifacts; old absolute-path CMake caches must not be reused.

Ny/Matrix language names, file extensions, `ny.lang.*` imports, NIL wire formats,
and `nyrt_*` ABI symbols remain unchanged. The VS Code extension retains its
installed identity and `ny.*` configuration keys; public tool discovery now
uses the NIL names. Canonical build/import settings use `NIL_*`, with supported
`NY_*` fallbacks when the canonical value is absent.

The remote Git repository has not been renamed. Renamed local release assets
identify `NIL Framework` and use `nil-sdk-*`; importer compatibility for those
assets requires separate verification before publishing them. Source, SDK,
consumer-route, and editor evidence for this change is retained under
`build/rebrand-work` and `build/vscode-host-smoke`.


## Reflection, analysis, and database checkpoint — 2026-10-15

Public imports now use `nil.std.*`, with `ny.lang.*` retained as aliases.
The namespace root is omitted from `nilstd/src`, `tests`, `native`, and
`experimental` folder paths. Installed source families are under `nilstd/core`,
`nilstd/reflection`, etc.; compiled families use `nillib/core.nil`, etc.

The first [analysis API](../../docs/analysis-api.md) runs shared parser and
semantic checks on current editor buffers without code generation or execution.
The VS Code client adds cancellable live checks and version-guarded fixes. The
first reflection library exposes declaration/annotation values and generated
snapshot modules; it does not yet expose semantic references or mutable ASTs.
SQLite and PostgreSQL now use a shared context-owned VM/native provider behind
`nil.std.db`. See the [provider contract](../../docs/standard-library/database.md).

### F22 — Semantic reflection needs references and control flow

**Status:** Open limitation, with declaration snapshot foundation implemented.

Compiler scopes and inferred types exist internally, but there is no stable
public use-to-declaration map, control-flow graph, or plugin callback host.
Guessing unused variables from identifier spelling would produce false results
under shadowing and imports. Keep default rules to real parser/type-checker
findings and verified formatting fixes until those semantic queries exist.
The standalone Matrix analyzer example proves language-authored inspection on
VM/native routes; it is an explicit program, not an automatically sandboxed plugin.

### F23 — Textual includes cannot provide trustworthy editor spans

**Status:** Open limitation; misleading locations withheld by analysis.

The Ny preprocessor flattens `@include` text without a source map. Function
ownership now supplies source paths for shared checker diagnostics, improving
F15, but included text can shift lines and change ownership. Analysis suppresses
spans and reflected line numbers for affected units. Older ownership/contract
checks without source provenance remain unlocated for multi-file compilations.
Next: propagate original file/byte spans through preprocessing, AST nodes, and
all checker contracts instead of inferring provenance from the final line number.

### F24 — Reflection formatting exposed missing native conversion intrinsics

**Status:** Formatter fixed; checked i64 parsing now has native support;
broader conversion parity remains open.

A pure Matrix diagnostic formatter using `Convert.char_to_i32`,
`Convert.i32_to_char`, and `Convert.to_hex_padded` compiled and ran in the VM but
failed native lowering. The shipped helper now uses portable text operations
and small Ny control-character constants. The paired Ny/Matrix fixtures exercise
UTF-8, quotes, backslashes, control escaping, and declaration values through all
six routes. Do not infer native support for every `Convert` intrinsic from this.

The v1 library pass also found that `Convert.try_to_i64` succeeded in both
interpreted frontends but failed LLVM lowering. Native support now constructs
the existing `Result<i64, text>` with the correct payload width and managed
error text. VM/native integer parsing shares one implementation; paired
fixtures and direct ABI tests pin signed extrema, invalid input and exact
errors. See the [checked integer-conversion contract](../../docs/standard-library/integer-conversion.md).

### F25 — Fully qualified enum patterns silently miss matching values

**Status:** Fixed for checked statement and expression patterns in Ny and Matrix.

**Original evidence:** With `import nil.std.core`, construct `Option.Some(9)` as
`Option<i32>`. A match arm written `nil::std::core::Option::Some(value)` did not
run; `Option.Some(value)` did. A following print executed and the program exited
zero. The legacy-qualified `ny::lang::core::Option::Some` spelling had the same
problem in shared enum-pattern lowering.
The minimal reproducer is retained in `build/std-namespace-work/qualified-match.ny`.

**Resolution:** The shared checker resolves pattern owners and retains their
declaration identity. Construction and matching now use the same canonical
runtime tag, while preserving the standard `Option`/`Result` tags required by
runtime providers. Matrix value-position `consider` patterns also accept
qualified paths and bind their payloads through the shared checker. Unknown
owners, missing variants, and patterns for the wrong target enum are rejected
during source checking, including `--analyze`.

**Verification:** Paired [Ny](../../tests/language/qualified-enum-patterns.ny)
and [Matrix](../../tests/language/qualified-enum-patterns-matrix.matrix)
consumers cover canonical and legacy namespaces, qualified construction,
statement and expression matches, guards, payload and unit variants, and user
enums through all six routes and both standalone assembler/linker pipelines.
The [rejection contract](../../tests/tools/qualified_enum_contract.py) checks
invalid owners/variants and target types in ordinary compilation and analysis.
Both positive consumers are registered for installed source/binary checks.

### F26 — Database results need richer values and resource ergonomics

**Status:** Initial text/NULL provider implemented; extensions planned.

The first shared provider binds text/NULL parameters, exposes checked result
access, bounds retained results, and closes resources with execution context
teardown. Future work includes typed numeric/date/binary bindings, explicit
statement objects, streaming, transaction helpers, connection pooling, and
schema/SQL-aware completion. PostgreSQL currently supports POSIX numeric-host
or private Unix-socket connections; SQLite and PostgreSQL capability depends on
available runtime client libraries. Provider errors do not echo credentials or
SQL values. Result-limit failure is not a transaction rollback guarantee.

### F27 — Vector normalization lost finite directions at extreme magnitudes

**Status:** Fixed for the paired Ny/Matrix source fixtures; public contract
documented in the [vector reference](../../docs/standard-library/math-vectors.md).

**Evidence:** `vec2.new(3 * scale, 4 * scale)` with `scale = pow(10.0, 200.0)`
returned infinite length and a zero normalized vector. At `pow(10.0, -200.0)`,
the squared length underflowed to zero, so `normalize()` returned the original
tiny vector. Both defects reproduced on all six execution routes. The old
math fixture only exercised ordinary vector magnitudes.

**Resolution:** Matrix-authored `hypot2`, `hypot3`, and `is_finite` helpers
provide shared scaled norms and scalar classification. Existing vector
`length()` methods use the new helpers. `vec2` and `vec3` add `is_finite()` and
`try_normalize() -> Option<vecN>`. Checked normalization divides each component
by the largest magnitude before computing the unit direction. It accepts
finite nonzero vectors even when their unscaled length overflows, including
subnormal inputs whose reciprocal would overflow. Zero, NaN and infinity
return `None`. `normalize()` preserves zero inputs and now consistently
preserves non-finite inputs; previously their results could mix zeros and NaNs.

**Verification:** [Ny](../../tests/language/vector-norms.ny) and
[Matrix](../../tests/language/vector-norms-matrix.matrix) consumers pass all
12 source-route slots. Independent coordinate expectations cover Pythagorean
directions, large/tiny normal values, the smallest subnormal, unrepresentable
lengths, signed zero, non-finite components, and preservation of input aliases.
Native `Option<vec2>` and `Option<vec3>` work for these fixtures; this is not a
blanket claim about arbitrary aggregate enum payloads. The fixtures are also
registered for installed source/binary consumption.

**Remaining limits:** These approximate norms are not correctly rounded.
Rounding near the upper finite boundary can produce infinity even for a
representable mathematical norm; checked normalization remains finite.
Squared lengths, dot/cross products and distance's initial subtraction can
still overflow. F29 removes the standard RNG's aggregate-global native blocker
and adds independent state; this does not add general native aggregate-global
support. Relative/absolute comparison and interpolation remain future work.
Probes and route evidence are under `build/math-library-work`.

### F28 — Scientific notation needs a source-language contract

**Status:** Implemented in both frontends and shared NIL decoding.

**Evidence:** The numeric literal `1.0e200` is not accepted by either Ny or
Matrix. Ny treats the exponent suffix as an undefined identifier; Matrix
reports `expected a statement, found 'e200'`. The vector fixtures therefore
construct extreme magnitudes with `pow`, including `pow(2.0, -1074.0)` for the
smallest subnormal. Minimal probes are in
`build/math-library-work/literal-probes`.

**Resolution:** Decimal literals accept `e`/`E`, an optional exponent sign,
and mandatory exponent digits. The exponent makes the value `f64`, even without
a decimal point. Hexadecimal `e`/`E` digits retain their integer meaning.
Shared locale-independent conversion accepts finite normal/subnormal values,
rejects overflow and nonzero values rounding to zero, and accepts exact zero
with arbitrarily large exponents. Validation runs before lowering and in editor
analysis, including numeric match patterns and unchecked compilation. The VM,
NIL validator and LLVM backend use the same conversion. Preprocessing preserves
exponent tokens without hiding neighboring range macros. Editor highlighting
and word selection include the complete signed exponent.

**Verification:** Paired [Ny](../../tests/language/scientific-literals.ny) and
[Matrix](../../tests/language/scientific-literals-matrix.matrix) fixtures cover
inferred types, globals, arrays, statement/expression matches, signed zero,
maximum finite values, normal/subnormal boundaries and ordinary/hexadecimal
literals through all six routes and both assembler/linker pipelines. The
[negative contract](../../tests/tools/scientific_literals_contract.py) checks
malformed/range diagnostics in both languages, editor analysis, all compilation
modes, unchecked builds, and preservation of an existing output artifact.
Parser, lexer, preprocessing and NIL-loader tests cover token boundaries and
direct textual/binary NIL. Textual NIL retains its existing `.5` and `1.`
mantissas; source syntax still requires digits on both sides of a decimal point.

### F29 — Random state blocked native code and range promises exceeded the implementation

**Status:** Fixed for the scoped random API; its distribution contract is
explicit in the [random-generator reference](../../docs/standard-library/random.md).

**Evidence:** The global RNG's aggregate state lacked native global metadata,
preventing the existing broad math fixture from compiling natively. Floating
ranges accepted NaN/infinite endpoints, overflowed when subtracting opposite
finite extremes, and could round to the excluded upper endpoint for adjacent
values. The integer sampler's comment incorrectly claimed unbiased full-i32
coverage: two consecutive MINSTD draws are determined by one of only
2147483646 states, fewer than the 2^32 possible i32 outputs.

**Resolution:** Scalar global storage preserves the original sequence and uses
the existing native global contract. Matrix-authored `random_generator` adds
constructor/reseed, scalar draws, bounded draws and explicit cloning. Every
step normalizes state before multiplication, including public-field edits.
Assignment shares state; cloning allocates independent state at the same
position. Floating bounds must be finite; equal finite bounds preserve their
minimum without advancing state. Overflowing spans use weighted endpoints,
and rounded results outside the half-open interval return the minimum.
Integer sequences and rejection behavior remain compatible, with unsupported
uniformity/full-domain claims removed.

**Verification:** Paired [Ny](../../tests/language/random-generators.ny) and
[Matrix](../../tests/language/random-generators-matrix.matrix) consumers check
independently computed modular-exponentiation sequences, extreme seed
normalization, aliasing/cloning, global/instance isolation, inclusive integer
bounds, a rejection requiring four draws, and finite/adjacent/subnormal floating
intervals. Negative cases cover both APIs and languages. The broad existing
`math-runtime` fixture now runs through all six routes with unchanged output.
The new fixtures and broad math consumer are registered for installed source
and binary-library imports, including assembler/linker pipelines.

**Remaining limits:** MINSTD is deterministic and non-cryptographic; separately
owned streams are not a statistical independence guarantee. Wider-state and
uniform full-width sampling remain future work. The global integer-range
wrapper uses a temporary record; reusable instances avoid that allocation.
General native aggregate globals remain unsupported. Audit oracles and route
evidence are under `build/random-library-work`.

### F30 — Large integer expressions can narrow before an i64 argument conversion

**Status:** Literal-range and mixed-integer-array fixes implemented; contextual
typing and Matrix's universal `number` default remain open.

**Evidence before the fix:** Passing `-9223372036854775807 - 1` to an `i64` parameter produces
zero on both frontends and all six routes. The emitted NIL performs `NEG i32`
and `SUB i32` before the call. The generator's normalization was correct; its
test had constructed the wrong seed. Oversized bare literals are accepted
without a width diagnostic, and the outer parameter type does not widen inner
arithmetic. A small-literal array also infers `array<i32>` in Matrix rather than
using an enclosing `array<i64>` annotation to widen its elements.

Independent Ny/Matrix probes also show `2147483647 + 1` (Matrix `plus`)
wrapping to `-2147483648` before conversion into an i64 destination/parameter.
Binding the first operand as i64 produces `2147483648` on every route. Matrix's
unannotated arithmetic therefore does not yet follow the intended wider
`number` default. Its type reference now states the actual distinction between
declared types and inferred literal expressions. The probe sources, NIL and
12 successful route executions are in `build/random-library-work/width-probes`.

**Resolution:** [NIL-0007](../../docs/design/NIL-0007-integer-literal-widths.md)
defines shared range-aware inference: decimal literals use `i32` when
representable and `i64` otherwise. Signed boundary literals represent both
minimum values directly. Hexadecimal masks through `0xFFFFFFFF` retain their
historical `i32` width; larger supported hexadecimal values use `i64`. Values
outside the signed 64-bit carrier range fail before artifact output, including
unused/default expressions, editor analysis and unchecked compilation.
Mixed `i32`/`i64` arrays now infer `array<i64>` in either element order,
including elements supplied by typed variables. Array types remain invariant.
The original large-literal expression now constructs the intended i64 minimum.
This repairs the existing `abs_i64` guard in `nil.std.core`: the old SDK
panicked for zero and returned the unchanged minimum value for overflow.
The baseline reproducer is under `build/integer-width-work/abs-baseline`.

**Verification:** Paired
[Ny](../../tests/language/integer-literal-widths.ny) and
[Matrix](../../tests/language/integer-literal-widths-matrix.matrix) fixtures cover
integer boundaries, globals, nested calls, both match forms, wide array values,
explicit narrowing, retained wrapping behavior and core `abs_i64` results.
Separate paired overflow fixtures require `abs_i64` to reject the signed
minimum on every enabled execution route. The
[contract runner](../../tests/tools/integer_literals_contract.py) checks invalid
source literals and existing-artifact preservation across compilation modes,
editor diagnostics, array invariance, and the type-checking-disabled flag.
Fixtures are registered for all six routes, standalone assembler/linker
pipelines and installed source/binary-library consumption.

**Remaining context / workaround:** To widen arithmetic on small operands,
bind one operand as `i64` in Ny or `number` in Matrix before the operation.
For example, `(2147483647 as i64) + 1` retains the wider result. The signed
minimum itself can now be written directly in either language.

**Next step / acceptance:** Decide broader contextual inference and Matrix's
intended universal `number` default separately. Small literals still infer
`i32`, so `2147483647 + 1` still wraps before assignment to `i64`; a parameter
or destination annotation does not change an inner expression's width. A
future change must cover generic identities, mixed-language arrays/calls and
explicit narrow arithmetic, with matching editor and execution evidence.

### F31 — Text substring bounds overflowed before clamping

**Status:** Compatibility fix and checked text-span APIs implemented.

**Evidence:** With the prior SDK, `substring("abcd", 1, 9223372036854775807)`
returns empty text rather than `"bcd"`. Adding start and length wraps before
the bounds check, then the narrowed count is negative. The underlying text
runtime already checks the remaining length safely; the library wrapper
introduced the error. Baseline evidence is in
`build/text-core-work/substring-baseline.json` in the v1 library checkout.

**Resolution:** Validate the start, then compare the requested length with
`size - start`. The existing helper retains its empty/clipped result policy.
Matrix-authored `try_substring` and `try_char_at` add exact checked byte access
as `Option<text>`, including `Some("")` for valid empty spans and `None` for
invalid bounds. They retain `i64` arguments until validation and share the
same public `nil.std.text` identity across frontends and legacy imports.
See the [text-span contract](../../docs/standard-library/text-spans.md).

**Verification:** Paired source fixtures cover whole/empty/end spans, invalid
and extreme positions/counts, UTF-8 byte positions, source preservation,
aliases, returned values and compatibility clamping. They are registered for
all execution routes, standalone assembler/linker pipelines and installed
source/binary libraries.

**Authoring friction:** A Matrix documentation example using
`when Option.Some holding value then say value` fails because `value` is a
reserved binding name, but the diagnostic says it expected `then`. Renaming
the binding to `span` works. A future diagnostic should identify the reserved
pattern binding directly; no grammar change was made in this pass.

### F32 — Floating averages can overflow for finite inputs

**Status:** Fixed for finite-input overflow; severe-cancellation accuracy remains limited.

`average_f64` previously computed `sum_f64(items) / count`. For
`[1e308, 1e308]`, the intermediate sum overflows to positive infinity although
the mean `1e308` is representable. Negative inputs behave symmetrically, and
`[1e308, 1e308, -1e308]` also produces positive infinity instead of a finite
mean. Paired Ny/Matrix probes reproduce these results on all six routes;
sources and reports are under `build/text-core-work/average-overflow` in the
v1 library checkout.

**Resolution:** Accumulate two compensated subtotals. Values of magnitude at
most one retain their scale so subnormal terms survive; larger values use an
exact power-of-two divisor greater than the count, leaving overflow headroom.
Retain the rounding tail when merging the subtotals, restore the original
scale when safe, and clamp the result to the input interval. `sum_f64` is
unchanged. Empty inputs still return `None`; any nonfinite input deliberately
uses the original ordered sum/division path, including its order dependence.

**Verification:** Paired Ny/Matrix fixtures cover finite extremes, repeated
maximum values, cancellation across both subtotals, subnormal ties, aliases
and nonfinite compatibility on all execution routes and installed libraries.
Finite expectations come from exact rational arithmetic on the binary64
inputs. The [averaging contract](../../docs/standard-library/floating-averages.md)
records the algorithm and evidence boundary.

**Remaining numerical limitation:** Compensation is not exact accumulation.
For `[1e100, 1e308, 1.7976931348623157e308, -1e308, -1.7976931348623157e308]`,
the small residual can still disappear, yielding zero instead of a mean near
`2e99`. Do not promise correct rounding, universal ULP accuracy or permutation
invariance. An exact or expanded accumulator is separate future work. There
is no new public API or compiler intrinsic in this fix.

### F33 — Native iteration over an array literal selects an absent iterator

**Status:** Fixed by typed array-expression lowering; the old open status was stale.

Iterating directly over a text array literal prints its values in the VM, but
native compilation names an undefined `__ritual_iter` callee. Both Ny and
Matrix reproduce this on the prior SDK. Indexed traversal of a bound array
using `range`/`repeat while` works and is used by the checked-conversion
fixtures. Minimal programs and the VM/native comparison are preserved under
`build/convert-audit/foreach-literal` in the v1 library checkout.

**Resolution:** The tuple-array implementation retains the iterable's checked
type and evaluates array expressions once before index-based traversal. The
November 20 audit reproduced the original text-array case successfully on the
`7419ac1` development SDK. The expanded tuple-array contract also exercises both
frontends through text/binary NIL, bundles, JIT and AOT: literal and returned
text arrays, one-time evaluation, retained text, wide integers, floating-point
elements and empty returned arrays. All 226 checks pass on that baseline SDK.
This does not add an arbitrary user-defined iterator protocol.

### F34 — Renamed module aliases survive into unresolved function calls

**Status:** Fixed in source; current qualification is recorded in the November 20 notebook.

Ny `namespace words = ny.lang.text` followed by `words::substring(...)`
passes source compilation but emits a call containing the alias name rather
than the actual module owner. The VM reports an unknown function. Matrix's
`read nil.std.text as words` has the same lowering failure when combined with
an ordinary import that makes the function discoverable. These minimal cases
use the existing `substring`, so the checked-span addition did not cause the
failure. Prior-SDK sources and diagnostics are under
`build/text-core-work/friction-repros/namespace-alias.*` and
`baseline-results.json`.

Fully qualified canonical and legacy module names work; the checked-text
fixtures exercise those spellings. Namespace renaming is distinct from the
supported built-in `ny.lang.*` to `nil.std.*` compatibility mapping.

**Resolution:** Identifier nodes retain the exact checked function declaration
separately from their source spelling. Call checking and lowering use that
identity for direct calls, generic specialization and function values. Module
scope and local shadowing remain intact. Matrix `read module as alias` also
loads its target without requiring a redundant ordinary import. The module-alias
contract covers both frontends, source and binary libraries, declaration
visibility, argument rejection, module isolation and the standard namespace alias.

### F35 — A Matrix generic parameter can consume the next parameter

**Status:** Fixed during the co-located testing implementation (2026-10-29).

A signature containing `actual as Option of text, label as text` fails at
the second parameter's `as`, reporting `expected 'begin paragraph' to open
the body` and MX0105. Moving the generic parameter last allows the equivalent
program to compile and print `ok`. The prior SDK reproduces both outcomes;
minimal sources and exact diagnostics are in
`build/text-core-work/friction-repros/generic-parameter.matrix` and
`baseline-results.json`.

The checked-text fixtures put `Option of text` last as a temporary workaround.
**Resolution:** A comma followed by a named parameter declaration now ends
the preceding generic application, including mutable/reference aliases and
variadic parameter prefixes. Parser regressions cover Option and Result
parameters, and the Matrix testing library uses the original natural order
through both execution routes. Deeper ambiguous nested type applications still
need a separately specified grouping syntax.

### F36 — Conversion intrinsics do not preserve a custom Result owner

**Status:** Incompatible nominal providers are rejected; custom Result providers remain unsupported.

A user-defined `custom::Result<T,E>` can be declared as the return type of a
function annotated `@intrinsic("convert.try_to_i32")`. The native ABI check
accepts its shape, but the provider constructs the standard `Result::Ok` tag;
matching the custom result misses. The VM has the same mismatch. The prior-SDK
probe returns its fallthrough sentinel `99` instead of parsed value `7` on
both routes. Evidence is under `build/text-core-work/review/provider-owner*`.

The existing public `nil.std.core.Convert` API uses the standard Result owner
and is unaffected. The new checked-i64 provider follows the same ownership
convention. Source checking now requires the standard Result owner and exact
provider signature. Textual/binary NIL loading and native generation also
validate the owner and Result schema, including unchecked source emission.
Canonical and legacy standard namespace spellings remain accepted, alongside
the explicitly tested legacy standard Result wire forms. The conversion
intrinsic contract checks both source languages, successful/error outcomes and
rejection before existing artifacts can be overwritten. This does not add
custom enum support or native floating-point/boolean conversion support.

### F37 — Editor and application builds lacked shared project context

**Status:** Initial project/check/build integration implemented; semantic
workspace services remain open work.

The extension previously offered file tasks and repository CMake/CTest tasks,
while compiler analysis supplied only two style rules beyond compiler errors.
No local application project driver or target manifest was implemented. The
language server's tolerant document index also remained separate from compiler
import/type resolution, and imported diagnostics appeared only in an output
channel.

**Resolution:** `nilbuild` and `nil.project.v1` establish one explicit local
project context for checking, VM/native builds and running. Builds check first
and publish staged outputs only after success. Compiler-owned default rules
add conservative unreachable-statement and discarded-standard-outcome warnings,
with a discoverable catalog, rule suppression and warnings-as-errors. VS Code
uses project context for live checks and project tasks, and publishes imported
Problems only when an exact bounded source snapshot matches current disk text
or a captured editor buffer (extended by F39).

**Remaining boundaries:** One executable entrypoint and its import graph;
complete rebuilds; Linux process execution. Unopened imports are type checked
but not recursively linted. The analyzer does not inspect lambda bodies inside
expressions or prove arbitrary control-flow reachability. Complete semantic
indexing (beyond the initial bindings in F40), semantic completion,
cross-file rename/references, language-authored analyzer hosting, project
reference graphs and incremental builds remain separate increments. See the
[developer-tooling plan](../../docs/developer-tooling.md) for acceptance criteria.

### F38 — The frontend directory could hide the repository standard library

**Status:** SDK discovery fixed; compatibility regressions added.

`nilcompiler --analyze -I <repository>` reported `NIL0003` for `nil.std.text`,
while adding `<repository>/nilstd/src` resolved the same import. SDK discovery
mistook the repository's `ny/` frontend directory for a legacy standard-library
root and stopped before considering `nilstd/src`. The editor's repository-root
configuration exposed this collision.

**Resolution:** Source and binary SDK discovery now recognize the historical
`ny/lang/` namespace tree instead of any directory named `ny/`. Canonical SDK
markers and search order remain intact. The
[analysis contract](../../tests/tools/analysis_contract.py) covers Ny and Matrix
imports through the repository root from an unrelated working directory, plus
a legacy `share/ny/stdlib/ny/lang` layout without a prelude marker. The new
repository-root regression reproduces the failure with the previous compiler.

### F39 — Unsaved dependencies were invisible to compiler-backed editor checks

**Status:** Workspace source overlays implemented; initial semantic bindings added in F40.

The original analysis command accepted one unsaved primary buffer. Imports and
Ny textual includes still came from disk, so editing a dependency could leave
the caller's checks inconsistent with its visible source. Simply hiding dirty
import diagnostics did not correct the program being analyzed. The editor also
guarded results primarily by the active document's version.

**Resolution:** A bounded `nil.analysis.workspace.v1` request supplies exact
source texts to the compiler's existing import and include resolution. New
source files can participate without being written to disk. Canonical path
identities prevent conflicting aliases. The editor captures open local source
buffers together, invalidates results on input changes and maps imported
diagnostics only against matching snapshots. Build tasks continue to use saved
files. See [NIL-0009](../../docs/design/NIL-0009-workspace-analysis.md).

**Boundary:** Overlays cover `.ny`, `.matrix` and `.mat`. Other textual include
extensions remain disk inputs. F40 adds exact watching for all native sources
in successful semantic snapshots and rejects navigation when an unsupported
include buffer is dirty.

**Follow-up:** F40 establishes original-source spans and retained binding IDs.
Complete references, transactional rename and semantic completion still need
the remaining resolution forms and a reliable model for incomplete programs.

### F40 — Compiler bindings were unavailable after lexical scopes closed

**Status:** Initial source binding index and compiler-backed definitions implemented.

Declaration reflection retained names and line numbers, while local symbol-table
scopes disappeared after checking. Matching an identifier against those names
could confuse shadowed locals or different imported declarations. Matrix's
surface spelling also differs from shared symbol spelling.

**Resolution:** Both tokenizers now retain byte positions. Frontends attach
original-source UTF-8 name spans to explicit AST names; the checker retains
snapshot-local IDs at actual declaration and resolution sites. The opt-in
`--semantic-index` response supplies a bounded `nil.semantic.v1` index for
functions, variables, parameters and their supported references. VS Code Go to
Definition consumes those bindings across dirty and new mixed-language imports,
validating all captured inputs and reached native source snapshots before use.
See [NIL-0010](../../docs/design/NIL-0010-semantic-source-index.md).

**Boundaries:** The index is explicitly partial. Member dispatch, field and
type references, pattern bindings and some function-value/generic forms remain
unindexed. Expanded Ny units need source maps. Binary library dependencies have
no index until library identities and source mappings are represented. Failed
checks, ambiguous occurrences and budget limits produce no navigation result.
References and rename must not treat this subset as a complete occurrence graph.

**Evidence:** Parser source-slice tests and the compiler semantic contract cover
UTF-8/CRLF, lexical shadowing, imports, input routes, failure suppression,
preprocessing, binary dependencies and budgets. Real VS Code tests assert exact
definition ranges and reject stale/unsupported destinations.

### F41 — Matrix function-value spelling bypasses normal name folding

**Status:** Fixed. Paragraph values now use the same declared-name resolution as
ordinary identifier expressions and direct calls.

Given a paragraph named `read-count`, a direct call written as
`evaluate READ_COUNT with 1` resolves its name. A function value written as
`the paragraph READ_COUNT` previously reported `Undefined identifier 'READ_COUNT'`,
while `the paragraph read-count` worked. The latter parser path used `nil_symbol`
directly instead of ordinary `resolve_name` folding. Both now resolve to the
declared `read-count` symbol; the source index still retains the exact written
spelling and excludes backtick delimiters from escaped-name ranges.

**Evidence:** `tests/matrix/function_value_contract.py` checks case/separator
variants, forward declarations, escaped names, lexical shadowing, function-typed
parameters and Ny/Matrix imports through semantic bindings and both textual and
binary NIL execution. The parser source-span test covers escaped folded names
with UTF-8 and CRLF input. External declarations still require their exported NIL
spelling, as ordinary references do: another page's declarations are unavailable
to the parser's local folding table. Native indirect calls remain unsupported.


### F42 — A partial source index cannot establish complete references

**Status:** Certified local references and rename implemented; broader semantic editing remains open.

A list of known bindings does not prove that it contains every use. Renaming a
variable through a missing interpolation, assembly operand, generated token or
named argument can leave a program inconsistent. Named function parameters can
also be referenced by callers outside the checked import graph.

**Resolution:** The compiler certifies eligible body-local variables and loop
binders only after checking retained uses against original identifier tokens.
Missing or ambiguous occurrences with the same spelling withhold certification.
Inline assembly and Ny interpolation conservatively disable local editing for
the source. Functions, globals and all function/lambda parameters are excluded.
The additive `references_complete` and `rename_safe` capabilities enable VS Code
references and local rename without treating the overall index as complete.

Rename uses compiler-provided identifier and reserved-name keys. A new name must
be an ASCII identifier unused anywhere in the file; Matrix folds case and
hyphen/underscore separators for collision checks and preserves existing
backtick delimiters. This intentionally rejects some otherwise legal renames.
The editor checks a speculative source snapshot, compares the full retained
binding graph, then validates the original input set again before returning an
edit. Multiple open aliases of the same file are refused to avoid divergent
buffers. Cancellation or a failed check returns no edit.

**Evidence:** Compiler contracts cover lexical shadowing, assignments, loops,
unused locals, global/parameter exclusions, generated uses and spelling rules.
Editor tests exercise exact references, rename and undo, Unicode/CRLF, Matrix
folding and escaping, collisions, dirty imports, untitled files and file aliases.

**Follow-up:** Add a complete caller/project graph for public symbols and named
parameters and original maps for generated and embedded code. F44 adds an
initial scope query for identifier completion; general incomplete-code recovery
and member/type completion still need broader contracts.


### F43 — Matrix named-argument order can depend on a shadowed paragraph name

**Status:** Fixed through checked callable parameter-name contracts.

A function-valued local named `operation` could shadow a declared paragraph
with that name. In `operation with second-part being 2, first-part being 1`,
the parser used a page-wide paragraph signature to reorder arguments before
lexical resolution. Renaming the local could remove that lookup and change
`102` to `201` while preserving the retained reference graph.

**Resolution:** Matrix now retains raw argument labels on the shared call AST.
The checker orders arguments and their inferred types only after selecting the
actual lexical, imported, generic or member callable. Labels fold ASCII case
and separators against that callable's parameters. Unknown, duplicate and
missing labels fail checking; a named fixed-argument list can precede a `more`
tail only for a variadic declaration. Runtime argument evaluation follows the
resulting parameter order.

Immutable body-local paragraph values retain parameter-name provenance from a
declared paragraph, anonymous paragraph or another proven immutable local.
Mutable callbacks, function-typed parameters and other values without this
contract require positional calls. Structural `fn(...)` types still carry
parameter types without labels. Named variadic callback calls are rejected
because indirect-call lowering does not pack their trailing arguments; callers
can invoke the declared variadic paragraph directly.

**Evidence:** `tests/matrix/named_argument_contract.py` executes the original
shadowing case and its renamed form with deliberately different callback and
shadowed-declaration parameter orders. It covers nested scopes, immutable
copies, anonymous paragraphs, forward declarations, escaped/folded labels,
variadics, Ny/Matrix imports, generic inference and explicit type arguments,
record/class methods and rejected labels/contracts. Checking the real analyzer
example also caught an invalid `index` label for the generated `declaration(id)`
API; its call now uses the declared label. Direct calls run through
native compilation and both textual and binary NIL; callback cases run through
both NIL encodings. The tests establish equivalent runtime results across the
rename, beyond an unchanged reference graph.

**Follow-up:** A labelled function-type contract would allow named calls
through parameters, mutable callback values and returned functions. Variadic
indirect calls need a checked packing convention before they can be supported.


### F44 — Unresolved identifiers need a completion query independent of successful analysis

**Status:** Initial compiler-backed value-identifier completion implemented.

A successful semantic index cannot answer a typical completion request: a typed
prefix such as `sam` is usually unresolved. A declaration list also cannot prove
which local or imported binding is visible at that position.

**Resolution:** `--completion-at` captures visible bindings immediately before
the checker resolves the selected unqualified identifier expression. An unresolved
prefix can therefore return candidates while ordinary analysis still fails.
The result includes every consumed native source, exact UTF-8 replacement offsets,
source-backed candidate kinds/types and insertion spellings. Matrix folding and
escaping follow the frontend resolver. VS Code validates snapshots, rejects stale
requests and replaces the complete token, including a suffix after the cursor.

**Evidence:** Compiler contracts exercise scope exits, nearest shadowing, declaration
order, mixed-language imports, privacy, Unicode/CRLF, escaped names, query budgets
and all analysis input routes. Editor tests cover real completion results, source
changes, imports and exact token edits.

**Follow-up:** The initial query requires parseable syntax and no earlier checker
error. Blank, member/type and qualified-name positions, generated spans, binary
libraries and repeated generic occurrences use tolerant editor fallback. Add
parser recovery, stable generic identities, member/signature queries and expected-type
filtering. Function details currently expose return types rather than complete
signatures. Large standard-library graphs may exceed the bounded query budget;
a persistent source/symbol protocol would avoid retransmitting full snapshots.


### F45 — A source without a module inherited the last imported module's context

**Status:** Fixed in merged source-unit boundaries and verified across checking and execution.

A standalone Ny source can omit `module`, but merging its dependencies into one
AST left the preceding dependency's module active. A root source importing
`helper.*` could therefore call a private `helper` function as though it belonged
to `helper`. Adding `module entry` to that same source correctly rejected the
call. Root globals could also collide with dependency globals because checking
and lowering qualified them under the inherited module. Completion made this
visible by exposing imported private candidates in a normal standalone file.

**Resolution:** The merge records an explicit root-context boundary before each
source unit. Every checker module-tracking pass treats the empty marker as a
reset and creates no empty module symbol; existing code generation applies the
same reset. Explicit module/book declarations then establish their own context
normally. Original source ASTs and reflected declarations do not acquire the
synthetic boundary markers. This changes ordinary compilation as well as
analysis, rather than hiding the problem only in completion.

**Evidence:** `tests/tools/module_context_contract.py` checks source-backed
public imports and distinct consumer/dependency globals through native output,
textual NIL and binary NIL. Both analysis and ordinary compilation reject a
private imported call in Ny with and without an explicit module, and in Matrix
with its required book declaration. `tests/tools/completion_contract.py` keeps
a module-less Ny consumer in its mixed-language import and selective-import
privacy cases. The targeted run passed 14 module-context checks and 46 completion
checks, plus the source-span regression for repeated query occurrences.


### F46 — Member completion must use the receiver's checked type and member visibility

**Status:** Initial compiler-backed member query implemented; import visibility corrected.

A file-wide member list cannot distinguish two local receivers whose fields have
identical names but different types, instantiate a generic field or method result,
or determine which inherited method is accessible. Matrix member names also
intentionally bypass the parser's page-wide folded-name map: an unrelated
unqualified declaration must not redirect a field insertion.

**Resolution:** `--completion-at` captures a nonempty member token after its
receiver has been checked. Candidates are source-backed record fields, methods,
inherited class members and extensions, with generic substitutions from ordinary
member lookup. The result preserves full-token offsets and dependency snapshots.
Matrix prefix matching folds case and separators while the insertion retains the
receiver's declaration spelling, including required escaping. Ordinary member
resolution remains case-sensitive.
The Matrix lexer now recognizes a dot before a backtick as member punctuation;
previously an escaped member such as `` input.`value` `` was mistaken for the end
of a sentence and rejected before checking.

The work exposed a visibility defect: checking an implementation replaced its
member-table entries with symbols that had lost their owning module, and ordinary
member lookup did not enforce imported implementation-method privacy. The checker
now retains that ownership and rejects private imported methods. Completion uses
the same visibility contract rather than merely hiding otherwise callable methods.
Generated `Type__method` registrations also retain method visibility, so spelling
the lowered function name does not bypass the source method's access restriction.
The legacy lookup of manually named `Type__method` functions checks visibility
as well, covering declarations that have no implementation member table.
Both ordinary and generic static dot-call dispatch check access directly after
selecting the method; a type receiver cannot bypass the value-member checks.
Required methods of a successfully checked trait implementation inherit the
trait's access when their implementation omits an explicit public modifier.
Additional helpers retain declared access; correcting privacy does not make
exported trait contracts unusable.

**Evidence:** `tests/tools/member_completion_contract.py` covers receiver
shadowing, generic field/method types, reference/pointer receivers, mixed-language
imports, imported private methods, inherited class members, Matrix `my` syntax,
escaped names, folded-name collisions and Unicode/CRLF replacement ranges. It
compiles applied candidates and checks ordinary-compilation privacy failures.
The focused run passed 66 member checks, 46 existing lexical-completion checks,
50 signature checks, and the trait contract's 100 rejected compilations and 12
accepted controls. Static-call privacy cases cover generic and nongeneric
receivers, callers with and without a module declaration, public controls,
analysis and ordinary compilation, and withheld private signature results.
Clean SDK validation also exposed five cross-book extension operations in the
Matrix execution fixtures that lacked `public`. The documented visibility rule
is per paragraph, so those intended exports now say `public` explicitly. A new
mixed-book Matrix regression accepts a public operation using its own private
helper, withholds the helper from completion, and rejects an external call in
both analysis and ordinary compilation. `matrix.execution` passes with privacy
enforced.

**Follow-up:** Bare dots, type/static receivers, enum members, trait-bound queries,
generated declarations and builtin heuristic members require further contracts.
Wrapped reference/pointer receivers currently offer fields only; method receiver
conversion requires additional coverage.
The grammar defines no block-level export modifier, but the declaration parser
currently consumes and ignores `public` before an implementation or extension
target. Diagnose that unsupported modifier instead of silently accepting it;
exported paragraphs currently require their own `public` modifier.
Parser recovery and a persistent source/symbol protocol remain necessary for
broader incomplete-code support and larger imported graphs. Member case folding
should be resolved by the checker with receiver-specific ambiguity handling.


### F47 — Signature help needs original argument slots and the resolved callable

**Status:** Initial compiler-backed signature query implemented.

A list of reflected declarations cannot identify the callable at a call site,
and a function's semantic display type contains only its return type. Matrix
also reorders named arguments after resolution, so the checked argument vector
cannot identify the parameter under the editor cursor in the original source.

**Resolution:** Both parsers retain the original call argument region, slot
boundaries and Matrix labels separately from the reordered arguments. A bounded
`--signature-at` query selects the innermost call and records the actual function,
source method or proven immutable callback contract. Matrix labels select the
resolved declaration parameter; unknown labels leave the full signature visible
without guessing a highlight. Instance methods omit `self`.

A narrow query-only Matrix recovery supports whitespace immediately after a bare
`with`, while preserving the syntax diagnostic, unsuccessful analysis and absence
of a semantic index. No source text is rewritten, and ordinary compilation still
rejects that incomplete call. Source snapshots, offsets and dependency versions
are validated before the editor shows a result. Temporary compiler failures are
retryable without source edits, and changed inputs cancel pending work.

**Evidence:** `tests/tools/signature_contract.py` passed 50 compiler checks across
both languages, input routes, nested calls, invalid arguments, imports, callbacks,
methods, source provenance and query limits. Eleven real VS Code host checks
exercise member completion and signatures, including unsaved imports, Matrix
label selection, bare-`with` recovery, transient failure and input cancellation.

**Follow-up:** Add general incomplete-call recovery, stable inferred generic and
overload identities, documented builtin signatures and function-type parameter
labels. Immutable callback signatures currently retain canonical parameter names
rather than original Matrix spelling. Project-wide parameter rename also needs
argument-label reference roles and complete caller graphs; query metadata does
not certify those edits. See NIL-0012 and the proposed NIL-0013.

The editor currently requests signatures on spaces in both languages as well as
call punctuation. A caller's cancellation suppresses its result, but a query at
the same cursor can continue occupying the shared compiler queue until it
finishes or times out. Source changes and new cursor queries do abort it.
Measure interactive latency and narrow triggers or add cancellation-aware query
scheduling before extending recovery to more typing contexts.


### F48 — Metadata headers erased native library declaration positions

**Status:** Exact source mapping retained for standalone `@pragma once` and `@schema` lines.

Validation against a copied SDK found an available but empty member query for
`vec<i32>.leng`, despite the source-backed public `length` method and
`length_cell` field. A signature query for the real text library's `trim`
function was also unavailable. The files were native sources with complete
snapshots; lookup and binary provenance were not the cause.

The Ny preprocessor replaces metadata headers with empty lines, while the parser
previously accepted original locations only when all nonblank lines survived
unchanged. One `@pragma once` therefore suppressed every declaration token in
an otherwise unchanged library file. Small fixtures without library headers
had hidden the gap.

**Resolution:** The parser recognizes only exact, standalone `@pragma once` and
`@schema` after horizontal whitespace trimming. Each must emit exactly one empty
line, and every code line must still survive byte-for-byte. The existing line
offset map restores original UTF-8 name, call and argument-slot positions across
the removed header text. It does not report offsets into the shorter processed
source. Other pragmas, parameterized markers, macros, includes and conditional
rewriting remain unavailable without a general preprocessor source map.

**Evidence:** Parser and query contracts cover metadata headers in primary files
and imported dependencies, Unicode/BOM, LF/CRLF, missing final newlines, generic
fields and methods, Ny/Matrix consumers, signature argument slots and compilation
of completion insertions. Negative controls retain the previous behavior for
unsupported transformations. The focused run passed 79 member checks, 46 lexical
completion checks, 57 signature checks and the source-span unit tests. Six actual
standard-library queries also pass in both languages: `vec<i32>.leng` exposes
`length` and `length_cell`, `trim` identifies its first parameter, and
`try_substring` selects the correct parameter across Ny positional and reversed
Matrix named arguments. Every native snapshot matches the corresponding source
bytes across the 30-, 31- and 14-file dependency graphs. SDK qualification repeats
these queries against a fresh copied SDK after sealing the corrected compiler.

**Follow-up:** Add a full preprocessor source map before exposing locations from
includes, macro expansion or conditional rewriting. Metadata directives with
arguments or comments remain outside this deliberately narrow mapping contract.

### F49 — Numeric signs should read as values, while subtraction stays explicit

**Observation:** Prefix `minus 1.6` was the only Matrix spelling for a negative
floating value, even though the operation describes the value's sign. The
punctuation rule also rejected the familiar `-1.6` notation. Hyphenated names
make a general symbolic subtraction operator ambiguous with existing source.

**Resolution:** `negative` is now a unary alias for `minus`; `minus` retains its
infix subtraction meaning. A `-` immediately followed by a digit is accepted as
a numeric sign, including hexadecimal integers and scientific notation. Thus
`negative offset`, `-1.6` and `-1.6e-3` are valid, while `left negative right`,
`left - right`, `- offset` and `-.5` are rejected. Write `-0.5` instead of `-.5`.
Hyphenated names and their separator-folding behavior are unchanged.

The forms share existing integer-boundary validation and unary lowering, rather
than introducing signed literal tokens with a different range or arithmetic
contract. They apply in ordinary expressions, numeric match patterns and
parameter defaults. `negative` and `tuple` also enter the compiler's reserved
rename keys, so editor renames cannot introduce newly reserved names silently.

**Coverage:** The signed-number route fixture exercises the 32-bit and 64-bit
minima, hexadecimal minima, subexpressions, arrays, calls, scientific exponents,
statement/expression patterns and signed zero distinguished through `atan2`.
The rejection contract covers malformed and overflowing literals across compile
modes and editor analysis, checking that existing output artifacts are retained.
Syntax grammar and language-service tests cover the new keyword, signed number
spans, scientific type inference and preservation of hyphenated identifiers.
The focused run passed 480 signed-number rejection/analysis checks, 42 language-service
protocol tests, 100 extension unit tests and 8 actual VS Code host checks covering
interpolation and tuple editing alongside the new literal forms.


### F50 — Tuples need one structural type and representation across both languages

**Status:** Implemented for nonempty typed tuple values, local destructuring
and typed tuple arrays in the interpreter and native routes.

The old checker and interpreter contained tuple-like `zip` and array-unpacking
heuristics, while the surface documentation correctly withheld general tuples.
Exposing that scaffolding as a language feature would have allowed native and
interpreter values to disagree. Ny `(T, U)` and Matrix `tuple of (T, U)` now
share canonical ordered NIL record schemas with immutable numeric slots. Both
frontends construct `(a, b)`, destructure local bindings, and support nested
projection and tuple match patterns. Constructors evaluate once in written
order, and contained record/reference handles preserve their identity.

**Friction addressed:** `(value)` remains grouping, `(value,)` is a singleton,
and `.0.1` is tokenized as nested positions rather than a decimal. Huge or
out-of-range positions diagnose without throwing from host integer parsing.
Tuple literals can convert elements at construction boundaries; existing
tuples cannot silently change their storage layout.

**Qualification:** The tuple contract covers both frontends, executable text
and binary NIL, bundles, native routes, and cross-language consumers using
source and binary libraries with the original source files removed. It also
checks failure before replacing output.

**Follow-up:** The tuple-array storage and loop contract is implemented in F52.
Nested declaration patterns, named elements, unit values, user-defined tuple
formatting and C ABI mapping remain explicit future work. See
[NIL-0015](../../docs/design/NIL-0015-structural-tuples.md).

### F51 — Interpolation needs typed conversion and original expression spans

**Observation:** Ny already recognized implicit identifier substitutions in
ordinary strings, but the implementation treated arithmetic as literal text,
misdecoded some doubled braces and emitted a `TO_STRING` operation unsupported
by native compilation. Its identifiers were synthesized from decoded string
contents without original source positions, which forced the editor to withhold
local rename for any Ny file containing a brace in an ordinary string. Matrix
quoted strings and raw text blocks deliberately had no interpolation.

**Resolution:** Explicit Ny `$"..."` and Matrix `formatted "..."` accept ordinary
expressions inside braces. Both frontends emit the same interpolation AST.
Their lexers retain original byte positions for every expression token instead
of parsing decoded literal text, so escaped prefixes, Unicode, CRLF and nested
quoted arguments cannot shift definitions, signature regions or rename edits.
The checker and runtime use a typed scalar/text conversion shared by native and
interpreted execution. Each expression is evaluated once, from left to right.
Legacy implicit Ny floating interpolation consequently changes from fixed six
fractional digits to the same shortest round-trip representation. Native text
retains its NUL-free restriction, including formatted literal segments.
Generic interpolation records a scalar/text requirement on its declaration.
Resolved call substitutions propagate that requirement through generic wrappers
and receiver methods, so editor analysis can reject unsupported concrete
record, array or tuple arguments at the callsite before code generation.

Doubled braces insert literal braces in explicit formatted text. Ordinary
Matrix quoted strings and `begin text` blocks remain raw; legacy Ny identifier
interpolation stays available for compatibility. `formatted` is contextual
before a quote or `begin text` and remains an ordinary Matrix name elsewhere.
Quoted formatted strings occupy one physical source line. Multiline blocks are
implemented for both surfaces (F88); each hole still stays on one physical
line. Empty holes, trailing tokens, unmatched braces and unterminated strings
are errors; the parser does not silently convert malformed expressions back
into text.

**Coverage:** Source-span tests include decoded Ny prefixes, raw Matrix
backslashes, nested formatted strings, quoted expression arguments, UTF-8,
CRLF, exact locations after the string and malformed input. Compiler query
contracts exercise completion and signature help inside holes. The semantic
contract checks local references and applies an actual rename, proving that
matching words inside doubled-brace literal text remain unchanged. Execution
contracts cover the shared scalar conversion and evaluation order.

**Follow-up:** Multiline formatted text now preserves an explicit original
source map through indentation removal (F88). Custom record formatting should use
the existing `Display` contract once dispatch is qualified on all routes;
currently callers must explicitly produce a supported scalar or text value.
Precision and presentation options remain library calls rather than a second
formatting grammar. The legacy implicit form still lacks original embedded
name spans and retains its conservative editor exclusion.

### F52 — Tuple arrays need exact schemas, managed lifetime and explicit bounds

**Observation:** Typed tuple values alone did not make collections of tuples
portable. Native arrays had scalar element kinds only, generic array intrinsics
rejected tuples, and interpreter tuple-loop support could fall back to generic
iterator behavior. Disabling the source type checker also allowed mixed tuple
schemas into arrays. Treating an invalid read as scalar zero could then appear
to produce a tuple that had never been constructed.

**Resolution:** Tuple arrays now have an explicit native element kind carrying
managed tuple handles and their exact ordered schema. Nominal names inside a
tuple retain their case. The VM checks the annotated schema and initialization
of stored tuples; native lowering and runtime tracing preserve tuple handles
and their reachable text, record and reference values. Empty arrays carry the
same schema as populated ones. Source mismatches reject before replacing an
output artifact, including when `--no-typecheck` is requested. Fresh tuple
literals can apply checked scalar conversions at declared construction
boundaries; existing tuple values and array types remain invariant.

Raw NIL must also prove each tuple slot's declared kind and nominal identity.
An enum value cannot stand in for a record, different concrete generic enum
types cannot alias through a shared variant name, and an integer is not proof
of a live allocation. Pointer checks verify the allocation type and alignment,
including null and logical one-past values. Positive source cases preserve declared choices and live
typed base/interior/one-past pointers without changing pointer ownership rules.
Textual NIL loading now retains enum variants and payload types. Intrinsic
results retain concrete enum metadata, including generic `Result` values;
older annotated wrappers can recover that identity from their declared return.

Indexed reads, whole-element replacement, append, generic new/get/set/length
and checked range copies share that representation. Array aliases observe
mutation and growth; extracted tuple values keep their immutable slots and
contained reference identities. Tuple loops evaluate the selected array once,
including direct paragraph returns, and retain ordinary binding scopes,
wildcards, `break` and `continue`. Rebinding the source name does not retarget
the active loop.

Out-of-range tuple reads and uninitialized tuple slots fail explicitly. There
is no synthetic default tuple. Out-of-range writes remain no-ops, and existing
scalar-array read defaults are unchanged. F07 subsequently adds direct declared
record and choice elements plus nested arrays under explicit identity,
initialization and lifetime contracts. Class/reference and recursive-schema
and binary32 contracts are also recorded in F07. Tuple support alone does not establish a general aggregate-array ABI.

**Coverage:** Paired Ny/Matrix tuple-array fixtures and
`tests/tools/tuple_array_contract.py` specify source and binary execution,
bundles, native compilation, cross-frontend source/binary-library consumption,
generic standard-library calls, overlap copies, schema failures and bounds.
The tuple contract includes direct, named and returned array loops. Native
runtime tests inspect aliasing, growth, transitive collection and reclamation.
Raw text/binary NIL tests cover malformed nominal fields and initialization,
legacy intrinsic wrappers, and collection at the tuple-initializer allocation
boundary.

**Follow-up:** F07 implements direct record/choice arrays and nested arrays.
Extend remaining aggregate-array layouts only with equally explicit schema,
initialization and lifetime contracts. Nested declaration patterns,
custom formatting and native FFI layout remain separate work from storing
typed tuple handles.
The VM still represents raw pointers as integers: a matching virtual address
can establish a live allocation, but cannot establish the value's provenance.

### F53 — Memory diagnostics need explicit accounting and capture boundaries

**Observation:** Aperture's initial memory command returned placeholder
snapshots. Runtime allocation counts alone cannot establish leaks: retained
values may still be reachable, and VM values and native allocations have
different storage representations. A report taken after shutdown cleanup also
hides the storage developers need to investigate.

**Resolution:** Opt-in sessions record real allocation, resize, release and GC
activity and finalize before runtime teardown. VM and native source execution
share the versioned `aperture.memory.v1` report contract, with source attribution,
completion status, explicit scope and bounded tracking. Counters obey
`allocated - freed = live`; peaks describe simultaneous live storage. Aperture
preserves target output and exit status, refuses to overwrite reports, and
rejects missing or malformed measurements. VS Code can run either route and
open the saved report.

**Follow-up:** VM text, record and host-container storage remain outside this
first accounting scope. Native descriptor/capacity measurements differ from VM
payload bytes. Neither represents process RSS. Full call stacks, retention
graphs, allocation lifetimes, parallel-session aggregation, CPU sampling and
debugger snapshots need separate contracts. The first capture owns one runtime
session; restarting a paused VM must mark its old capture abandoned rather than
silently combining executions. See the [Aperture design](../../aperture/docs/DESIGN.md).

### F54 — Native system-call arguments and console input needed route parity

**Observation:** Aperture's real-program qualification exposed two existing
native limitations. `nil.std.system.exit(7)` passed source checking and worked
in the interpreter, but native compilation required an explicit `as i32` cast.
Direct native dispatch bypassed the declared wrapper's scalar parameter
boundary. Separately, native lowering did not implement the reachable
`console.read_line` and `console.flush` intrinsics.

**Implemented:** Source lowering now normalizes declared scalar parameter
representations before direct annotated interop/intrinsic dispatch. Literals,
variables, returned values, reordered Matrix named arguments, and declarations
loaded from source or binary libraries use the existing scalar conversion
semantics. Integer narrowing wraps as it does at other scalar storage
boundaries. Floating-to-integer conversion requires an explicit source cast;
its nonfinite and out-of-range checks remain intact. Boolean and non-scalar
operands retain their representation so provider validation can reject them.
In particular, implicit conversion must not make a fractional sleep duration
silently succeed. Raw NIL and forged provider declarations must still satisfy
exact native ABI checks. This is a lowering fix; broad scalar compatibility
diagnostics in the analysis/typechecking API remain a separate task, including
VM values whose handle representation alone cannot prove their source type.

Native line input and flushing now have runtime, wrapper, direct NIL, and JIT
implementations. Line input strips LF, preserves an empty line or a final
nonempty unterminated line, and faults on EOF or input errors. On POSIX, CR is
retained. UTF-8 bytes are preserved. Native text's existing NUL-terminated ABI
requires explicit rejection of embedded NUL, while the VM retains that byte.
Reading publishes a preceding console prompt before blocking. Returned native
text is managed storage that survives collection when rooted and appears in
Aperture allocation sites. Console contracts exercise Ny and Matrix, both
memory modes, long input, prompt visibility, failures and invalid ABI metadata.
Aperture exercises stdin forwarding and EOF failure reports on both routes.

**Follow-up:** The public `nil.std.runtime.collect`, `stats`, and critical-section
wrappers still need a coherent native API. Native managed safepoints already
collect automatically, and Aperture observes reclaimed storage. Simply exposing
the internal collection helper would be misleading: it deliberately does
nothing without compiler-managed root frames. Public collection also needs
safe/unsafe mode checks, generation validation, nested critical sections, and
per-context counters with defined reset and overflow behavior.

Public GC statistics and Aperture measure different scopes. VM GC statistics
count raw buffers and eight-byte array slots; native managed storage includes
text, records, descriptors and capacity, while raw allocations are separate.
Define those units and the returned statistics object's own allocation before
claiming cross-route equivalence. Windows console behavior still needs platform
qualification.

Imported library allocation sites can retain a function name without a source
file when the library lacks debug metadata; a full caller stack is not captured.
An embedding host that enables the C++ input stream's `eofbit` exception mask
can also turn a valid final unterminated line into an error. Normal CLI stream
defaults are covered; custom exception-mask behavior needs a shared VM/native
input policy and a separate embedding contract.

### F55 — VM array growth omitted cumulative allocation statistics

**Observation:** Appending to an array increased `current_heap_usage` but left
`stats().total_allocated` unchanged. Growing an initially empty array could make
live bytes exceed cumulative bytes, including through an alias.

**Implemented:** Each successful append charges one existing eight-byte GC
array slot to the cumulative counter. The shared accounting helper saturates
at the public signed 64-bit limit. Element replacement, explicit free, and
collection do not add or subtract cumulative allocation bytes. Safe and unsafe
VM contracts cover repeated growth, aliases, `i32`/`u8`/`bool` arrays, raw buffer
accounting, and reclamation after frames depart.

**Follow-up:** This preserves the public GC statistics' historical slot unit.
Aperture's typed payload measurement remains independent; it must not be
silently substituted for the GC API's byte counts.


### F56 — Readable patterns need a precise profile and honest resource errors

**Observation:** The old experimental regex declarations had no qualified runtime
provider. Treating familiar regex dialects as interchangeable would hide real
semantic differences, especially in lookahead, Unicode classes and captures.

**Implemented:** NIL-0016 introduces one shared, bounded byte-pattern engine,
consumed by conventional notation and Ny/Matrix prose declarations. Literals are
escaped; captures, repetition and zero-width lookahead use an explicit grammar.
The library separates no match from invalid input and exhausted budgets, and
preserves absent versus participating empty captures. Next-match iteration makes
progress after empty matches. The compiler checks declaration sources, capture
labels and exact contextual delimiters; a quoted/escaped label cannot inject
regex syntax. Compiled programs are immutable and cached within fixed limits.

**Follow-up:** Native text remains NUL-free and byte-oriented. Unicode properties,
word/grapheme boundaries, alternate dialect parsers, reusable named fragments and
replacement templates need explicit contracts. Collection, splitting and literal
replacement are now implemented with explicit bounds (F59). Named
prose declarations currently produce immutable text sources; they do not infer a
first-class compiled Pattern value. Engine cache/backtracking budgets account for
native program/state storage rather than exact host RSS or Aperture allocations.

Matrix's unparenthesized nominal generic type grammar makes a nested multi-argument
shape such as `Result<Option<PatternMatch>, text>` difficult to express without
ambiguity. The initial pattern wrapper is written in Ny and imported normally
from Matrix. Add an unambiguous nested type surface rather than proliferating
wrapper types to conceal this grammar friction.

### F57 — Query composition needs evaluation, ordering and lifetime contracts

**Observation:** Existing callback-based collection helpers and experimental LINQ
sources did not establish native closure lifetimes or query semantics. At this
stage native arrays excluded direct records, enums and nested arrays, so a broad
generic Enumerable promise would have overstated the supported storage model.

**Implemented:** Collected queries share one checked AST and ordinary NIL loop
lowering. Source and bounds execute once before a shallow snapshot. Filtering,
stable one-key ordering, pagination and scalar/text/tuple projection work from
both languages. NaNs sort last in either direction; ties preserve input order.
Matrix-authored count/any/first/last/single terminals consume the resulting array.
The binder has an exact source span and lexical scope for editor analysis.

Repeated row expressions also need the ownership checker's loop invariant.
Review found the query checker omitted it; the analyzer now rejects changes to
outer owners across row evaluation, including empty sources and take zero.
Current code generation already rejects the block-tail expression used to expose
the analysis gap, so this was not evidence of an executable double-move path.

**Follow-up:** Grouping, joins, distinct, multiple order keys, lazy iteration and
SQL translation remain separate work. F07 now supports ordinary arrays of
declared records, choices and nested arrays, but does not extend the query
row/projection contract beyond its checked scalar/text/tuple profile. The current snapshot and sorted
query allocate temporary arrays; profiling and optimization should preserve
once-only effects and stable ordering rather than silently changing semantics.
Generic helper bodies also reject query sources such as `array<T>` before
specialization, even when an actual call supplies a supported scalar type. A
future implementation must validate the concrete element profile after
specialization; current concrete-type support does not imply generic query
composition.

### F58 — Nested enum constructors lost payload type context in native lowering

**Observation:** `Result<Option<T>, text>.Ok(Option.None)` passed source checking
but emitted a generic inner variant without a concrete enum schema. The VM could
run it, while native lowering correctly refused the incomplete metadata. Pattern
search's `Result<Option<PatternMatch>, text>` exposed the gap.

**Implemented:** Enum constructor lowering resolves concrete payload types before
emitting argument expressions. Member, qualified and built-in alias constructor
paths retain the nested type context and source argument evaluation order. The
native enum fixture now exercises absent/present nested options, a floating
payload, multiple nested payloads, and side-effect ordering.

**Enum-array follow-up:** Flat multi-payload patterns now bind each variable or
wildcard to its corresponding substituted field and require exact arity.
Lowering extracts the payloads in their declared order. Single tuple/generic
payloads retain their own internal commas and canonical storage schema, distinct
from the outer list of variant fields. The enum-array fixture covers tuple and
Result payloads plus flat tuple/scalar destructuring across the execution routes.
Nested constructor and literal payload patterns remain outside this profile.

### F59 — Pattern collection needs complete results and explicit empty-match behavior

**Observation:** First/next matching provided the mechanism for text processing,
but every caller had to rebuild collection, splitting and replacement loops.
Using the advancing search offset as an output cursor would lose bytes after
empty matches. Repeated text concatenation also copied the growing output prefix.

**Implemented:** `find_all_matches`, `split_matches` and `replace_matches` share a
checked whole-match scan. Empty matches remain observable; splitting preserves
empty fields and excludes captures; replacement text is literal. Search and
output positions remain separate. More than 4096 matches or a later search
failure returns an error, never a partial successful result. Replacement checks
its input and complete output against 1 MiB before balanced concatenation.

**Follow-up:** Each match search retains its own engine work budget. A shared
operation budget, streaming consumers, replacement callbacks/templates and
Unicode-aware progress need separate contracts. Collection still returns whole-match
text. F07 removes the blanket record-array storage blocker, but structured
`PatternMatch` collections and capture results need their own API and coverage;
callers needing per-match captures can continue using first/next matching.

### F60 — Indexed values lost their checked element type before lowering

**Observation:** Even `items[0] + items[1]` on a plain text array passed analysis
but failed lowering as a numeric operation. Indexed text methods such as `.len()`
could emit an unresolved call. Pattern-result composition exposed this broader
gap; it did not depend on regex or generic Result types.

**Implemented:** The index-expression checker now preserves its resolved result
type on the AST for lowering. Regression coverage includes concatenation, text
methods, comparisons, returned and unwrapped arrays, and once-only index effects.
Ny and Matrix pattern fixtures also retain direct indexed operations.

### F61 — Binary-only library analysis lacks editor symbol data

**Observation:** The sealed SDK's source-backed imports provide completion for
all three new pattern helpers from Ny and Matrix. Restricting lookup to `nillib`
still type-checks complete calls successfully, but semantic analysis returns no
symbols and completion requests return no completion result. Runtime consumer
tests with binary libraries pass, so this is an editor-analysis limitation.

**Current boundary:** The SDK includes `nilstd` source and the normal editor
workflow uses it; the real VS Code host checks pass with that layout. Binary-only
third-party libraries cannot currently provide equivalent completion/navigation.

**Follow-up:** Preserve declaration identities, types and navigable interface
locations when analyzing imported NIL libraries. Test completion and semantic
navigation against a copied binary-only dependency with its source removed,
including both frontends and incomplete calls. Do not treat successful binary
compilation as evidence that its editor metadata is available.

### F62 — Calls need argument checks before execution

**Observation:** Ordinary calls such as passing `42` to a `text` parameter
passed analysis and could execute in the VM, while native compilation rejected
the incompatible value. Explicit generic calls, methods, variadic tails and
typed function values had related missing checks. Built-in array/text length
calls also accepted unused extra arguments, silently dropping their effects.

**Implemented:** Resolve and check each declared parameter boundary, including
variadic elements and function-value signatures. Validate built-in array length,
get/set and text-length signatures. Preserve supported integer-width and
integer-to-floating parameter conversions. Resolve receiver and method generic
parameters separately, and substitute structural callback signatures before
checking their arguments. Rejection contracts check analysis
and preservation of existing output artifacts; positive controls include both
frontends, generic methods, variadics and interpreter function values.

**Remaining gaps:** Calling a non-function variable can still pass analysis.
Enum constructor payloads need their own complete argument contract: a declared
`Value(text)` currently accepts `Value(42)` in analysis/VM but fails native
lowering. Native indirect function calls are also still unsupported. These are
separate follow-ups; the new checks do not establish complete call-boundary
soundness.

### F63 — Incomplete source must fail before artifact generation

**Observation:** Unclosed `/*` and `###` comments after an otherwise complete
program were silently accepted, including with checking disabled. Several Ny
declarations and control-flow bodies also accepted end of file without their
closing delimiter. This could turn an unfinished edit into a successful build.

**Implemented:** Report unterminated comments at their opening location and
require closing tokens for function, anonymous function, loop, struct, enum and
class bodies. Preserve existing forward/intrinsic declarations, abstract
signatures and supported bare-`end` forms. Tests cover editor diagnostics,
checked/unchecked compilation, output preservation and valid forms.

### F64 — Grouped expressions must use their ending source line

**Observation:** `(1 + 2` followed by `) * 3` on the next line was interpreted
as a pointer dereference rather than multiplication. The parser compared the
operator's line with the expression's opening line.

**Implemented:** Use the last consumed token's line to distinguish multiplication
from a new statement beginning with a dereference. Regression coverage includes
multiline groups and new-line pointer writes.

### F65 — Allocation types must survive checking and specialization

**Observation:** Direct pointer arithmetic on `allocate<T>(count)` lost the
expression's pointer type. Aliases and generic parameters could also reach
native `ALLOC` instructions without resolving to their concrete element type.

**Implemented:** Preserve the checked pointer type and canonical allocation
element name, then substitute the element type for each generated specialization.
Runtime coverage checks direct allocation arithmetic, aliases, generic functions,
byte/wide-integer storage and once-only size evaluation.

### F66 — Constructor and call arguments need contextual enum types

**Observation:** A positional generic struct constructor receiving `Option.None`
worked in the VM but lacked the concrete enum schema required by native lowering.
Equivalent named initialization worked. Ordinary function arguments had the same
missing context.

**Implemented:** Pass concrete field/parameter types into enum argument emission so
unit variants and nested generic payloads retain their expected schemas.
Regression cases compare positional/named construction and verify argument
evaluation order. Array literals retain their checked element layout, including
native rejection of mismatched layouts with checking disabled. This supplies
emission context; it does not replace the
remaining enum payload validation work recorded in F62.

### F75 — Parameter mutability needs a discoverable local and caller-binding distinction

**Observation:** Writing Matrix by hand exposed a discoverability problem:
ordinary parameters are immutable, and the existing `variable` parameter
modifier was easy to miss. Reassigning a callee's local parameter and changing
the caller's variable are separate operations that need separate spellings.

**Decision and implementation:** `mutable amount as number` enables local
reassignment; `variable amount as number` remains compatible. Caller writes use
`reference amount as number` and an explicit `amount being reference to total`
argument. Ny keeps `mut amount: i64` and adds `ref amount: i64` with `ref total`
at the call. Both frontends share checking, typed cells, and direct-call
lowering. The parameter remains a scalar/text value in source inspection.

Both languages accept the short and long spellings `mut` / `mutable` and
`ref` / `reference`. This keeps familiar abbreviations available while allowing
the prose forms in Ny as well. Each language retains its grammar: Ny accepts
`update(reference total)` and Matrix accepts `update with ref to total`.
Signature help uses canonical Ny short forms and Matrix long forms, regardless
of the source spelling. Existing reference types and receiver clauses accept
the same aliases.

The parser and editor tooling also recognize modifiers after the `and`
parameter separator and combined `more mutable` / `more variable` prefixes.
Signature help exposes the selected mode, and debugger source inspection
unwraps internal cells instead of showing implementation storage.
Variadic signature labels also preserve each language's modifier order
(`mut ..rest` in Ny, `more mutable rest` in Matrix) and show the declared
element type rather than the array collected inside the function. Existing
signature type metadata continues to describe that collected array.

**Initial boundary:** References accept exactly typed mutable locals/parameters
for `i32`, `i64`, `u8`, `bool`, `f64`, and `text`. Forwarding and repeated aliases
share immediate writes, including writes before a fault. References cannot
escape the synchronous call. Methods, anonymous functions, function values,
generic functions, defaults, variadics, foreign/intrinsic calls, aggregate
reference targets, globals, fields, and indexed targets are rejected. Existing
object-handle reference semantics remain unchanged.

**Next-version work:** Evaluate broader addressable places and callable forms
only with explicit lifetime, aliasing, and ABI rules. Do not infer support from
a parsed reference type or relax the current checked boundary. The detailed
decision and acceptance scope are in
[NIL-0019](../../docs/design/NIL-0019-binding-reference-parameters.md).

### F76 — An imported type alias can override a local callable during Matrix lowering

**Status: Unresolved; pre-existing behavior.** Importing a Ny function-type alias
named `Callback` and declaring a Matrix local named `callback` creates a folded
name collision. The local initializer is emitted correctly, but a later call
can resolve to the imported type alias instead of the local callable:

```matrix
read Callback from parameter_callbacks
!!! parameter_callbacks declares: pub type Callback = fn(i64) -> i64
!!! Inside a paragraph, with an ordinary number-to-number paragraph in scope:
value callback is the paragraph ordinary
say callback with total
```

**Confirmed evidence:** A control program with no reference parameters emits
`PUSH_FN_PTR reference_callbacks__ordinary` followed by `STORE_LOCAL callback`,
then incorrectly emits `CALL reference_callbacks__parameter_callbacks__Callback 1`
for the source call. The reference-parameter compatibility probe exposed this
through the stricter NIL provenance check's unknown-callee diagnostic, but the
incorrect call target is also present in the control program.

**Workaround:** Rename the local callable to a name that does not fold to the
imported alias, such as `operation`. That spelling passes the parameter
compatibility fixture. The binding-reference change does not fix the underlying
resolution defect.

**Required follow-up:** Preserve the checker's lexical value binding when
lowering calls, rather than allowing the imported type-alias map to replace it.
Cover folded case/separator collisions, local shadowing, source imports, and
binary-library imports in both analysis and executable-call regressions.

### F77 — Declaration metadata needs parity and editor discoverability

**Observation:** Matrix already accepted `note` and `context`, but its flat
arguments did not provide the named properties available in Ny annotations.
The editor treated them as ordinary verbs, omitted annotation completion, and
did not distinguish metadata names from code references.

**Decision and implementation:** Both frontends accept stackable `@name` and
`@name(value, key=value)` metadata. Matrix retains legacy `note`/`context` and
adds `note name with value, key being value`. The initial structured values
are text, booleans, signed integers, floating-point numbers, and symbols.
Custom annotations are inert data. They do not execute decorators or add
runtime behavior by name alone.

The shared argument parser supplies typed scalar properties alongside retained
raw arguments. Legacy Ny composite and nested metadata remains opaque for any
annotation name, including custom names, and explicitly reports that its
arguments were not parsed. Matrix annotations keep Matrix's
raw strings and diagnose unsupported targets. Qualified names, ordered
arguments, duplicate-key rejection, and numeric limits are part of the
shared contract.

**Backward compatibility correction:** The full test suite exposed an existing
Ny fixture using `@custom(outer(inner("payload")))`. Limiting the opaque
fallback to built-in annotation names would reject that accepted source. The
fallback therefore preserves legacy composite/nested payloads for custom
names too, as inert text with `arguments_parsed: false`. It does not execute
the nested forms or extend Matrix beyond scalar arguments.

**Binary VM compatibility fix:** The binary program loader did not pass the
type-annotation header flag into class-schema decoding. Annotated class
artifacts were therefore decoded using the layout without annotations, which
misread subsequent class metadata. The VM loader now supplies the flag to the
shared class reader, matching the other binary loading path. Annotation
qualification includes binary VM class execution as well as text NIL so that
metadata retention cannot silently change the decoded schema layout.

The text writer also used to replace explicit `@inline` annotations with a
bare marker, losing any properties and duplicate entries that binary output
retained. It now preserves explicit annotations and synthesizes a marker only
for a flag without source metadata. Prose metadata also shares signed minimum
literal validation with expressions, so `negative`, `minus`, and `-` accept
the same signed 64-bit range as the compact annotation form.

Editor support highlights annotation names and properties, offers snippets
and Matrix metadata completion, and excludes annotation payloads from ordinary
symbol discovery and navigation. Multiline metadata must not invent
declarations or move the following declaration's source range.

Matrix now uses shared preprocessing with its own literal protection and exact
macro-name boundaries. Inactive branches cannot apply directives or expand
macros. Annotation payloads stay metadata rather than macro-expanded code.
Source transformations still require conservative suppression of compiler edit
locations and signature offsets because a complete original source map is
not available.

**Next-version work:** Structured arrays/maps, field and parameter metadata,
analyzer-defined annotation schemas, and documentation in hover/signature help
need separate contracts. Preprocessor directives remain distinct from
declaration metadata. The detailed scope is in
[NIL-0020](../../docs/design/NIL-0020-declaration-annotations.md).

### F78 — Fallthrough needs explicit exits and consistent case scopes

**Observation:** Ny `match` and Matrix `consider` provide independent pattern
arms. Reusing those forms for sequential fallthrough would change existing
control flow and make expression results ambiguous.

**Decision and implementation:** A separate `switch` supports statement and
value positions in both languages. The selector runs once; equality dispatch
chooses a literal label or default, then case bodies execute in source order
until an exit. The default may appear anywhere. Value switches require a
default and a compatible result on every normal exit; they may fall through
to a later result-producing body.

Ny retains nearest-loop-or-switch `break` and adds `break value` for a switch
expression. Matrix makes the target explicit with `stop switching` and
`stop switching with value`; its `stop repeating` and `continue repeating`
remain loop-specific. `give` in a switch body returns from the paragraph.
Each case has its own lexical scope, including across fallthrough, and local
owners/borrows are cleaned up at case boundaries and transfers of control.
The original implementation rejected all outer-owner moves. The
[branch ownership update](../../docs/advanced/owned-buffers.md#moves-across-branches)
now tracks these moves in statement switches. Value switches retain the restriction.

**Control-flow boundary found during review:** A loop exit from a switch
expression could abandon pending operands in the containing expression, such
as the left operand of `100 plus switch ...`. This initial implementation
rejects `continue`/`continue repeating` and Matrix `stop repeating` when their
loop target lies outside an active value switch. Loops wholly inside the case
still work, and `stop switching with` can yield across an inner loop. A future
relaxation needs explicit operand-stack cleanup across every backend.

**Editor requirements:** Fallback indexing must traverse switches nested in
initializers and call arguments, keep case locals from leaking into later
cases, and resume indexing after the switch ends. Completion, highlighting,
indentation, and snippets expose both statement and value forms without
turning similarly named members into control constructs.

**Initial scope:** Integral, boolean, and text literal labels, Ny character
literals, and qualified variants of payload-free enums/choices. Floating-point
selectors, executable labels, guards, and payload patterns are unsupported.
The entire enum/choice must be payload-free. Pattern matching remains unchanged.
The shared decision is recorded in
[NIL-0021](../../docs/design/NIL-0021-fallthrough-switch.md), with source examples
in the [switch reference](../../docs/language-reference/switch.md).

**Bugs found during qualification:** Braced Ny selectors needed a parsing
boundary so a default-first case list was not mistaken for a record literal.
Case identity now follows checked integer width, including hexadecimal masks,
and enum cases resolve regardless of declaration order or frontend spelling.
Early returns from value switches can abandon operands from an enclosing
binary expression, call, or aggregate. Compiler finalization removes those
operands after cleanup while retaining strict executable return validation.
Tuple and record fields now evaluate before aggregate allocation, so an early
exit cannot leave an incomplete object on the native operand stack.
Case bodies, including those inside expressions and unused parameter defaults,
are traversed by the default analyzer. Debugger coverage checks execution order
and case-local visibility in text and binary NIL.

## NILData migration — 2026-10-26

### F67 — Serialization needs one model and full-input validation

**Observation:** The compiler NyData converter represented arrays as numbered
objects and guessed numbers/booleans/null from untyped fields. The library had
separate list blocks and text-only scalars. Empty arrays, numeric-key objects,
quoted-looking scalars, large integers and multiline strings could change type
or content across conversion. Both implementations accepted incomplete input;
child errors and trailing values could be silently dropped.

**Implemented:** Replace both parsers with the bounded shared NILData v1 engine
and `nil.std.nildata`. Arrays have one explicit kind. Quoted text, exact numeric
tokens, booleans and null preserve their types. Full-input validation rejects
invalid UTF-8, duplicate keys, bad escapes/numbers and incomplete or mismatched
blocks. The checked library and CLI use the same engine on VM/native routes;
legacy import is explicit and preserves ambiguous fields as text. The retired
`--to-nydata` command diagnoses the replacement. See
[NIL-0017](../../docs/design/NIL-0017-nildata.md).

**Remaining friction:** The initial `Value` API reparses and copies its encoded
document for each operation. Recursive native value layouts, streaming readers,
comment-preserving edits, schemas, structured diagnostic paths and constant-time
access remain future work. Encoded U+0000 round-trips, but extracting embedded
NUL into runtime text is explicitly rejected on both routes. This fixes format
ambiguity without claiming native text is length-aware or arbitrary record
arrays are implemented.

The quarantined `nilaix` crash-report experiment also labels its INI-like
`.nycrash` payloads as NyData. Its format is distinct from both legacy block
formats and NILData 1; migration must update its external consumer together.
It is not shipped in the SDK. The source and manuals now identify that boundary.


### F68 — Decoded text must retain intentional outer quotes

**Observation:** The Ny lexer already decoded string literal delimiters and
escapes, but the parser stripped a second pair of quotes whenever the decoded
value itself began and ended with a quote. A string containing a JSON text value
therefore lost its JSON delimiters before reaching NILData. Matrix did not have
that parser path.

**Implemented:** Keep the lexer's decoded string value unchanged. Regression
coverage includes text deliberately wrapped in quotes and NILData scalar-text
round trips on VM and native routes.

NILData CLI conversion also now uses the existing bounded regular-file reader.
A byte limit alone did not prevent opening a FIFO from blocking indefinitely;
special files and symlinks now fail before reading.

### F69 — Packaging tools need their own dependency checks

**Observation:** GitHub reported GHSA-xcx6-jx8p-x3h5 in the VSIX packaging
tool's transitive `@azure/msal-node` 5.6.0 dependency. This development dependency
is excluded from the installed extension bundle, but still needs a patched
version for packaging/publishing environments.

**Implemented:** A scoped npm override selects MSAL 7.1.1 and its required common
library. Clean installation, the dependency audit, extension tests and local
VSIX packaging pass. The packaging check blocks credential construction and
network access; it does not claim validation of credentialed Azure publishing.
Remove the temporary override once the upstream dependency range admits a
patched version. See the [upstream advisory](https://github.com/AzureAD/microsoft-authentication-library-for-js/security/advisories/GHSA-xcx6-jx8p-x3h5).

### F70 — A shell profile needs session semantics and named structured rows

**Observation:** Matrix already supplies named calls, checked results and eager
queries, but its parser initially accepted complete books/paragraphs rather than
prompt submissions. The README previously implied that shell grammar support shipped;
that status has been corrected. The VM's program load resets state, so replaying
prior submissions to recreate bindings would also replay their effects.

The original preview used tuple indexes for query rows. Ordinary Matrix
programs now support [arrays of records](../../tests/language/record-arrays-matrix.matrix)
in both the VM and native code. The interactive profile still needs a way
to retain and display named records across submissions.
`value` also prevents rebinding, not mutation through array aliases; session
state needs explicit ownership and publication rules.

**Design checkpoint:** [NIL-0018](../../docs/design/NIL-0018-matrix-shell-profile.md)
proposes Matrix as the language surface for Anomalous's existing Canticle session
model. A fixed-data example passes text NIL, binary NIL and LLVM AOT routes. It
is an ordinary hosted Matrix program. The subsequent admission slice implements
submission parsing and pure AST/NIL profile verification (F71), followed by
bounded hosted evaluation and owned retained bindings (F72). Real service
adapters and native Anomalous execution remain open.

The original October review found old Ny SDK names in the Anomalous runtime
refresh script. Check current consumer revisions separately before adopting the
examples. Framework executable-context inspection describes authored intent.
It does not grant authority.

### F71 — Interactive completeness and admission need explicit contracts

**Observation:** Full-page error recovery cannot tell a prompt whether more
input could complete a statement. Page-wide declaration prescanning also treated
column-one local bindings as types, and folded tuple/local spellings could
disagree with the shared AST's exact symbol names. Wrapping text in a synthetic
book would obscure source locations without resolving either problem.

**Implemented:** A dedicated submission entry point reuses the existing Matrix
statement/expression parser and preserves original spans. Structured lexical
EOF information distinguishes incomplete input from malformed input, including
unfinished interpolation containing an earlier error. Submission local and
tuple names resolve consistently under Matrix folding. A strict versioned
NILData request decoder constructs the same shared AST, with node paths retained
through profile and type diagnostics.

The compiler's [submission commands](../../docs/tools/matrix-submissions.md)
check a pure profile at both AST and generated NIL levels without execution.
The NIL gate checks all instructions, forward control flow, initialized locals,
stack shapes and fresh tuple initialization. Source/request equivalence,
forbidden effects (including dead branches), malformed metadata, resource
bounds and command isolation have regression coverage. Standard input uses
binary mode on Windows to prevent control-character truncation and CRLF byte
offset changes; Windows runtime qualification still belongs to its platform CI.

**Remaining friction:** A checked expression can still fail at runtime, and
bounded syntax/instruction counts do not bound allocation or work inside an
operation. The first profile therefore excludes all calls and queries, even
otherwise pure library operations. F72 adds bounded evaluation, typed projection
and owned retained bindings; command catalogs remain future work. The request
schema initially covers expression bindings and a final value, not every Matrix
statement or formatting shorthand. Adding either route must preserve the shared
profile and diagnostic contract.


### F72 — Session state needs owned values and atomic publication

**Observation:** The VM resets its heap and globals when loading a program.
Replaying earlier submissions would recompute their expressions, and retaining
VM handles would couple old values to a discarded heap. A successful type check
also cannot guarantee that execution, result export or retained-state budgets
will succeed.

**Implemented:** The hosted pure session exports exact typed, owned data and
restores it as literal AST initializers in the next submission. It preserves
scalar widths, finite float round trips, negative zero, concrete empty arrays
and nested tuple/array shapes. Matrix and NILData input use the same session
bindings with Matrix folded-name resolution. Prior computation is never replayed,
and no source text is reconstructed from values.

Only new top-level bindings are returned for publication. The host checks the
complete result, cumulative state, compiler restorability and serialized report
before swapping in the new state. Parse/type/profile errors, runtime failure,
nonfinite results, exhausted budgets and cancellation publish nothing. The VM
revalidates admitted programs and applies instruction, logical work, text and
snapshot limits. Shell `:begin`/`:submit` blocks make several input lines one
transaction; `:cancel` discards pending input.

**Remaining friction:** Restoring data through literal AST nodes increases
compilation cost with retained state and consumes admission budgets. Successful
state publication therefore checks that the whole candidate remains restorable.
A direct typed data import could reduce this work but must preserve the same
ownership and exact-shape checks. Limits are cooperative logical bounds, not
process RSS limits or hard preemption; initial compilation is outside the
execution/publication deadline. The CLI stores no persistent history. Host
catalogs, observations, queries/calls in the pure profile and Anomalous native
execution remain absent. See the [session contract](../../docs/tools/matrix-submissions.md).

### F73 — Array indexing needs one checked failure contract

**Observation:** Existing shared array indexing has inconsistent failure
semantics: an out-of-range scalar/text array read returns its default value
(zero, false or empty text), while a tuple-array read reports an error. For
example, `[1] at 2` evaluates to zero, but `[(1, true)] at 2` fails. This behavior
predates the shell; introducing the evaluator made the inconsistency visible at
an interactive boundary.

**Current handling:** The pure evaluator preserves the shared language behavior.
A tuple-array failure rolls back the complete submission, including any earlier
new bindings in that submission. No shell-specific indexing rule has been added.

**Follow-up:** Establish a shared checked indexing API or language contract with
explicit success/failure values and consistent VM/native behavior. Test negative
indexes, exact-end indexes, empty arrays and each admitted element shape. Avoid
silently replacing a missing row with a valid-looking default while documenting
how existing default-returning indexing remains compatible or migrates.

### F74 — Nested generic resolution repeated work exponentially

**Observation:** The session corpus exposed a compiler stall on a small nested
array expression. Shared `type_checker::resolve_type()` recursively resolved
each generic argument once to build the canonical name, then resolved it again
for instantiation. Built-in arrays do not cache a nominal instantiation, so each
additional nesting level doubled that repeated work. The issue affected normal
checking as well as submission compilation; input-size and nesting ceilings did
not make this implementation cost reasonable.

**Fixed:** Generic instantiation reuses the arguments already resolved while
forming the canonical name. The change preserves type semantics and existing
profile depth ceilings. A 24-level nested-array regression exercises check-only
admission, session compilation and retained-data restoration; the CLI corpus
also exercises 20 levels. A local 20-level check fell from approximately 9.8
seconds before the fix to 0.03 seconds afterward. This is a regression
observation, not a portable benchmark guarantee; the tests guard the algorithmic
path without asserting a machine-specific latency target.
## Project builds and configuration — 2026-10-29

### F79 — Build reuse needs compiler input identities, not file extensions

**Observation:** The initial driver recompiled every project after checking it.
The analyzer's `sources` array contained only imported diagnostic snapshots, so
it was not a usable build dependency inventory. Scanning only `.ny`/`.matrix`
files would miss arbitrary-extension textual includes and binary libraries;
tracking only previously resolved files would miss a newly shadowing import.
The compiler also combines an executable's import graph into one program, so
parallel source compilation cannot be added solely in the driver.

**Implemented:** Fresh analysis now reports exact consumed-file SHA-256
identities and explicit completeness. The driver keeps analysis fresh, then
reuses a validated artifact when inputs, settings and tools agree. Independent
project references and VM/native output targets provide bounded parallel work.
NILData becomes the default project manifest, description and cache notation;
JSON and a bounded YAML project reader/writer remain compatible. The standard
library's serialization formats and editor/SDK protocols retain their contracts.
Input protection remains active when cache reuse is unavailable, and reserved
state paths cannot overlap project inputs or artifacts.
See [NIL-0022](../../docs/design/NIL-0022-incremental-project-builds.md).

**Remaining friction:** A warm build still parses and checks the complete graph,
and a single executable remains one compilation job. Reusable library targets
and finer-grained parallelism need a separate compilation contract. Dependency
waves can leave workers idle while an unrelated slow project finishes. Output
lock contention fails instead of waiting for another driver. Filesystem inputs
and the host linker installation must remain stable during a build; dependency
digests do not create a filesystem snapshot. NILData conversion also discards
comments and formatting; schema-aware completion and comment-preserving edits
remain useful follow-up work for human project authoring.

## Dynamic values and Boolean vocabulary — 2026-10-29

### F80 — Dynamic storage needs a value contract across every boundary

**Observation:** The internal `any` spelling erased static checks without
providing runtime type identity. Reusing it for public dynamic values would make
later extraction unsafe, particularly for pointers, classes, and borrowed
storage. Several existing Boolean conversions also normalized arbitrary nonzero
numbers, contrary to the intended two-value numeric contract. Boolean patterns
retained their source spelling, which would misinterpret `yes` and uppercase
Matrix literals during lowering.

**Implementation:** A distinct `anything` box carries a canonical concrete type
and an initialized value. Assignment changes the binding's box; extraction and
type tests check identity. `nil.std.core.try_as` expresses an expected mismatch
through `Option`, while explicit extraction reports expected and actual types.
The ownership checker, NIL loader, VM, native runtime, and debugger share the
same boundaries. `boolean`/`flag` and `yes`/`no` use the existing Boolean type,
with numeric conversion restricted to zero and one. Patterns, annotations,
preprocessing, completion, and highlighting need the same vocabulary.
See [NIL-0023](../../docs/design/NIL-0023-dynamic-values-and-booleans.md).

**Bugs fixed during validation:** Native caller-reference cells now keep their
current managed payload rooted after a callee replaces it and returns. Dynamic
reference cells start from their real initializer rather than a fabricated zero.
Parallel workers report invalid Boolean conversions through the joined worker
error protocol. Malformed Ny call syntax now produces a parse error instead of
dereferencing a missing expression.

**Remaining friction:** Type recovery and value conversion are separate steps:
recovering text from a dynamic box does not also parse a number. This keeps
failure explicit but deserves clear examples in the language guide. Native
source function values still need their own callable ABI before they can be
boxed. Raw-pointer boxes retain existing manual lifetime obligations. General
runtime member dispatch would require a separate checked reflection contract.

### F81 — Preprocessed diagnostics need original-source line maps

**Observation:** A Matrix parse error after `@define`/`@if` can render at line
zero without a source excerpt. The same malformed expression in an ordinary
page has its line and caret. The current parser deliberately suppresses spans
after transformations it cannot map; includes and multiline macro expansion can
otherwise point diagnostics or editor actions at unrelated source.

**Next-version work:** Add original-file and line provenance to preprocessor
output, independently of editable byte spans. Diagnostics can then identify the
origin and expansion chain while rename/fix operations continue to require exact
source ranges. Simply retaining transformed offsets would make the message look
more precise while risking incorrect editor edits, so the existing suppression
remains until that mapping is available.


## Co-located tests — 2026-10-29

### F82 — Test syntax needs an executable shared contract

**Observation:** Ny retained test declarations and the compiler exposed a test
build mode, but ordinary compilation never selected it. Runtime registration
referenced an unavailable testing library, assertions lacked complete lowering,
and Matrix had no inline assertion statement. A source block that merely parses
cannot provide test coverage.

**Implementation:** Both frontends now share checked named cases, annotated test
functions, suites, lexical inline test regions and production exclusion.
`niltest` uses compiler discovery and isolated processes on the VM and native
routes. `nilbuild test` and VS Code Test Explorer consume the same contract.
The Matrix-authored `nil.std.testing` includes its own co-located cases and
checked Option/Result extraction. See [NIL-0024](../../docs/design/NIL-0024-colocated-testing.md).

**Bugs found and fixed:** AST annotation names were being compared as serialized
annotations, dropping suite labels and test-only behavior. Standalone wrappers
needed retained ownership proof before lowering owned buffers. Generic functions
silently lost their attached cases when code generation skipped the generic
body. The native harness needed the supported annotated console ABI for stderr.
Direct imports of Option and Result omitted the traits their implementations
require; those modules now declare that dependency. The new Matrix helpers also
reproduced and fixed F35's generic-parameter comma bug.

**Remaining work:** Property generators, aggregate deep equality, tolerance-based
floating checks, coverage and test debugging profiles are not implemented.
Inline checks need a case to call their enclosing function with meaningful
inputs. Source tests imported from dependencies participate in discovery and
can be selected by suite. Native source function values still preclude a
callback-based test registry. F81's preprocessor source-map limitation applies
to tests as well.

### F83 — The existing UI experiments have no complete runtime provider

**Observation:** `packages/ny.ui.mimic` contains declarations and simulated window
identities for an absent `ml_mimic` provider. `nilaix/native` is outside the main
build and references missing interfaces. Neither is a sound implementation base
for a library advertised as usable across both execution routes.

**Direction:** Rebuild the public API in Matrix under `nil.std.ui`, with a small
shared window/event provider, explicit checked resource lifetimes, and pure
layout/widget behavior tested through niltest. Start on Linux with portable
library boundaries. Polling typed events avoids assuming the unimplemented
native function-value callback ABI. Real display tests must complement headless
logic tests; accessibility, Unicode text shaping, clipboard, and platform
backends require explicit implementation and evidence before support claims.

**Implemented foundation:** `nil.std.ui` now has a Matrix public API and shared
optional GTK 4 provider. Real windows, layouts, controls, copied typed events,
strict resource lifetimes and explicit text/flag model synchronization replace
simulated identities for this new API. `tests/tools/ui_display_contract.py`
drives actual keyboard and close events on a private authenticated display;
co-located model tests need no display. The old experiments remain separate.
See [NIL-0025](../../docs/design/NIL-0025-matrix-desktop-ui.md) for boundaries
and outstanding widget/platform work.

### F84 — Folded declaration collisions must identify the conflicting names

**Observed:** A record named `TextModel` and a factory named `text-model` resolve
to the same Matrix identity. The compiler accepted both, then reported that the
record had no `content` field because its symbol described the function.

**Fixed:** Matrix diagnoses the colliding spellings at the declaration, including
the earlier line. The shared checker rejects different declaration kinds with
the same module identity. Tests cover declaration order, visibility, Ny, and
valid extension/test names. The library factories are `create-text-model` and
`create-flag-model`.

**Constructor follow-up.** `build TextModel` and `raise TextModel` preserve
the imported type when a local is called `text-model`. An exact-name local
also leaves field validation intact. Expressions still resolve the local.
Competing imported constructors need qualification or one named selector.
See [NIL-0050](../../docs/design/NIL-0050-matrix-constructor-lookup.md) and the
[source and binary regression](../../tests/tools/matrix_constructor_lookup.py).

### F85 — Pattern arms need an explicit boundary for nested conditionals

**Observed:** Both a `consider` arm and an ordinary conditional begin with
`when`. Without a closing arm boundary, a conditional immediately inside an arm
was parsed as another pattern and produced misleading errors at `equals`.

**Fixed:** Statement arms accept `then begin block ... end block`; the wildcard
can use `otherwise begin block ... end block`. Existing unbracketed arms remain
valid. The explicit form supports nested conditionals, loops and matches with
the same lexical scope and return behavior. `block` remains contextual.
`tests/matrix/consider_block_contract.py` checks nested control flow, guards,
scope, and missing boundaries on VM/native paths.

### F86 — Nested generic applications and error propagation need clearer prose

**Observed:** `Result of Option of Event, text` does not express a unique
application boundary: the inner `of` consumes the comma. The UI API uses the
named alias `PendingEvent` for `Option<Event>`, then `Result of PendingEvent,
text`. That is readable, but authors need an explicit grouping form for other
nested applications.

Copying and checking a UI event also requires forwarding several Result errors.
The current `consider` form is explicit and safe but creates deeply nested code.
A future checked propagation form or compositional Result helpers could retain
the operation's diagnostic context while reducing this repetition. Neither
automatic unwrapping nor fallback values should hide failures.

### F87 — Generic enum assignments must retain the checked destination type

**Observed:** The UI event decoder assigned `Option.Some` to an existing
`Option<Widget>` local. VM execution worked, but native compilation rejected the
constructor because its concrete enum schema was missing. Written local type
annotations retained short payload names, and assignment lowering did not pass
the checked destination type to the constructor.

**Fixed:** Annotated bindings retain canonical checked types, and assignment
RHS lowering receives the destination context. Paired Ny/Matrix fixtures cover
local and record-field assignments of `Option<Record>`, with side effects
proving each payload is evaluated once. They run through textual/binary NIL,
bundles, LLVM JIT and AOT. This does not extend native global storage to enums.

### F88 — A generated document needs multiline interpolation before it needs a document type

**Observed:** Every generator written against the framework builds its output
by concatenation, because a `formatted` literal was confined to one physical
source line (NIL-0014) and a raw `begin text` block carried no holes. The
result is the shape this framework exists to avoid: the document's structure
spread across bindings and `plus` chains, its control flow outside the markup,
and no check that the output is even balanced. Writing a page shell by hand
produced four bindings and six concatenations for eleven tags.

A second, quieter cost: `MATRIX-GUIDE.md` documented none of `formatted`,
`collect begin query` or `begin pattern`, all of which had shipped. An agent
writing Matrix from the guide therefore could not have used them even where
they applied.

**Fixed:** `formatted` in front of `begin text` opts a raw block into
interpolation, keeping every raw-block rule — line-anchored terminator, common
indentation removed, deeper indentation kept, no escapes — and adding holes. A
single hole still stays on one physical line. Indentation removal applies to
literal segments only: the lexer records the source offset each dedented line
starts at and maps every piece back through it, so hole tokens keep their
original coordinates and NIL-0014's editing contract holds unchanged. The
block emits the token stream the quoted form already emitted, so the parser,
checker, lowering, VM and native routes needed no change at all. The three
shipped constructs are now documented in the guide and asserted by
`tests/matrix/execution/guide-constructs.matrix` and
`guide-queries-patterns.matrix`.

**Ny parity:** `$"""` now opens the same raw formatted block. The opener
must end its line; the first later line beginning with `"""` closes the block
and permits an expression continuation such as a call's closing `)`. Both
surfaces share the interpolation scanner and preserve original hole spans.
Structured document support followed in F89 and
[NIL-0027](../../docs/design/NIL-0027-structured-markup.md) §3.

### F89 — A document assembled from fragments cannot be checked or escaped

**Observed:** F88 gave a generator readable interpolation, and left the real
problem untouched: the control flow still lived outside the document. A page
shell was still four bindings and a conditional that produced two different
strings of tags, nothing checked that the result was balanced, and every
interpolated value carried whatever escaping its author remembered. The
escaping is the part that cannot be fixed by discipline — the correct escape
differs between element content, an attribute value and a URL attribute, and a
string does not know which one it landed in.

**Fixed:** `begin markup` (NIL-0027 §3). The literal segments are parsed as
markup at compile time, so unbalanced elements and unterminated directives are
compile errors, and each hole is escaped for the position it occupies. The
block's value is a `nil.std.markup.document`, a distinct type whose whole job
is that an already-escaped fragment composed into another document is spliced
rather than escaped twice. `{raw ...}` is the single, greppable way to bypass
escaping. Control flow is written with the language's own words inside the
document, and every arm must leave the element stack as it found it.

Three things fell out of building it, each recorded where it belongs:

- The node tree the design record specified cannot execute natively, and would
  have bought only the capability that was already deferred. The value is
  serialized at compile time instead; NIL-0027 §3.6 records the reversal.
- `nil.std.text::to_lower` reaches `_char_code`, which has no native ABI, so a
  page that used it compiled for the VM and failed natively. The URL scheme
  check folds case with `replace`. Making `to_lower` native is open work.
- The checker spells `text` as `String` internally while the diagnostic
  renderer prints `text`, so a comparison against `"text"` alone fails while
  reporting that it got `text`. Any new check over text types must accept both
  spellings.

**Ny reached parity the same day.** `markup_structure` holds the document
parsing, the checks and the escape decisions; each frontend supplies only its
own directive words (`{if}`/`{for}` in Ny, `{when}`/`{repeat}` in Matrix) and
its own expression lexing. Ny opens a block with `$markup` rather than the
`markup { ... }` the design record first guessed: a markup block is full of
braces, so a brace-delimited block would end at the first `}` in a stylesheet.
Two frictions showed up only on the Ny side — the sigil skips six characters
after the already-consumed `$`, not seven, and Ny names an imported type by its
short spelling, so the document type has to be recognised by declaration rather
than by name.

**Remaining:** whitespace is emitted as written, so
a composed document keeps its own indentation; a compact renderer and the XML
dialect are future work. Element and attribute names are fixed, so dynamic
attribute sets (`data-*` generation) still need a design.

### F90 — A Matrix database exposed missing durable-host mechanisms

**Observed:** Enigma could encode its evidence and revocation state in Matrix,
but atomic byte publication did not synchronize the parent directory, stream
flush was not an `fsync`, and no context-owned writer lock existed. Private
directory creation, owner/mode verdicts, SHA-256, and an explicit end-of-input
result were also missing. Native providers were absent for existing byte-text
helpers and `random.hex`, despite their public declarations.

**Implemented:** [NIL-0028](../../docs/design/NIL-0028-durable-files-and-locks.md)
adds durable publication, directory synchronization, and nonblocking locks whose
descriptors belong to the runtime context. [NIL-0029](../../docs/design/NIL-0029-private-entries-and-digests.md)
adds private entries and a standalone digest; [NIL-0030](../../docs/design/NIL-0030-end-of-input.md)
separates EOF from a blank line and input failure. Shared native providers fill
the byte-text and entropy gaps. Database policy remains in Enigma.

Review added regressions for slash-terminated directory symlinks, which bypass
POSIX final-component no-follow checks unless rejected, and failed embedded
input streams with zero `errno`, which must not be mistaken for EOF.

**Evidence and boundary:** Shared helper and embedded runtime tests, paired
Ny/Matrix interpreter text/binary and AOT/JIT routes, plus Enigma's independent
filesystem and restart oracle exercise the source-runtime profile. Unsupported
platforms fail closed for the POSIX filesystem additions. These checks do not
qualify a release SDK, hardware power loss, hostile storage ancestry, or a
database rollback defense. Existing atomic-write and stream-flush semantics
remain unchanged.

### F91 — Text choice fields need the same aliases as their enum schemas

**Observed:** Enigma's typed discovery pattern stores `Option of text` in a
record. VM execution worked, but native compilation refused the field as
opaque: the field metadata said `Option<String>` while its concrete enum
schema said `Option<text>`. Qualification did not change the failure. The same
shape with a numeric payload worked. Both Ny and Matrix reproduced the mismatch
in records and classes, including `Result<text,text>`.

**Implemented:** Record and class field emission now uses the same recursive
primitive-alias canonicalization as concrete enum schemas and function types.
Nominal owners remain intact, and native lookup keeps its exact schema checks.
Paired `choice-text-fields` fixtures exercise construction, field reads,
mutation, and methods across the standard execution routes.

**Earlier storage limitation:** An independent discovery probe also confirmed
that native arrays of nominal records were outside the scalar-array profile,
both as locals and aggregate fields. F07 now adds explicit record, choice and
nested-array layout and GC contracts, with separate class/reference and
initialized recursive-schema support. Enigma
uses a bounded typed report batch with primitive columns and checked element
access; its durable interchange still returns report objects.

### F92 — A retained application object can outlive its file lock

**Observed:** Enigma's importable durable session retains a positive lock token
in a Matrix object. Embedded VM invocation completion retires all file locks,
even when application objects remain reachable. The token alone therefore
cannot establish that a later call still owns the writer lock. Releasing and
reacquiring to test it would introduce a writer race and could admit stale
application state.

**Implemented:** `nil.std.io.file_lock_is_held(token)` returns a checked current
execution-context ownership verdict without path access or lock mutation.
Missing, stale, foreign, zero, and negative tokens answer false; unsupported
platforms return an error. It does not extend lock lifetime or turn the token
into an authentication credential.

Paired Ny/Matrix routes check live and released verdicts. Embedded VM lifecycle
and native context tests check foreign contexts and retirement after completion,
reset, replacement, faults, and teardown; malformed result schemas remain
rejected by the ordinary-I/O ABI checks.

### F93 — A later local binding can rename an imported choice constructor

**Status:** Fixed on the November 26 hardening branch, with lexical parser,
completion and six-route execution regressions. Platform SDK qualification
remains separate from this source fix.

**Observed:** While building Enigma's durable client, a local binding named
`result` in one paragraph changed `Result.Error` construction in an earlier,
unrelated paragraph. Both source variants passed type checking. With the local
name `result`, generated NIL called an unresolved function `Error` instead of
constructing the checked Result variant; execution failed with an unknown-call
error, or the exact-signature loader check rejected that call first.

Minimal reproducer:

```matrix
book findings.result_shadow
read nil.std.core.result

answer returns Result of number, text begin paragraph
    give Result.Error holding "failure"
end paragraph

later returns number begin paragraph
    value result as number is 7
    give result
end paragraph
```

The parser's declaration pre-scan records local bindings in a page-wide name
map. `resolve_name` then folds the unqualified imported owner `Result` to the
local spelling `result`, including in another paragraph. This is broader than
a same-scope shadowing rule: merely declaring the later local changes the
earlier constructor's emitted identity.

**Historical workaround and boundary:** Renaming the local to `gathered` restores the
Result constructor and the isolated program executes correctly. Enigma uses
that source workaround. Avoid local or parameter names differing only in case
from imported type names within a page until resolution becomes lexical or
reports the collision before code generation. No compiler behavior, loader
provenance check, or ABI rule was relaxed in that application workaround.

The compiler now pre-scans only module declarations. Locals and parameters use
lexical scopes with activation after the initializer, and completion resolves
names at its cursor position. The retained baseline reproduces the old unknown
`Error` call; `matrix.routes.lexical-name-scopes` now executes the constructor,
nested shadowing and restored outer bindings across all six routes.

### F94 — Comparing variants needs a source diagnostic

**Observed:** Antimatter's first Matrix HTTP endpoint compared two members of
a request-method choice with `does not equal`. The compiler accepted the
expression and emitted `CMP_NE`, which the interpreter rejected when the
first request arrived. The native backend already rejects enum operands.

**Fixed:** The shared type checker diagnoses comparison operators on choice
and enum operands. Matrix advises `consider` and Ny advises `match`. Variant
matching and scalar payload comparisons use the same existing operations.
Unchecked and previously built NIL still receive the original runtime rejection.

### F95 — A generic implementation needs its complete receiver type

The [iterator tests](../../tests/tools/trait_members.py) put a packet of
numbers in a generic reader and call a paragraph returning `T.Item`.
Matrix originally emitted a bare reader as the receiver. The interpreted
routes could run it, but native compilation needed the exact packet layout.
Both named and inherent implementations now retain their declared type
parameters in the receiver. The checker validates their bounds and the
emitter substitutes the projected result into the concrete NIL signature.

A separate import test gives the contract's book and the implementation's
book different paragraphs named `rate`. An inherited body calls the
paragraph in the contract's book. Calls through `my` still select the
receiver's implementation, including its overrides.

### F96 — A generic method needs the receiver's module

Two books each declared a generic packet with a default `peek` paragraph.
Reversing the reads changed both answers because the emitter keyed both
methods by the short name. The [import-order test](../../tests/tools/trait_module_identity.py)
keeps the call order fixed and reverses only the reads. It also checks
the case where the two results have different types.

In the same example, a local called `packet` collided with `Packet`.
The pre-scan now registers generic record names with the other types, so the
diagnostic points at the local binding before the call loses its receiver.

### F97 — An associated type belongs to its declaration's parameter

Matrix used to drop the parameter clause in `Output of type T meeting Cursor
means T.Item`. Even when the parameter survived parsing, a paragraph with
its own `T` could change the result of `Output of Meter`. The
[projection tests](../../tests/tools/trait_projections.py) bind the outer
parameter to a text source and the alias or record to a numeric one.
They check typed returns, scalar fields and arrays in both languages.

### F98 — A fresh choice can carry a checked class handle

The Anomalous settings reader returned a class on success and text on
failure. Checking either arm as `any` rejected the entire paragraph, even
for the text case. The shared checker now verifies the choice owner, arm,
arity and payload against the destination. This applies only to construction.
An existing choice retains its exact static type.

The [paired regression](../../tests/tools/class_result.py) observes the
same handle after two unwraps and after a nested optional round trip.
The [loader checks](../../tests/class_vm_tests.cpp) cover both text and
binary NIL, including a derived object's virtual method through a base view.

### F99 — Imports can hide another book's choice constructors

While compiling a consumer of both `nil.std.ui` and `nilwebview`, the
compiler reported unresolved storage for `EventKind` inside the provider
books. Both declare that choice. One has `Clicked` and the other has
`Ready`. The early member-constructor check looked only at the most recently
registered short name, before lowering could resolve the qualified owner.

The emitter now checks the current book first for unqualified unit and
payload constructors. The paired books in
[the enum contract](../../tests/tools/qualified_enum_contract.py) exercise
shared and distinct alternatives with Ny and Matrix callers.

### F100 — A Ny program could not hand a host routine bytes

**Status:** Fixed in the current development worktree. Recorded as
[NIL-0040](../../docs/design/NIL-0040-host-calls-take-a-typed-pointer.md).

**Evidence:** Writing a reader for a foreign binary format in Ny needs one
thing from the host boundary: give a host routine a buffer and a length. That
was unreachable, and in two places at once, each of which only appears at a
later stage than the last.

A declaration of `fn take(data: ptr<u8>, length: i64) -> i64` type-checked,
appeared in reflection with its parameter typed `ptr<u8>`, and lowered to
`INTEROP_CALL host take 2 i64 ptr<u8>,i64`. Native codegen then refused the
operand, because the host profile admitted only `i64`, `f64` and `text`:

```
[NativeCodegen] host symbol 'take' received an operand of type 'ptr<u8>'
                where 'i64, f64 or text' was required in function 'main'
```

`text` is not a substitute: it is NUL-terminated and so cannot carry a zero
byte, and there is no idiomatic way to build arbitrary bytes as one.

Widening the profile exposed the second limit, which is only visible once the
object is linked. `allocate<T>` lowered to `calloc` and `deallocate` to
`free` outside the collected mode, including under `--freestanding`, so the
object of any program that allocated carried `U calloc` and `U free`. A
freestanding target has no libc, and a vessel's import surface is checked
precisely to keep such names out. The buffer could not be passed, and it could
not be obtained either.

Both now go through the mechanism that was already there for text
concatenation: `nyrt_alloc`, over the region a host installs. It zeroes what
it returns, so the `calloc` contract holds. A freestanding `deallocate` emits
nothing, because the region is released whole by `nyrt_context_end`.

[The freestanding contract test](../../tests/tools/freestanding_runtime_contract.py)
gained a round trip rather than a compile check: the program allocates four
bytes from the host's region, writes known values, passes the address and
length, and the host reads every byte back and returns the count. Distinct
exit codes separate a null pointer, a wrong length and wrong bytes. The suite
reports **16 checks passed**, and the linked object now imports only
`nyrt_*` names and the host symbol, with no libc name at all.

**Design friction worth keeping:** the restriction lived three stages away
from where a reader would look for it. Source, reflection and NIL all accepted
`ptr<u8>`; only the last lowering step did not. A capability that compiles to
NIL is not a capability, and this is the second finding in this document to
turn on that distinction.


### F102 — Appending to converted text could leave its length unchanged

A padding loop that appended a byte to `to_bytes("ACL1")` kept reading
length four. The interpreter stored converted text and file reads in a
compact byte vector. Its append operation handled only generic array slots.
[NIL-0055](../../docs/design/NIL-0055-compact-byte-array-growth.md) keeps
compact storage and gives it the same growth and indexing operations. The
[Matrix regression](../../tests/matrix/execution/byte-access.matrix) checks
that an alias observes the appended byte and the reserved capacity.

### F101 — Importing an existing SQLite file could create it

**Fixed on the tested Linux interpreter.** Matrix and Ny could open
SQLite for writing, even when the caller only needed a consistent view of
another application's database. A missing path created an empty file.
The optional [read-only driver](../../docs/design/NIL-0053-read-only-sqlite.md)
uses the same handles. The provider test checks missing paths and the
[language test](../../tests/tools/database_readonly.py) reads a bound
row, attempts a write and compares the source bytes after each frontend.

### F103 — Freestanding logical expressions could fail to link

**Fixed on native Linux x86-64.** A Ny program using `and` and `or` in
Anomalous imported `nyrt_bool_i64`, which the freestanding archive lacked.
The [framework regression](../../docs/design/NIL-0241-freestanding-boolean-integration.md)
now links and runs a generated object with that archive at two addresses.
It checks both logical operators and the strict 0 or 1 integer conversion.

### F104 — A freestanding host could not call a Ny function directly

**Status:** Fixed for x86-64 ELF. Verified on Linux with LLVM 18.1.3.

**Evidence:** A Ny function taking two `i64` values and a `ptr<i32>`
compiled to unbundled NIL with its qualified name intact. Adding a dummy
`main` to satisfy the native program route produced `__ny_entry` and five
runtime imports. The unused function disappeared. Calling it from `main`
retained the body with internal linkage.

Under [NIL-0236](../../docs/design/NIL-0236-freestanding-export.md) the
[reproducer](../../docs/advanced/freestanding-targets.md#exporting-one-function)
exports only `reply__result` and imports nothing. The
[native caller](../../tests/tools/freestanding_export_contract.py) linked
separate Ny and Matrix objects above 4 GiB without a runtime. It verified
the full 64-bit return value, the unchanged slot on success and a write
confined to the four-byte slot on failure.

**Next step / acceptance:** Keep `nil.freestanding-export` alongside
`nil.native-symbol-surface` and `nil.freestanding-runtime`. All three
passed on the tested host.

### F105 — A Darwin caller could not link a freestanding export

**Status:** Fixed for x86-64 macOS object emission. The manual example
passed on Linux with LLVM 18.1.3.

**Evidence:** The assembler from F104 rejected
`--target x86_64-apple-macos11 --export reply__result` with its ELF
target diagnostic. The Darwin caller needs a Mach-O object defining
`_reply__result`. The qualified name in textual NIL is `reply__result`.

[NIL-0237](../../docs/design/NIL-0237-darwin-freestanding-export.md)
keeps that name during selection and lets LLVM add the target prefix.
The [manual check](../../docs/advanced/freestanding-targets.md#darwin-x86-64)
produced a relocatable object with the single expected global, one
`__text` section, no undefined symbols and no relocations. The assembler
also accepted `x86_64-apple-darwin` and rejected an iOS target.

**Next step / acceptance:** Keep the Mach-O object checks and the ELF
caller together in `nil.freestanding-export`. A consumer that runs a
linked Mach-O image must verify its own startup and calling convention.
