# SPDX-License-Identifier: MPL-2.0
"""What a merge releases: each entry without a published release."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class UnreleasedTests(unittest.TestCase):
    def left(self, released):
        entries = [{"app": "gripmap", "version": "1.1.3"}, {"app": "codriver", "version": "1.0.3"}]
        out = subprocess.run([sys.executable, "-I", str(ROOT / "tools/unreleased.py"), json.dumps(entries)],
                             input="\n".join(released), capture_output=True, text=True, check=True).stdout
        return [e["app"] for e in json.loads(out)]

    def test_a_published_version_is_not_released_again(self):
        self.assertEqual(self.left(["gripmap-v1.1.3", "codriver-v1.0.2"]), ["codriver"])
        self.assertEqual(self.left([]), ["gripmap", "codriver"])

    def test_the_plan_reads_releases_and_not_tags(self):
        """A tag pushed by hand before the run left its application without a release."""
        plan = (ROOT / ".github/workflows/release.yml").read_text().split("  release:\n")[0]
        self.assertIn("/releases?", plan)
        self.assertNotIn("git tag", plan)


if __name__ == "__main__":
    unittest.main()
