# Ledger anchors

The score ledgers are hash-chained (`score_validation/ledger.py`): every record carries the SHA-256
of the previous one, so `verify` detects any edited or removed line. A chain on its own does not
prove that the whole file was not rewritten later, so the head of each private ledger is also
recorded here. A commit in this public repository fixes the time at which that head existed:
a later ledger whose first N records do not end in the hash below was rewritten.

The ledgers themselves are private and are not published. Anchors are added when a ledger is
first set up, at every formal read of a pre-registered plan, and before any hand-over.

| Recorded (UTC) | Ledger | Records | Last as-of date | Head hash (SHA-256 of the last record) |
|---|---|---|---|---|
| 2026-12-08 | BIST30 daily scores | 600 | 2026-12-07 | `9ab52fd19a81ba852f368cdaac164392e470bc4ee6e1890751bba881ffeab9de` |
| 2026-12-16 | BIST30 daily scores | 1200 | 2026-12-16 | `9a4f2e95e3212edefb32eedf42e97e35629521128f94044a5bc9a712dd043ef3` |
| 2026-12-16 | BIST100 daily scores | 1720 | 2026-12-16 | `bd550e05f872c8abdbd30aa705d30edf7f5a5fea604142a7482fe90f09ff61f0` |
| 2026-12-31 | BIST30 daily scores | 2640 | 2026-12-29 | `87e908ebfc0e7fd9f904a1c8bae7c657de33414c95e660755c4bae48033a3c29` |
| 2026-12-31 | BIST100 daily scores | 6520 | 2026-12-29 | `3b85f66e3b844b0869c94a568f49c12029bcedcbb42f6ef202cf62e92a128c22` |
