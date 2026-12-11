# QUEUE.md — <project>: the jobs in order

The queue card. The operator sets the order; the integrator writes a
job file for the next row when a lane is free. Each row carries a token
estimate, counted as the context of every request added up, start-up
included.

| # | Job | Files it owns | Estimate | Needs decision | Status |
| --- | --- | --- | --- | --- | --- |
| 1 | <one line> | <paths> | <low> to <high> | <number, or none> | waiting, lane <letter>, handed off, or merged |

---
session-lanes © 2026 Evan Lee Turner · Licensed CC BY 4.0 · https://github.com/evanleeturner/session-lanes
