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
"""An app gets the settings its code reads and no others, and a debug build leaves the workflows only as a locked file.

Runs the workflows' own lock and unlock steps on a made-up file."""

import contextlib
import importlib.util
import io
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
FLOWS = ROOT / ".github/workflows"
_spec = importlib.util.spec_from_file_location("app_settings", ROOT / "scripts/app_release/app_settings.py")
app_settings = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(app_settings)


def jobs(name):
    return yaml.safe_load((FLOWS / name).read_text(encoding="utf-8"))["jobs"]


def step(flow, title):
    return next(s for j in jobs(flow).values() for s in j.get("steps", []) if s.get("name") == title)


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.at = Path(tmp.name)

    def put(self, path, text):
        (self.at / path).parent.mkdir(parents=True, exist_ok=True)
        (self.at / path).write_text(text)


class Settings(Folder):
    def run_it(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = app_settings.main(["--env", str(self.at / ".env/production.env"), "--root", str(self.at)])
        return code, out.getvalue()

    def kept(self):
        return (self.at / ".env/production.env").read_text().splitlines()

    def test_only_what_the_app_reads(self):
        self.put("lib/a.dart", "const a = String.fromEnvironment('BASE_URL');")
        self.put(".rokct/cache/base/lib/b.dart", 'const b = bool.fromEnvironment(\n    "SHOW_FLAG",\n);')
        self.put("android/app/build.gradle", "applicationId dartDefines.CUSTOMER_ANDROID_PACKAGE_NAME\nx dartDefines['DEEP']")
        self.put(".env/production.env", "# note\n\nBASE_URL=https://a.example/?x=1\r\nSHOW_FLAG=true\nDEEP=d\n"
                 "CUSTOMER_ANDROID_PACKAGE_NAME=app.x\nSERVER_ONLY=VALUE1\n##########END_FLUTTER##########\n")
        code, said = self.run_it()
        self.assertEqual(code, 0)
        self.assertEqual(self.kept(), ["BASE_URL=https://a.example/?x=1", "SHOW_FLAG=true", "DEEP=d", "CUSTOMER_ANDROID_PACKAGE_NAME=app.x"])
        self.assertNotIn("VALUE1", said)

    def test_a_server_value_stays_out_even_when_old_code_asks(self):
        names = ["WS_SECRET", "PAYFAST_PASSPHRASE", "PAYFAST_MERCHANT_KEY", "DEMO_USER_PASSWORD", "DEMO_USER_LOGIN", "GEMINI_KEY", "API_TOKEN"]
        self.put("lib/a.dart", "".join("String.fromEnvironment('%s');" % n for n in names + ["BASE_URL"]))
        self.put("android/app/build.gradle", "dartDefines.FACEBOOK_CLIENT_TOKEN")
        self.put(".env/production.env", "".join("%s=VALUE1\n" % n for n in names) + "BASE_URL=u\nFACEBOOK_CLIENT_TOKEN=f\n")
        code, said = self.run_it()
        self.assertEqual((code, self.kept()), (0, ["BASE_URL=u", "FACEBOOK_CLIENT_TOKEN=f"]))
        self.assertNotIn("VALUE1", said)
        for n in names:
            self.assertIn(n, said)

    def test_ios_map(self):
        self.put("ios/Runner/AppDelegate.swift", 'GMSServices.provideAPIKey("x")')
        self.put(".env/production.env", "GOOGLE_MAPS_API_KEY=k\nOTHER=o\n")
        self.assertEqual((self.run_it()[0], self.kept()), (0, ["GOOGLE_MAPS_API_KEY=k"]))

    def test_the_wrong_folder_stops_the_build_and_changes_nothing(self):
        self.put(".env/production.env", "BASE_URL=u\n")
        self.assertEqual((self.run_it()[0], self.kept()), (1, ["BASE_URL=u"]))

    def test_no_settings_file(self):
        self.assertEqual(self.run_it()[0], 0)

    def test_the_windows_build_keeps_the_same_names(self):
        """It has its own few lines, because its command line has to stay short."""
        self.put("lib/a.dart", "const a = String.fromEnvironment('BASE_URL');\nconst c = String.fromEnvironment('WS_SECRET');")
        self.put(".rokct/cache/base/lib/b.dart", 'const b = bool.fromEnvironment(\r\n    "SHOW_FLAG",\r\n);\n'
                 "const d = String.fromEnvironment(\n  'NEXT_LINE',\n), e = String.fromEnvironment('FACEBOOK_CLIENT_TOKEN');")
        text = "BASE_URL=https://a.example/?x=1\nSHOW_FLAG=true\nNEXT_LINE=n\nWS_SECRET=VALUE1\nSERVER_ONLY=VALUE1\nFACEBOOK_CLIENT_TOKEN=f\n"
        for flow in ("universal-release.yml", "universal-flutter-build.yml"):
            run = next(s["run"] for j in jobs(flow).values() for s in j.get("steps", []) if ".env/windows.env\n" in s.get("run", "") + "\n"
                       and "keys.txt" in s.get("run", ""))
            self.put(".env/production.env", text)
            done = subprocess.run(["bash", "-e", "-c", run[run.index("if [ -f .env/production.env ]"):]], cwd=self.at, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            windows = (self.at / ".env/windows.env").read_text().splitlines()
            self.assertEqual(windows, ["BASE_URL=https://a.example/?x=1", "SHOW_FLAG=true", "NEXT_LINE=n", "FACEBOOK_CLIENT_TOKEN=f"], flow)
            self.assertNotIn("VALUE1", done.stdout)
            self.assertEqual((self.run_it()[0], self.kept()), (0, windows))

    def test_every_build_from_the_file_comes_after_it(self):
        for flow in ("universal-release.yml", "universal-flutter-build.yml", "universal-apple-release.yml"):
            for name, job in jobs(flow).items():
                cut = False
                for s in job.get("steps", []):
                    run = s.get("run", "")
                    cut = cut or "app_settings.py" in run
                    if "dart-define-from-file=.env/production.env" in run:
                        self.assertTrue(cut, (flow, name, s.get("name")))


APK = "build/app/outputs/flutter-apk/app-debug.apk"


class DebugBuilds(Folder):
    def bash(self, script, **env):
        return subprocess.run(["bash", "-e", "-c", script], cwd=self.at, env=dict(os.environ, **env), capture_output=True, text=True)

    def test_release_lock_opens_in_the_tour(self):
        lock = step("universal-release.yml", "Lock Tour APK")["run"]
        opens = step("universal-guided-tour.yml", "Download Latest Release Tour APK")["run"]
        self.put(APK, "MARKER")
        out = self.at / "out.txt"
        self.assertEqual(self.bash(lock, TOUR_KEY="k", TAG_NAME="v1", GITHUB_OUTPUT=str(out)).returncode, 0)
        locked = self.at / "build/app/outputs/flutter-apk/tour-v1.apk.enc"
        self.assertNotIn(b"MARKER", locked.read_bytes())
        self.assertFalse((self.at / APK).exists())
        self.assertIn("tour_path=build/app/outputs/flutter-apk/tour-v1.apk.enc", out.read_text())
        # a stand-in for gh: lists one release, and "downloads" the locked file
        self.put("bin/gh", '#!/bin/bash\nif [ "$2" = list ]; then echo v1; else cp "%s" build/tour-download/; fi\n' % locked)
        (self.at / "bin/gh").chmod(0o755)
        path = "%s:%s" % (self.at / "bin", os.environ["PATH"])
        for key, ok in (("other", False), ("", False), ("k", True)):
            done = self.bash(opens, TOUR_KEY=key, GITHUB_REPOSITORY="o/r", PATH=path)
            self.assertEqual(done.returncode == 0, ok, (key, done.stdout, done.stderr))
            self.assertEqual((self.at / APK).exists(), ok, key)
        self.assertEqual((self.at / APK).read_text(), "MARKER")

    def test_no_secret_no_file(self):
        for flow, title, env in (("universal-release.yml", "Lock Tour APK", "TOUR_KEY"), ("universal-flutter-build.yml", "Lock Debug APK", "DEBUG_KEY")):
            self.put(APK, "MARKER")
            out = self.at / "none.txt"
            self.assertEqual(self.bash(step(flow, title)["run"], TAG_NAME="v1", GITHUB_OUTPUT=str(out), **{env: ""}).returncode, 0)
            self.assertFalse(out.exists())
            self.assertEqual([p.name for p in (self.at / APK).parent.iterdir()], [])

    def test_build_lock_opens_in_verify(self):
        self.put(APK, "MARKER")
        self.assertEqual(self.bash(step("universal-flutter-build.yml", "Lock Debug APK")["run"], DEBUG_KEY="k").returncode, 0)
        self.assertEqual([p.name for p in (self.at / APK).parent.iterdir()], ["app-debug.apk.enc"])
        opens = step("universal-flutter-verify.yml", "Unlock Debug APK")["run"]
        self.assertEqual(self.bash(opens, DEBUG_KEY="k").returncode, 0)
        self.assertEqual((self.at / APK).read_text(), "MARKER")
        self.assertEqual(self.bash(opens, DEBUG_KEY="k").returncode, 0)  # nothing handed over: the release APK is checked

    def test_no_open_debug_build_leaves_a_workflow(self):
        for flow in FLOWS.glob("*.yml"):
            for name, job in (jobs(flow.name) or {}).items():
                for s in job.get("steps", []) or []:
                    if "upload-artifact" in s.get("uses", ""):
                        for line in str(s["with"]["path"]).splitlines():
                            self.assertNotRegex(line, r"app-debug\.apk\s*$", (flow.name, name))
        publish = step("universal-release.yml", "Publish GitHub Release (Native CLI)")["run"]
        self.assertFalse(re.search("debug", publish, re.I))
        self.assertIn("steps.lock_tour_apk.outputs.tour_path", publish)


if __name__ == "__main__":
    unittest.main()
