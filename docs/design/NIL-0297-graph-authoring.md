# NIL-0297: Compose strict conditions and call graph declarations

**Status** Implemented December 31, 2026.

## Problem

Combining already evaluated Boolean results required a manual tree of
selections and extra literals. Calling a helper from a second graph
required spelling its name again. Invalid arguments discovered after
binding a literal could also change the IDs of the next successful edit.

## Decision

Package [strict conditions](../../hive/docs/adr/0045-strict-conditions.md)
and [declaration calls](../../hive/docs/adr/0046-declaration-calls.md)
in the existing SDK archive. Each additional Boolean in `all_of_values`
or `any_of_values` requires one selection. For example, a range check on
already computed coordinates can use `all_of_values(x >= 0, x < width)`.
A guard that protects access to a buffer still uses a callback with
`all_of` or `any_of`.

A caller can refer to a declaration without reading its body. Check
call inputs before allocating literal IDs. Preserve named calls and the
order of receiver and argument bindings. The same NIL type checker,
graph v1 encoding and VM operations serve the new helpers. Ny and
Matrix keep their existing Boolean and call semantics.

## Tradeoffs

Strict Boolean arguments execute even if the first one determines the
answer. Regeneration can shift IDs, so compare the functions and refresh
source maps. Reference by declaration does not import a module or place
a helper in the unit. The author must still include it. No implicit
runtime linking is introduced.

## Verification

```sh
./djinn setup --offline
./djinn package --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^hive[.](strict-conditions|author-calls|short-circuit|choices|deferred|scratchpad|sdk)$'
```

Compare explicit names and declaration targets byte for byte. Check both
VM encodings, the native path when enabled and a co-located graph test.
Confirm that rejected calls preserve the next ID, effect order and
shared literals. In Stillwater, compare a complete seed 37 render and
the named target counts across the regenerated graph.
