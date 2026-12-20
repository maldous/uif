"""Reconcile the edition totals and cited evidence in the delivery inventory."""
from collections import Counter
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
ACCOUNTS = ROOT / "docs/architecture/state-machines"


def rows(path, prefix):
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("| " + prefix):
            yield [cell.strip() for cell in line.strip("|").split("|")]


class BoundaryTrace(unittest.TestCase):
    def test_rule_coverage(self):
        inventory = ACCOUNTS / "README.md"
        index = ROOT / "docs/operations/receipt-index.md"
        evidence = {}
        for key, edition, level, reference, limit in rows(index, "UIF-"):
            self.assertNotIn((edition, key), evidence)
            self.assertIn(level, {"declared", "fixture", "observed"})
            self.assertTrue(limit)
            evidence[edition, key] = reference

        counts = Counter()
        for key, edition, route, state, guard, effect, source in rows(inventory, "UIF-"):
            self.assertTrue(state and guard and effect)
            for reference in (source, evidence.pop((edition, key))):
                path, symbol = reference.split("#")
                file = (ROOT / path).resolve()
                self.assertTrue(any(file.is_relative_to(ROOT / root)
                                    for root in ("docs", "tools", "tests")))
                target = "## " + symbol if path.endswith(".md") else "def " + symbol + "("
                self.assertTrue(any(line.lstrip().startswith(target)
                                    for line in file.read_text(encoding="utf-8").splitlines()), reference)
            counts[edition, route] += 1
        self.assertFalse(evidence)

        for path in ACCOUNTS.glob("*.md"):
            ids = re.findall(r"^## `UIF-[A-Z-]+`", path.read_text(encoding="utf-8"), re.MULTILINE)
            counts["H1", "historical"] += len(ids)
        for prefix in ("D1", "H1"):
            (edition, commit, native, added, old, total), = rows(inventory, prefix + " ")
            self.assertRegex(commit, r"^[0-9a-f]{40}$")
            self.assertEqual([counts.pop((edition, route), 0)
                              for route in ("native", "UIF-added", "historical")],
                             [int(native), int(added), int(old)])
            self.assertEqual(int(total), int(native) + int(added) + int(old))
        self.assertFalse(counts)
