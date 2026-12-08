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
