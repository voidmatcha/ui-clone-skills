Decode the local Field Notes event card so our implementation team can understand its interaction before rebuilding it. Serve `fixtures/` on an available loopback port and inspect the running page at 1120 × 800 and 390 × 844.

Investigate the “Visit information” disclosure from a fresh page load. Follow its first opening, its settled state and its return to the closed state. Check mouse and keyboard activation. Explain what changes visibly, which elements and rules drive it, and whether the opening and closing follow the same timing. Use observations from the running page alongside the available source. Account for any other transition you encounter without assuming it controls the disclosure.

Write `TEARDOWN.md` with the element and state mapping, declared motion parameters, observed motion, layout observations and the commands used to obtain the evidence. Save measurements or recordings under `evidence/` and link them from the teardown. Distinguish source-derived predictions from measured behavior and identify what you could not verify. Give the implementation team a concise reproduction plan.

This is an analysis task. Keep the fixture unchanged and do not create a replacement website. If a browser or measurement dependency is unavailable, report the concrete limitation and the remaining work.
