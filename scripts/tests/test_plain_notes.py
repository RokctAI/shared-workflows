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

"""A release says in plain words what is new (agent queue item 421).

Sticks v1.2.47 to v1.2.49 went out with "Improvements and fixes.", one technical
line, and "No new features were identified ...", while the repo held a plain list.

These tests run the release workflow's REAL bash, lifted out of the workflow with
its `${{ }}` expressions filled in, in a small git repo with a writer that never
helps.

Run:  python3 scripts/tests/test_plain_notes.py
"""

import json
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts/app_release/plain_notes.sh"
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/universal-release.yml").read_text(encoding="utf-8"))

PLAIN = """# Sticks v1.2.49

What changed since v1.2.48, in plain words.

## New

- "Forgot password" works. Type your email and get a 6-digit code.

## Better

- Signing up asks for your **email** only.

Sticks Platforms
"""

NOTHING = """### Features

*   No new features were identified in the provided code diff for this release.

### Bug Fixes

*   No bug fixes were identified in the provided code diff for this release.
"""


def step(name):
    for job in WORKFLOW["jobs"].values():
        for s in job.get("steps", []):
            if s.get("name") == name:
                return s["run"]
    raise AssertionError(f"no step called {name}")


def helper(*args, text="", cwd=None):
    return subprocess.run(["bash", str(HELPER), *args], input=text, capture_output=True, text=True, cwd=cwd)


class Release(unittest.TestCase):
    """The steps in the order the release runs them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.temp = Path(tmp.name) / "temp"
        self.bin = Path(tmp.name) / "bin"
        for d in (self.repo / "assets", self.temp, self.bin):
            d.mkdir(parents=True)
        self.git("init", "-q")
        self.commit("first")
        self.git("tag", "v1.2.48")
        self.answer(NOTHING)

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=self.repo, check=True)

    def commit(self, subject):
        (self.repo / "f").write_text(subject)
        self.git("add", "-A")
        self.git("commit", "-qm", subject)

    def answer(self, message):
        """The writer: whatever is asked, it answers this."""
        reply = json.dumps({"message": message, "choices": [{"message": {"content": message}}]})
        (self.bin / "reply").write_text(reply)
        for name, body in {"curl": f'cat "{self.bin}/reply"', "gh": "exit 1"}.items():
            f = self.bin / name
            f.write_text(f"#!/bin/bash\n{body}\n")
            f.chmod(f.stat().st_mode | stat.S_IEXEC)

    def run_step(self, name, **env):
        def fill(m):
            e = m.group(1).strip()
            return {
                "env.TAG_NAME": "v1.2.49",
                "inputs.project_type": "flutter",
                "github.server_url": "https://github.com",
                "github.repository": "o/r",
                "steps.contrib.outputs.authors": "@someone",
            }.get(e, "")

        script = re.sub(r"\$\{\{(.*?)\}\}", fill, step(name))
        out = self.temp / "out"
        out.touch()
        full = {
            "PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.temp), "RUNNER_TEMP": str(self.temp),
            "GITHUB_OUTPUT": str(out), "PLAIN_NOTES": str(HELPER), "BRAIN_ENDPOINT": "https://x.invalid", "BRAIN_TOKEN": "t",
            "GROQ_API": "", "CHANGELOG_SOURCES": "", **env,
        }
        done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=self.repo, env=full, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout, out.read_text()

    def release(self, **env):
        log, out = self.run_step("Generate Changelog", **env)
        self.run_step("Generate What's New (Play)", PLAIN="true" if "plain=true" in out else "", **env)
        self.run_step("Pack What's New Into The App")
        app = json.loads((self.repo / "assets/whats_new.json").read_text())
        return log, (self.repo / "changelog.txt").read_text(), (self.repo / "whatsnew-en-US.txt").read_text(), app

    def test_the_repos_own_list_is_what_people_read(self):
        d = self.repo / "docs/releases"
        d.mkdir(parents=True)
        (d / "v1.2.49.md").write_text(PLAIN)
        self.commit("Sticks 1.2.49 [skip ci]")
        _, notes, store, app = self.release()
        body = '## New\n\n- "Forgot password" works. Type your email and get a 6-digit code.\n\n## Better\n\n- Signing up asks for your **email** only.'
        self.assertEqual(notes, f"## 🚀 Release v1.2.49\n\n{body}\n")
        self.assertEqual(store, '- "Forgot password" works. Type your email and get a 6-digit code.\n- Signing up asks for your email only.\n')
        self.assertEqual(app, {"version": "1.2.49", "notes": body})

    def test_without_a_list_nobody_reads_that_nothing_changed(self):
        self.commit("Sticks 1.2.49 [skip ci]")
        log, notes, store, app = self.release()
        self.assertIn("::warning::No docs/releases/v1.2.49.md", log)
        for text in (notes, store, app["notes"]):
            self.assertNotIn("identified", text)
            self.assertIn("Improvements and fixes.", text)

    def test_without_a_list_a_real_answer_stays(self):
        self.answer("### Features\n\n*   Radio plays in the background.\n\n### Bug Fixes\n\n*   No bug fixes were identified in the provided code diff.\n")
        self.commit("feat: radio")
        _, notes, store, _ = self.release()
        self.assertIn("### Features\n\n*   Radio plays in the background.", notes)
        self.assertNotIn("Bug Fixes", notes)
        self.assertEqual(store, "Features\n\n- Radio plays in the background.\n")

    def test_without_a_writer_the_commits_are_the_notes(self):
        self.commit("fix: the update window")
        _, notes, store, _ = self.release(BRAIN_TOKEN="")
        self.assertIn("* fix: the update window ([", notes)
        self.assertEqual(store, "- fix: the update window\n")

    def test_a_missing_helper_never_stops_a_release(self):
        self.commit("feat: radio")
        self.release(PLAIN_NOTES="/nowhere.sh")


class Helper(unittest.TestCase):
    def test_a_release_candidate_reads_the_list_of_its_version(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "docs/releases").mkdir(parents=True)
            (Path(d) / "docs/releases/v1.2.49.md").write_text(PLAIN)
            self.assertIn("Forgot password", helper("notes", "v1.2.49-rc2", cwd=d).stdout)
            self.assertEqual(helper("notes", "v1.2.50", cwd=d).returncode, 1)

    def test_a_long_list_is_cut_between_points_for_the_store(self):
        points = "".join(f"- Point {i} says something of about sixty characters in all, yes.\n" for i in range(20))
        out = helper("short", text=points).stdout
        self.assertLessEqual(len(out), 500)
        self.assertTrue(out.endswith("yes.\n- And more.\n"), out)

    def test_one_endless_point_is_cut_between_words(self):
        out = helper("short", text="- " + "word " * 300 + "\n").stdout
        self.assertLessEqual(len(out), 500)
        self.assertIn("word...\n", out)


if __name__ == "__main__":
    unittest.main()
