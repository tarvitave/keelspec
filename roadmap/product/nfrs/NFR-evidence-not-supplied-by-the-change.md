---
id: NFR-evidence-not-supplied-by-the-change
title: The change being judged cannot supply its own gate evidence
category: security
threshold: Every evidence result a gate accepts is produced by the line or the CI job after the change exists, and is bound to that change's commit or tree hash. A result file inside the change's diff, product_dir or .keelspec/, or one bound to another commit, is refused.
---
A coding agent with a shell can write a SARIF file that reports no findings as easily
as it can write code. If the gate read that file, the scan would be whatever the
agent said it was. This is the same rule as NFR-external-builder-contained, applied
to evidence: the thing being judged does not get to write what judges it.
