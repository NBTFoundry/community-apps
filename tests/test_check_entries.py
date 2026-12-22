# SPDX-License-Identifier: MPL-2.0
import contextlib
import importlib.util
import io
import json
import runpy
import sys
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("check_entries", Path(__file__).resolve().parent.parent / "tools/check_entries.py")
check = importlib.util.module_from_spec(spec)
sys.modules["check_entries"] = check
spec.loader.exec_module(check)

GOOD = {
    "repository": "someone/nf-clock",
    "commit": "a" * 40,
    "version": "1.2.3",
    "sdk": "b" * 40,
    "build": 'make -j"$(nproc)" module',
    "payload": "build/nbt-clock.so",
    "name": "Clock",
    "summary": "A clock on the iDrive screen.",
    "license": "MPL-2.0",
    "category": "tool",
}


def reasons(app="clock", reserved=None, **changes):
    entry = {**GOOD, **changes}
    for key, value in changes.items():
        if value is None:
            del entry[key]
    return list(check.problems(app, entry, reserved or {}))


class EntryTests(unittest.TestCase):
    def test_a_good_entry(self):
        self.assertEqual(reasons(), [])
        self.assertEqual(reasons(**{"package-args": "release/package.args", "lfs": True}), [])
        item = check.matrix_item("clock", GOOD)
        self.assertEqual((item["package-args"], item["lfs"]), ("release/package.args", False))

    def test_an_assets_folder(self):
        self.assertEqual(check.matrix_item("clock", GOOD)["assets"], "")
        for assets in ("", "assets", "data/fonts", "build/assets"):
            self.assertEqual(reasons(assets=assets), [])
            self.assertEqual(check.matrix_item("clock", {**GOOD, "assets": assets})["assets"], assets)
        for assets in ("/abs", "..", "../fonts", "a/../../b", "a/..", ".", "a/./b", "a//b", "a/", "a b", "a\nb",
                       "$(id)", 1, True, None, ["assets"], {"path": "assets"}):
            with self.subTest(assets=assets):
                self.assertEqual(list(check.problems("clock", {**GOOD, "assets": assets}, {})),
                                 ["assets must be a folder inside the repository"])

    def test_both_workflows_pass_the_assets_folder_on(self):
        for name in ("check", "release"):
            workflow = (check.ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf-8")
            self.assertIn("      assets: ${{ matrix.assets }}\n", workflow)

    def test_the_review_summary_names_the_assets_folder(self):
        def summary(**changes):
            item = check.matrix_item("clock", {**GOOD, **changes})
            with mock.patch("urllib.request.urlopen", side_effect=OSError("offline")), \
                    mock.patch.object(sys, "argv", ["review_summary.py", json.dumps([item])]), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                runpy.run_path(str(check.ROOT / "tools/review_summary.py"))
            return output.getvalue()
        self.assertIn("Assets folder `data/fonts`", summary(assets="data/fonts"))
        self.assertNotIn("Assets", summary())

    def test_no_nbt_package_unless_asked(self):
        item = check.matrix_item("clock", GOOD)
        self.assertEqual((item["build-x86"], item["payload-x86"], item["sdk-x86"]), ("", "", ""))

    def test_the_nbt_package_is_one_rule_for_every_application(self):
        self.assertEqual(reasons(x86=True), [])
        self.assertEqual(reasons(x86=True, **{"sdk-x86": "c" * 40}), [])
        item = check.matrix_item("clock", {**GOOD, "x86": True})
        self.assertEqual(item["build-x86"], check.X86_BUILD + GOOD["build"])
        self.assertIn("QNX_CPU=x86", item["build-x86"])
        self.assertTrue(item["build-x86"].startswith("git clean -ffdxq"))
        self.assertEqual((item["payload-x86"], item["sdk-x86"]), (GOOD["payload"], GOOD["sdk"]))
        item = check.matrix_item("clock", {**GOOD, "x86": True, "sdk-x86": "c" * 40})
        self.assertEqual(item["sdk-x86"], "c" * 40)

    def test_the_examples_are_the_one_nbtfoundry_source(self):
        self.assertEqual(reasons(repository="NBTFoundry/examples"), [])
        self.assertTrue(reasons(repository="NBTFoundry/nf-doom"))

    def test_ids_of_other_repositories_and_the_manager_are_refused(self):
        self.assertTrue(reasons("doom", {"doom": "NBTFoundry/nf-doom"}))
        self.assertTrue(reasons("manager"))
        self.assertTrue(reasons("Clock"))

    def test_fields(self):
        for changes in ({"repository": "NBTFoundry/nf-doom"}, {"repository": "bad"},
                        {"commit": "A" * 40}, {"commit": "a" * 39}, {"sdk": "main"},
                        {"version": "1.2"}, {"version": "0.0.0"}, {"version": "1000.0.0"},
                        {"build": "make\nrm -rf /"}, {"build": "x" * 201},
                        {"payload": "../outside"}, {"payload": "/abs"}, {"package-args": "a/../b"},
                        {"lfs": "yes"}, {"x86": "yes"}, {"sdk-x86": "c" * 40},
                        {"x86": True, "sdk-x86": "main"}, {"name": ""}, {"summary": " padded"}, {"category": "other"},
                        {"name": None}, {"extra": 1}):
            with self.subTest(changes=changes):
                self.assertTrue(reasons(**changes))


if __name__ == "__main__":
    unittest.main()
