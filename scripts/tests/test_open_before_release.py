#!/usr/bin/env python3
# Copyright (c) 2026 ROKCT INTELLIGENCE (PTY) LTD
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""An app is opened before its release, and one that doesn't open stays home (agent queue item 571)."""

import json
import pathlib
import unittest

import yaml

FLOWS = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows"


def jobs(name):
    return yaml.safe_load((FLOWS / name).read_text(encoding="utf-8-sig"))["jobs"]


class OpenBeforeRelease(unittest.TestCase):
    def test_a_release_waits_for_both_openings(self):
        release = jobs("universal-pipeline.yml")["release"]
        for job in ("verify-flutter", "open-app"):
            self.assertIn(job, release["needs"])
            self.assertIn(f"needs.{job}.result == 'success' || needs.{job}.result == 'skipped'", release["if"])

    def test_the_app_is_opened_at_the_commit_that_is_released(self):
        refs = jobs("universal-pipeline.yml")["open-app"]["with"]["refs"]
        refs = refs.replace("${{ github.event.repository.name }}", "radio").replace("${{ github.sha }}", "abc")
        self.assertEqual(json.loads(refs), {"radio": "abc"})

    def test_the_file_people_install_is_the_one_opened(self):
        steps = {s.get("name"): s for s in jobs("universal-flutter-verify.yml")["verify"]["steps"]}
        fetch = steps["Fetch the Opening Test"]["run"]
        self.assertLess(fetch.index("app-release.apk"), fetch.index("app-debug.apk"))
        for name in ("Run Emulator and Verify", "Run Emulator and Verify (Retry)"):
            self.assertIn("open_app.py", steps[name]["with"]["script"])


if __name__ == "__main__":
    unittest.main()
