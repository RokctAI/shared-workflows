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

"""A check that failed never leads to a release (agent queue item 1052).

On 2026-12-26 GitHub's file server was busy for a minute. The lint job of the
Sticks app failed on it, the build and the emulator were skipped, and the
release began to publish, because "skipped" counted as good.

These tests play the REAL `if:` and `needs:` lines of universal-pipeline.yml the
way GitHub does: a job without a status function in its `if:` is skipped when a
job before it didn't succeed.

Run:  python3 scripts/tests/test_release_waits_for_checks.py
"""

import re
import unittest
from pathlib import Path

import yaml

FLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
PIPELINE = yaml.safe_load(
    (FLOWS / "universal-pipeline.yml").read_text(encoding="utf-8-sig")
)
JOBS = PIPELINE["jobs"]
# YAML reads the key `on` as true.
INPUTS = PIPELINE[True]["workflow_call"]["inputs"]

# What runs before a release, for each kind of project.
CHECKS = {
    "flutter": ["security", "lint", "clean-head", "ci-flutter", "verify-flutter", "open-app"],
    "node": ["security", "lint", "ci-node"],
    "frappe": ["security", "lint", "observability-compliance", "ci-frappe"],
}



def holds(text, needs, inputs, github, trivial):
    """Whether a job's `if:` is true. Knows only what universal-pipeline.yml uses."""
    before = list(needs.values())
    names = {
        "always": lambda: True,
        "cancelled": lambda: False,
        "success": lambda: all(r == "success" for r in before),
        "startsWith": lambda a, b: a.startswith(b),
        "result": needs.__getitem__,
        "given": inputs.__getitem__,
        "event": github.__getitem__,
        "trivial": "true" if trivial else "false",
    }
    code = str(text).replace("${{", "").replace("}}", "").replace("\n", " ")
    code = code.replace("needs.detect-changes.outputs.trivial", "trivial")
    code = re.sub(r"needs\.([\w-]+)\.result", r"result('\1')", code)
    code = re.sub(r"inputs\.([\w-]+)", r"given('\1')", code)
    code = re.sub(r"github\.(\w+)", r"event('\1')", code)
    code = re.sub(r"!(?!=)", " not ", code)
    code = code.replace("&&", " and ").replace("||", " or ")
    code = re.sub(r"(?<!')\b(true|false)\b(?!')", lambda m: m[1].title(), code)
    if not re.search(r"\b(always|cancelled|success|failure)\(\)", str(text)):
        code = f"success() and ({code})"
    return bool(eval(" ".join(code.split()), {"__builtins__": {}}, names))


def play(kind, broken=(), event="workflow_dispatch", branch="main", trivial=False, **given):
    """The result of every job of the pipeline, when the jobs in `broken` fail."""
    inputs = {n: v.get("default", "") for n, v in INPUTS.items()}
    inputs.update(project_type=kind, **given)
    github = {"event_name": event, "ref_name": branch}
    done = {}
    while len(done) < len(JOBS):
        for name, job in JOBS.items():
            needs = job.get("needs", [])
            needs = [needs] if isinstance(needs, str) else needs
            if name in done or any(n not in done for n in needs):
                continue
            seen = {n: done[n] for n in needs}
            runs = holds(job.get("if", "success()"), seen, inputs, github, trivial)
            done[name] = "skipped" if not runs else "failure" if name in broken else "success"
    return done


class ReleaseWaitsForChecks(unittest.TestCase):
    def test_all_good_is_released(self):
        for kind in CHECKS:
            for windows in (False, True):
                self.assertEqual(play(kind, build_windows=windows)["release"], "success", kind)

    def test_one_failed_check_releases_nothing(self):
        for kind, checks in CHECKS.items():
            for check in checks:
                for event in ("workflow_dispatch", "push", "schedule"):
                    with self.subTest(kind=kind, check=check, event=event):
                        done = play(kind, [check], event)
                        self.assertEqual(done[check], "failure")
                        self.assertEqual(done["release"], "skipped")

    def test_the_run_of_1_2_53(self):
        done = play("flutter", ["lint"], build_windows=True, build_android=True)
        self.assertEqual(done["ci-flutter"], "skipped")
        self.assertEqual(done["verify-flutter"], "skipped")
        self.assertEqual(done["release"], "skipped")

    def test_a_check_the_repo_turned_off_is_not_waited_for(self):
        # Sticks on a push to main: its lint runs in a workflow of its own.
        self.assertEqual(play("flutter", event="push", run_lint=False)["release"], "success")
        # This repo and The-Rokct-Protocol have no build of their own.
        self.assertEqual(play("node", run_ci=False)["release"], "success")
        for kind in CHECKS:
            for off in ("run_security", "run_lint", "run_ci", "run_verify", "run_clean_head"):
                with self.subTest(kind=kind, off=off):
                    self.assertEqual(play(kind, **{off: False})["release"], "success")

    def test_the_separate_windows_build_does_not_count(self):
        # The release builds the Windows app itself.
        done = play("flutter", ["ci-flutter-windows"], build_windows=True)
        self.assertEqual(done["ci-flutter-windows"], "failure")
        self.assertEqual(done["release"], "success")

    def test_never_on_a_pull_request_or_for_blank_lines_only(self):
        for kind in CHECKS:
            self.assertEqual(play(kind, event="pull_request")["release"], "skipped")
            self.assertEqual(play(kind, trivial=True)["release"], "skipped")

    def test_develop_still_goes_out_with_a_failed_build(self):
        self.assertEqual(play("flutter", ["ci-flutter"], branch="develop")["release"], "success")

    def test_release_knows_every_check(self):
        for check in {c for checks in CHECKS.values() for c in checks}:
            self.assertIn(check, JOBS["release"]["needs"])


class ABusyDownloadServer(unittest.TestCase):
    """GitHub's file server and Maven Central say "too busy" now and then (items 790, 1052)."""

    def test_fetches_from_github_are_tried_again(self):
        for name in ("universal-flutter-build.yml", "universal-clean-head.yml"):
            text = (FLOWS / name).read_text(encoding="utf-8-sig")
            fetches = [l for l in text.splitlines() if "curl" in l and "raw.githubusercontent.com" in l]
            self.assertTrue(fetches)
            for line in fetches:
                self.assertIn("--retry 6", line)

    def test_gradle_waits_longer(self):
        for name in ("universal-flutter-build.yml", "universal-release.yml"):
            flow = yaml.safe_load((FLOWS / name).read_text(encoding="utf-8-sig"))
            self.assertIn("repository.max.tentatives=7", flow["env"]["GRADLE_OPTS"])


if __name__ == "__main__":
    unittest.main()
