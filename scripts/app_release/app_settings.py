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
"""Keep only the settings the app itself reads, right before `flutter build`.

`--dart-define-from-file` hands every line of the settings file to the app. This rewrites the file to the names the
composed app asks for: `fromEnvironment('NAME')` in its Dart code and `dartDefines.NAME` in its Gradle files. A name that
belongs on a server (REFUSED) stays out even when old code still asks for it; the app then reads an empty value.

Prints names and counts, never a value. Stops the build when it finds no name at all, since that means it looked in the
wrong place and the app would come out without its settings.

    python3 app_settings.py [--env .env/production.env] [--root .]
"""

import argparse
import re
import sys
from pathlib import Path

DART = re.compile(r"""fromEnvironment\(\s*['"]([A-Za-z0-9_]+)['"]""")
GRADLE = re.compile(r"""dartDefines(?:\.|\[\s*['"])([A-Za-z0-9_]+)""")
#: The iOS build writes this one into AppDelegate.swift from the same file.
IOS_MAPS = ("ios/Runner/AppDelegate.swift", "GMSServices.provideAPIKey", "GOOGLE_MAPS_API_KEY")
#: Where a composed app keeps its Dart: its own folders and the SDKs it is made of.
DART_FOLDERS = ("lib", "integration_test", ".rokct/cache")

REFUSED = re.compile(r"SECRET|PASSWORD|PASSPHRASE|PRIVATE|TOKEN|MERCHANT_KEY|GEMINI|DEMO_USER")
#: Facebook's client token is made to be inside an app.
ALLOWED = {"FACEBOOK_CLIENT_TOKEN"}


def names_the_app_reads(root):
    names = set()
    for folder in DART_FOLDERS:
        for path in (root / folder).rglob("*.dart"):
            if path.is_file():
                names.update(DART.findall(path.read_text(encoding="utf-8", errors="ignore")))
    for pattern in ("*.gradle", "*.gradle.kts"):
        for path in (root / "android").rglob(pattern):
            names.update(GRADLE.findall(path.read_text(encoding="utf-8", errors="ignore")))
    swift, call, name = IOS_MAPS
    if (root / swift).is_file() and call in (root / swift).read_text(encoding="utf-8", errors="ignore"):
        names.add(name)
    return names


def refused(name):
    return name not in ALLOWED and bool(REFUSED.search(name.upper()))


def keep(text, wanted):
    """The lines of the settings file the app gets, and the wanted names that were held back."""
    lines, held = [], []
    for line in text.splitlines():
        name, eq, _ = line.partition("=")
        name = name.strip()
        if not eq or name.startswith("#") or name not in wanted:
            continue
        if refused(name):
            held.append(name)
        else:
            lines.append(line.rstrip("\r"))
    return lines, held


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--env", default=".env/production.env")
    ap.add_argument("--root", default=".")
    args = ap.parse_args(argv)
    env = Path(args.env)
    if not env.is_file():
        print("No settings file; nothing to do.")
        return 0
    wanted = names_the_app_reads(Path(args.root))
    if not wanted:
        print("::error::Found no setting that the app reads. Run this after the app is composed, from its folder.")
        return 1
    text = env.read_text(encoding="utf-8")
    lines, held = keep(text, wanted)
    env.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    print("App settings: kept %d." % len(lines))
    for name in sorted(set(held)):
        print("::notice::%s is asked for by the app's code and belongs on a server, so the app gets it empty." % name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
