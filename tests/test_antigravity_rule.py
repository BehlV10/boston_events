"""The Antigravity rule for the Reddit roundups (.agents/rules/roundups.md). Antigravity silently
drops a rule whose frontmatter is missing or whose trigger it doesn't know, so check both."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULE = os.path.join(ROOT, ".agents", "rules", "roundups.md")


class AntigravityRoundupRule(unittest.TestCase):
    def test_frontmatter_and_size(self):
        with open(RULE, encoding="utf-8") as f:
            text = f.read()
        m = re.match(r"---\n(.*?)\n---\n", text, re.S)
        self.assertTrue(m, "rule needs YAML frontmatter")
        trigger = re.search(r"^trigger:\s*(\S+)\s*$", m.group(1), re.M)
        self.assertTrue(trigger and trigger.group(1) in ("always_on", "model_decision", "glob", "manual"))
        self.assertLess(len(text.encode("utf-8")), 24000)   # Antigravity's per-rule limit

    def test_points_at_the_sync(self):
        with open(RULE, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("generate_roundup.py", text)
        self.assertIn("--sync-only", text)
        self.assertIn("--city boston", text)

if __name__ == "__main__":
    unittest.main()
