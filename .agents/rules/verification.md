---
trigger: always_on
---

# Verify before opening a PR

Keep this file in step between `boston_events` and `nyc_events`.

1. **Read every symbol you call.** Never reference a function, constant, or attribute from another module based on a grep hit or memory — open the file and verify its `def`, signature, and module scope first.
2. **Exercise every new branch in tests.** If you add a fallback, edge case, or filter (such as events outside the neighborhood circles, missing venues/addresses, or empty data), add a test case that actually hits that branch. Don't rely on synthetic fixtures that only cover the happy path.
3. **Isolate non-critical outputs.** Wrap unlisted, secondary, or extra page/file builders in `try/except` so a bug there cannot abort the main site or neighborhood build, print a warning with the error (never a silent `pass`), and test that a failure leaves the main pages intact.
4. **Audit `git diff` before opening a PR.** Re-read the full diff specifically checking imports, symbol names, untested branches, and failure blast radius. When touching `server.py` or page generators, run the relevant test modules before pushing.
