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
import os
import pathlib
import subprocess
import tempfile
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
            self.assertIn(f"needs.{job}.result == 'success'", release["if"])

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

    def open_windows(self, *codes):
        """Runs the step as it stands, with a made-up curl and a made-up test that answers these codes in turn."""
        step = next(s for s in jobs("universal-release.yml")["build-windows"]["steps"] if s.get("name") == "Open the Windows App")
        with tempfile.TemporaryDirectory() as at:
            at = pathlib.Path(at)
            (at / "installer").mkdir()
            (at / "installer" / "sticks-windows-setup-v1.2.3.exe").touch()
            (at / "codes").write_text("\n".join(map(str, codes)) + "\n")
            for name, does in {"curl": "exit 0", "python": 'echo "$2" >> opened; c=$(head -n1 codes); sed -i 1d codes; exit $c'}.items():
                (at / name).write_text(f"#!/usr/bin/env bash\n{does}\n")
                (at / name).chmod(0o755)
            env = dict(os.environ, PATH=f"{at}:{os.environ['PATH']}", RUNNER_TEMP=str(at))
            done = subprocess.run(["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", step["run"]], cwd=at, env=env, capture_output=True)
            return done.returncode, (at / "opened").read_text().split()

    def test_a_windows_app_that_does_not_open_stops_the_release(self):
        setup = "installer/sticks-windows-setup-v1.2.3.exe"
        self.assertEqual(self.open_windows(0), (0, [setup]))
        self.assertEqual(self.open_windows(1), (1, [setup]))
        # 3: the computer was in the way.
        self.assertEqual(self.open_windows(3, 0), (0, [setup] * 2))
        self.assertEqual(self.open_windows(3, 3), (3, [setup] * 2))
        flow = jobs("universal-release.yml")
        self.assertIn("build-windows", flow["release"]["needs"])
        self.assertIn("needs.build-windows.result == 'success'", flow["release"]["if"])

    def test_the_installer_is_opened_after_it_is_made(self):
        names = [s.get("name") for s in jobs("universal-release.yml")["build-windows"]["steps"]]
        self.assertLess(names.index("Build Windows Installer (Inno Setup)"), names.index("Open the Windows App"))


if __name__ == "__main__":
    unittest.main()
