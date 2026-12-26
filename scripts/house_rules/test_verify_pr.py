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
#
# Structured failure record for consumer build / verify / emulator jobs.
"""Tests for verify_pr.sh: python3 -m unittest scripts/house_rules/test_verify_pr.py

Runs the real script against a local repo laid out like GitHub (main + refs/pull/N/head). Only
`gh api` is faked, and git is told to read the local repo in place of github.com. No network.
"""
import json, os, subprocess, tempfile, unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_pr.sh")
BODY = "Says what changed, why, and how it was tested."


def sh(repo, *a):
    return subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, text=True).stdout.strip()


class T(unittest.TestCase):
    def verify(self, files, sha=None, base_commits=1, artifacts=(), repo="demo", calls=None, mergeable=True, base="main"):
        """Open PR 7 with `files` on a branch off main, then run verify_pr.sh on it."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = f"{tmp.name}/hub/RokctAI/{repo}"
        os.makedirs(d)
        sh(d, "init", "-q", "-b", "main"); sh(d, "config", "user.email", "t@t"); sh(d, "config", "user.name", "t")
        open(f"{d}/x", "w").write("x\n"); sh(d, "add", "-A"); sh(d, "commit", "-qm", "base")
        sh(d, "checkout", "-qb", "pr")
        sh(d, "branch", "other", "main")
        for p, t in files.items():
            os.makedirs(os.path.dirname(f"{d}/{p}") or d, exist_ok=True); open(f"{d}/{p}", "w").write(t)
        sh(d, "add", "-A"); sh(d, "commit", "-qm", "pr")
        head = sh(d, "rev-parse", "HEAD")
        sh(d, "update-ref", "refs/pull/7/head", head); sh(d, "checkout", "-q", "main"); sh(d, "branch", "-qD", "pr")
        # main moves on after the PR was opened (fast-import: one git call for all the commits)
        later = "".join(f"commit refs/heads/main\ncommitter t <t@t> {2000000000 + i} +0000\ndata 1\nx\n"
                        + ("from refs/heads/main^0\n" if i == 0 else "") for i in range(base_commits))
        subprocess.run(["git", "-C", d, "fast-import", "--quiet"], input=later, text=True, check=True)
        bin_ = f"{tmp.name}/bin"
        os.makedirs(bin_)
        with open(f"{tmp.name}/pr.json", "w") as f:
            json.dump({"mergeable": mergeable, "base": {"ref": base}, "head": {"sha": sha or head}, "title": "feat: a demo change", "body": BODY}, f)
        with open(f"{bin_}/gh", "w") as f:
            f.write('#!/bin/sh\ncase "$1 $2" in\n'
                    f'"api repos/RokctAI/{repo}/pulls/7") cat "{tmp.name}/pr.json" ;;\n'
                    f'"api repos/RokctAI/{repo}/pulls/7/artifacts") cat "{tmp.name}/artifacts.json" ;;\n'
                    f'"api repos/RokctAI/The-Rokct-Protocol/contents/tools/sdk_tests/ask.py") cat "{tmp.name}/ask.py" ;;\n'
                    '*) exit 1 ;;\nesac\n')
        if calls is not None:  # what the made-up ask.py says, and the code it ends with
            with open(f"{tmp.name}/ask.py", "w") as f:
                f.write(f"import sys\nprint(' '.join(sys.argv[1:]))\nprint({calls[0]!r})\nsys.exit({calls[1]})\n")
        with open(f"{tmp.name}/artifacts.json", "w") as f:
            json.dump(list(artifacts), f)
        os.chmod(f"{bin_}/gh", 0o755)
        env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "GIT_CONFIG_COUNT": "1",
               "GIT_CONFIG_KEY_0": f"url.file://{tmp.name}/hub/.insteadOf", "GIT_CONFIG_VALUE_0": "https://github.com/"}
        r = subprocess.run(["bash", SCRIPT, f"RokctAI/{repo}", "7"], env=env, capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def test_broken_rule_is_rejected(self):
        code, out = self.verify({"lms/frappe/a.py": "x = 1\n"})
        self.assertEqual(code, 1, out)
        self.assertIn("[frozen-frappe] lms/frappe/a.py", out)

    def test_clean_pr_passes(self):
        code, out = self.verify({"lms/pulsar/a.py": "x = 1\n"})
        self.assertEqual(code, 0, out)
        self.assertIn("1 changed file(s)", out)
        self.assertIn("all clear", out)

    def test_long_history_since_the_branch_is_still_checked(self):
        code, out = self.verify({"lms/frappe/a.py": "x = 1\n"}, base_commits=210)
        self.assertEqual(code, 1, out)
        self.assertIn("[frozen-frappe]", out)

    def test_screen_change_needs_a_picture_on_the_pr(self):
        files = {".rokct/house-rules.json": '{"ui_paths": {"ui/**": "render"}}', "ui/a.dart": "x\n"}
        code, out = self.verify(files)
        self.assertEqual(code, 1, out)
        self.assertIn("[render-reference]", out)
        code, out = self.verify(files, artifacts=[{"name": "test-results", "body": "<pre>12 passed</pre>"}])
        self.assertEqual(code, 1, out)
        code, out = self.verify(files, artifacts=[{"name": "renders", "body": "<img src='data:image/jpeg;base64,x'>"}])
        self.assertEqual(code, 0, out)

    BUTTON = {"users/dart/lib/a.dart": "x\n"}

    def test_a_button_without_an_answer_is_rejected(self):
        code, out = self.verify(self.BUTTON, repo="Users", calls=("calls: failed, 9 calls named", 1))
        self.assertEqual(code, 1, out)
        self.assertIn("--calls --ref Users=refs/pull/7/merge", out)
        self.assertIn("[missing-call]", out)

    def test_calls_that_are_answered_pass(self):
        code, out = self.verify({"wallet/pulsar/a.py": "x = 1\n"}, repo="pay", calls=("calls: passed", 0))
        self.assertEqual(code, 0, out)
        self.assertIn("calls: passed", out)

    # What one look on GitHub answers, as ask.py prints it.
    GOOD = {"calls": "calls: passed", "pages": "usesticks.com's pages: passed", "names": "names: passed, 10 apps, 0 names that clash",
            "apps": "apps: passed, 10 apps, 0 can't be put together"}

    def look(self, **bad):
        return "\n".join({**self.GOOD, **bad}.values())

    def test_names_that_clash_and_lost_pages_are_rejected(self):
        for bad, word in (({"names": "names: failed, 10 apps, 1 names that clash"}, "[same-name]"),
                          ({"pages": "usesticks.com's pages: failed, some are missing and nobody said so"}, "[missing-page]")):
            with self.subTest(word=word):
                code, out = self.verify(self.BUTTON, repo="Users", calls=(self.look(**bad), 1))
                self.assertEqual(code, 1, out)
                self.assertIn(word, out)
                self.assertNotIn("[missing-call]", out)

    def test_apps_to_mend_are_named_and_the_pr_may_go_first(self):
        apps = "apps: failed, 10 apps, 2 can't be put together: polaris radio"
        native = {"base/dart/templates/android/MainActivity.kt": "x\n"}
        code, out = self.verify(native, repo="core", calls=(self.look(apps=apps), 1))
        self.assertEqual(code, 0, out)
        self.assertIn("polaris radio", out)
        self.assertIn("[apps-to-mend]", out)
        code, out = self.verify(native, repo="core", calls=(self.look(apps=apps, calls="calls: failed, 9 calls named"), 1))
        self.assertEqual(code, 1, out)
        for bad in ({"apps": "apps: failed, the app repos were not fetched"}, {"apps": apps, "calls": "calls: not looked at"}):
            with self.subTest(bad=bad):
                code, out = self.verify(native, repo="core", calls=(self.look(**bad), 1))
                self.assertEqual(code, 2, out)

    def test_no_answer_is_never_a_pass(self):
        for calls in (("Still running.", 2), ("Traceback", 1), None):
            with self.subTest(calls=calls):
                code, out = self.verify(self.BUTTON, repo="Users", calls=calls)
                self.assertEqual(code, 2, out)
        code, out = self.verify(self.BUTTON, repo="Users", calls=("calls: passed", 0), mergeable=False)
        self.assertEqual(code, 2, out)
        self.assertNotIn("calls: passed", out)

    def test_notes_other_repos_and_stacked_prs_ask_nothing(self):
        for files, more in (({"a.md": "x\n"}, {"repo": "pay"}), (self.BUTTON, {}), (self.BUTTON, {"repo": "pay", "base": "other"})):
            with self.subTest(more=more):
                code, out = self.verify(files, **more)
                self.assertEqual(code, 0, out)
                self.assertNotIn("Calls:", out)

    def test_wrong_commit_is_never_all_clear(self):
        code, out = self.verify({"lms/pulsar/a.py": "x = 1\n"}, sha="0" * 40)
        self.assertEqual(code, 2, out)
        self.assertNotIn("all clear", out)


if __name__ == "__main__":
    unittest.main()
