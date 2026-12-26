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
"""A published version keeps its files (Ray 2026-12-15, Sticks 1.2.34).

Runs the release workflow's REAL bash for a tag that is there already, with a `gh` that only writes down what it is asked.

Run:  python3 scripts/tests/test_published_files_stay.py
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

FLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "universal-release.yml"
GH = """#!/usr/bin/env bash
case "$*" in
  "release view"*assets*) echo "$HAS" ;;
  "release view"*) exit 0 ;;
  *) echo "$1 $2" >> asked ;;
esac
"""


class PublishedFilesStay(unittest.TestCase):
    def asked(self, files, prerelease="false"):
        jobs = yaml.safe_load(FLOW.read_text(encoding="utf-8-sig"))["jobs"]
        run = next(s["run"] for s in jobs["release"]["steps"] if "is already published" in s.get("run", ""))
        # From "is this release there already?" to the end of its branch.
        start = run.rindex("if gh release view", 0, run.index("is already published"))
        run = run[start : run.index("\nelse", start)] + "\nfi\n"
        run = run.replace("${{ env.IS_PRERELEASE }}", prerelease)
        self.assertNotIn("${{", run)
        with tempfile.TemporaryDirectory() as at:
            gh = Path(at, "gh")
            gh.write_text(GH)
            gh.chmod(0o755)
            env = dict(os.environ, PATH=f"{at}:{os.environ['PATH']}", HAS=str(files), TAG="v1.2.34", PRERELEASE_FLAG="", GITHUB_STEP_SUMMARY=f"{at}/summary")
            done = subprocess.run(["bash", "-e", "-c", "FILES=(app.apk)\n" + run], cwd=at, env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            asked = Path(at, "asked")
            return asked.read_text().split("\n")[:-1] if asked.exists() else []

    def test_a_published_version_is_left_alone(self):
        self.assertEqual(self.asked(4), [])

    def test_a_release_without_files_gets_them(self):
        self.assertEqual(self.asked(0), ["release edit", "release upload"])

    def test_a_test_version_is_made_again(self):
        self.assertEqual(self.asked(4, prerelease="true"), ["release edit", "release upload"])


if __name__ == "__main__":
    unittest.main()
