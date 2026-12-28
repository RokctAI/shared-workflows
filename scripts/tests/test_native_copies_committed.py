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
"""The build commits a native file that compose brought up to date, together with the state that says so.

Without the file the next compose stops: paas_driver, 28 December 2026.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

WORKFLOW = os.path.join(os.path.dirname(__file__), "..", "..", ".github", "workflows", "universal-flutter-build.yml")


def step():
    with open(WORKFLOW, encoding="utf-8") as f:
        found = re.search(r"^ +git ls-files -m -z -- android .*?^ +done$", f.read(), re.M | re.S)
    return "set -e\n" + found.group(0)


class NativeCopies(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        os.mkdir(os.path.join(self.root, "bin"))
        os.symlink(sys.executable, os.path.join(self.root, "bin", "python"))
        self.app = os.path.join(self.root, "app")
        os.mkdir(self.app)
        self.git("init", "-q")
        for name in ("android/Refreshed.kt", "android/Own work.kt", "ios/Gone.swift", "lib/main.dart"):
            self.write(name, "old")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.app, check=True, capture_output=True, text=True).stdout

    def write(self, name, text):
        path = os.path.join(self.app, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def run_step(self):
        env = {**os.environ, "PATH": os.path.join(self.root, "bin") + os.pathsep + os.environ["PATH"]}
        subprocess.run(["bash", "-c", step()], cwd=self.app, check=True, env=env)
        return self.git("diff", "--cached", "--name-only").split("\n")[:-1]

    def test_only_what_the_installer_wrote(self):
        new = hashlib.sha256(b"new").hexdigest()
        names = ("android/Refreshed.kt", "android/Own work.kt", "android/Untracked.kt", "ios/Gone.swift", "lib/main.dart")
        self.write(".rokct/cache/install_state.json", json.dumps({"packages": {"a_sdk": {}, "b_sdk": {"files": {n: new for n in names}}}}))
        self.write("android/Refreshed.kt", "new")
        self.write("android/Own work.kt", "changed by hand")
        self.write("android/Untracked.kt", "new")
        self.write("lib/main.dart", "new")
        os.unlink(os.path.join(self.app, "ios/Gone.swift"))
        self.assertEqual(self.run_step(), ["android/Refreshed.kt"])

    def test_an_app_without_a_state(self):
        self.write("android/Refreshed.kt", "new")
        self.assertEqual(self.run_step(), [])


if __name__ == "__main__":
    unittest.main()
