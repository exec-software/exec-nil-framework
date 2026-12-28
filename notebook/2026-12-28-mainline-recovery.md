# Recovering accepted work across the source split

## What the two checks found

The last monolithic tree at `10154fb` had 2,267 files. Expanding the
21 component revisions at `7666887` preserved all 2,267 paths. Of these,
2,249 matched in both content and Git mode. The 18 differences were three
executable bits, three extended ignore files, eight rewritten guides and
four reproducible packaging transforms. Compare against the commit pins.
The heads of the component branches continued moving during review.

The separate history check found that 99 of the 100 merged review heads
in the original inventory reached mainline. The remaining one was
`83c4e65`, merged into a branch after that branch's earlier integration.
Its [Matrix shell](../docs/tools/matrix-submissions.md) was already absent
from the last monolithic tree. The original tests also caught a difference
in how the current parser folds the spelling of shadowed bindings.

## What to repeat

Use the [recovery checks](../docs/design/NIL-0199-mainline-recovery.md)
together with the [source-unit checks](2026-12-28-source-units.md).
For each stacked review, check the head of every branch independently.
For example, a branch can receive new canvas or media code after the next
branch in the stack has diverged. A successful build of the last branch
says nothing about those additions.

Check a shell session from the installed SDK as well as the build tree.

```sh
printf 'value amount is 40\namount plus 2\n:quit\n' | nilcompiler --matrix-shell
```

The second submission should print `42`. This tests retained immutable
values in the hosted VM. Native applications use the ordinary Matrix
compilation route. The session does not run native code or system commands.

## Verify the source packages separately

The first Djinn export completed for all 21 pins. Comparing the archives
with Git identified three omissions. The linker needed `nil_binding.cpp`,
niltest needed its Hivemind project fixture and the editor needed its VSIX
file selection. The editor now specifies the selection in `package.json`
because Djinn excludes hidden files. A mounted checkout and a standalone
package produce the same VSIX contents.

After the fixes, the 21 archives contained 958 files. Their bytes and modes
matched the selected revisions. Only root Git ignore files and GitHub
metadata stayed outside the archives. [NIL-0210](../docs/design/NIL-0210-source-archive-coverage.md)
records the automated check and how to repeat it.
