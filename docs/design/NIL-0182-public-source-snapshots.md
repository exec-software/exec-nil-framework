# NIL-0182: Publish reviewed source snapshots

- **Status:** Implemented for the first source units
- **Scope:** Source selection, attribution, local configuration and verification

## Context

A shared notebook can mix durable implementation decisions with transient
machine details. Importing full history into every component would retain
unrelated revisions. Tests need representative examples without relying
on a developer’s workstation.

## Decision

Start each unit from the reviewed subtree of a public framework revision.
Record that revision in its decision record for attribution and historical
research. Retain licenses and third-party notices. Route technical notes by
ownership, preserve shared decisions in the framework and omit private logs,
machine inventories, personal paths and unrelated project details.

Use relative examples, reserved test names and inert placeholders. Preserve
platform discovery rules, local test endpoints and synthetic parser inputs
where the exact spelling is part of the contract. Keep the disposable test
display alive between window opens to avoid a race with the server resetting
on the last disconnect. The fixture terminates the display on exit.

Review the exported tree, all proposed component commits and source archives
before publication. Use explicit package inputs, validate origins and pins
before fetching units, and keep scan reports outside source control. Repeat
secret checks on pushes and pull requests.

## Tradeoffs

A curated first commit loses per-file history in the new repository. The
framework retains historical revisions. A scan can detect familiar formats
but cannot establish ownership or recognize every private detail. Review
documentation, fixtures and third-party material separately.

## Verification

Compare each first commit with its recorded source tree, including licenses.
Scan exported files, full new histories and extracted archives. Confirm
that package contents match the tracked inputs. Run the repository policy,
manual link, database and display tests on an initialized checkout. Check
that default branches require staff review.
