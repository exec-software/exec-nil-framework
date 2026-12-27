# Record, replay and compare proofs

A function can still compile after someone weakens a guarantee. To check
a revision, keep the old contract as a baseline. Ask whether the new one
admits every old input and preserves every promise made on those inputs.
Ny and Matrix share [one contract model](../language-reference/properties.md)
and the same review commands.

## Run the checks

Use a compiler built with `NIL_ENABLE_PROOFS=ON` and Z3. The
[review script](../../scripts/nilproof.py) runs from the framework source
checkout with Python 3. Recording needs only the compiler. Independent
replay and comparisons of changed formulas use a separate `cvc5` executable.
The script accepts `--compiler PATH` for record and replay, `--solver PATH`
for replay and compare, and repeated `-I DIR` for source lookup.
The SDK supplies the compiler. The script and cvc5 are separate.

From the repository root, put `nilcompiler` and `cvc5` on the search path.
These examples use no standard library. Omit `--no-stdlib` for an application
that needs the installed library. Use the same import roots for recording
and replay.

```sh
mkdir -p build/review
python3 scripts/nilproof.py record --no-stdlib examples/proofs/scan.ny > build/review/base.json
python3 scripts/nilproof.py replay --no-stdlib build/review/base.json examples/proofs/scan.ny
```

The [Ny scan](../../examples/proofs/scan.ny) has five checks covering
loop entry, one arbitrary iteration, safety and two return guarantees.
Repeat with [the Matrix version](../../examples/proofs/scan.matrix) by
changing the source extension in both commands.

## Catch a weaker guarantee

In a copy of the scan, remove only its second result clause. Keep the
implementation intact.

```sh
sed '/assert property(found, found == items.len()/d' examples/proofs/scan.ny > build/review/scan.ny
python3 scripts/nilproof.py record --no-stdlib build/review/scan.ny > build/review/proposed.json
python3 scripts/nilproof.py compare build/review/base.json build/review/proposed.json
```

Both functions pass verification. The comparison exits with status 1
and reports `first_negative weaker guarantee`. The remaining clause allows
the function to return the index of a positive element. Reversing the
arguments reports `preserved` because the extra clause strengthens the
contract. To run the same experiment in Matrix, remove the clause starting
with `giving found always found equals` from a copy of the Matrix program.

For a real change, record and replay the baseline at its original revision
and do the same for the candidate. Preserve each successful record under a
separate name. Treat the baseline as a reviewed build input. Comparing two
JSON files alone cannot establish where either came from.

| Finding | What to review |
| --- | --- |
| `stronger precondition` | Some previously accepted input no longer satisfies the requirements. |
| `weaker safety coverage` | A previously covered input has lost its guarantee of safe execution. Narrowing a guard on a tautology can do this. |
| `weaker guarantee` | Some result now permitted for a shared input would have violated an old result clause. |
| `removed` or `incompatible signature` | A checked function disappeared, changed its qualified name, or changed its parameter or result types. |
| `preserved` | The new contract implies the required old promises. The implementation, obligations and source bytes may still differ. |
| `added` | The baseline did not contain this checked function. |

Matching uses qualified function names and positional parameter types.
Keep module names aligned for cross-language comparisons. A changed loop
invariant can change the obligations while preserving the external contract.
The comparison concerns checked functions. It does not assess API visibility,
named-argument compatibility or the behavior of unrestricted code.

## Automate a comparison

Use `python3 scripts/nilproof.py compare --json BEFORE AFTER` to emit
`nil.proof.diff.v1` with the same exit status. Here is the output for the
weaker Ny scan above, formatted for readability.

```json
{
  "schema": "nil.proof.diff.v1",
  "preserved": false,
  "sources_changed": true,
  "obligations_changed": true,
  "functions": [
    {"name": "first_negative", "findings": ["weaker guarantee"]}
  ]
}
```

A leading comment changes the source digest and may shift every line.
`obligations_changed` ignores line numbers and compares the recorded
expressions, signatures and query outcomes. Equivalent formulas written
differently can change this flag while `preserved` stays true. Require
exit status zero and `preserved` for a passing comparison.

## Read the result

- **0** means successful recording, successful replay, or no contract regression.
- **1** means a regression, stale record, replay disagreement or no obligations
  to replay. Empty records are useful when a revision removes the last contract.
- **2** means the check could not be completed, for example due to failed
  analysis, malformed evidence, a missing required tool or a solver timeout.

Replay reanalyzes the saved sources and compares the complete versioned
record, including the Z3 version, before asking cvc5 to check the regenerated
queries. Moving a checkout with identical inputs is fine. Even a comment edit
changes source identity. An inconclusive answer never counts as a pass.

The compiler exposes the same data with [`--analyze --proof-record`](../analysis-api.md#proof-records).
Records contain source digests, declaration names, lines and mathematical
expressions that may disclose constants or implementation details. Review
them before sharing. The second solver checks the exported conditions.
Both checks still rely on the compiler's translation of the source. Neither
certifies a machine-code artifact or supplies an independently checkable
proof term. See [NIL-0033](../design/NIL-0033-checked-properties.md#verification-records)
for the comparison rules and trust boundary.
