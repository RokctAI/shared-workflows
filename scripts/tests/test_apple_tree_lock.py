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
"""The Apple release hands the composed app from job to job as a file only its own jobs can open.

Runs the workflow's own pack and unpack steps on a made-up tree."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/universal-apple-release.yml"
JOBS = yaml.safe_load(WORKFLOW.read_text())["jobs"]


def step(job, name):
    return next(s["run"] for s in JOBS[job]["steps"] if s.get("name") == name)


def bash(script, cwd, **env):
    return subprocess.run(["bash", "-e", "-c", script], cwd=cwd, env=dict(os.environ, **env), capture_output=True)


class TreeLock(unittest.TestCase):
    def folder(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return Path(d.name)

    def test_only_the_key_opens_it(self):
        src, out = self.folder(), self.folder()
        (src / "note.txt").write_text("MARKER")
        self.assertEqual(bash(step("compose", "Pack composed tree"), src, RUNNER_TEMP=str(out), TREE_KEY="k").returncode, 0)
        locked = out / "composed.tgz.enc"
        self.assertNotEqual(subprocess.run(["tar", "-tzf", locked], capture_output=True).returncode, 0)
        for job in ("ios", "macos", "screenshots"):
            for key, opens in (("k", True), ("other", False)):
                to = self.folder()
                (to / locked.name).write_bytes(locked.read_bytes())
                done = bash(step(job, "Unpack composed tree"), to, TREE_KEY=key)
                self.assertEqual(done.returncode == 0, opens, (job, key))
                self.assertEqual((to / "note.txt").exists(), opens, (job, key))

    def test_no_key_no_file(self):
        out = self.folder()
        self.assertNotEqual(bash(step("compose", "Pack composed tree"), self.folder(), RUNNER_TEMP=str(out),
                                 TREE_KEY="").returncode, 0)
        self.assertEqual(list(out.iterdir()), [])

    def test_only_the_locked_file_is_uploaded(self):
        for name, job in JOBS.items():
            for s in job["steps"]:
                if "upload-artifact" in s.get("uses", ""):
                    self.assertEqual(s["with"]["path"], "${{ runner.temp }}/composed.tgz.enc", name)


if __name__ == "__main__":
    unittest.main()
