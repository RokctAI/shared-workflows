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
"""Which portfolio version needs its PDF printed (portfolio-pdf.yml).

Reads the version the live site serves and looks in that version's folder on
the registry's assets branch. Prints `version=<id>` for $GITHUB_OUTPUT when the
PDF is missing, is still an older version's (snapshot.PDF_PENDING), or
REPRINT=true; an empty version means nothing to do.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from snapshot import PDF_PENDING, pdf_name  # noqa: E402

LIVE_RE = re.compile(r'data-portfolio-version="(\d{4}\.\d{2}(?:-[a-z])?)"')


def live_version(html: str) -> str | None:
    m = LIVE_RE.search(html)
    return m.group(1) if m else None


def due(version: str, names: set[str], reprint: bool = False) -> bool:
    return reprint or pdf_name(version) not in names or PDF_PENDING in names


def page_text(body: bytes) -> str:
    """The live site sends its pages packed (gzip) even when not asked to."""
    return (gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body).decode("utf8")


def get(url: str, headers: dict[str, str]) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "cortex-portfolio-pdf", **headers})
    with urllib.request.urlopen(req, timeout=60) as r:
        return page_text(r.read())


def folder(registry: str, branch: str, version: str, token: str) -> set[str]:
    url = f"https://api.github.com/repos/{registry}/contents/{version}?ref={branch}"
    try:
        listing = json.loads(get(url, {"Authorization": f"Bearer {token}"}))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return set()
        raise
    return {f["name"] for f in listing}


def main() -> int:
    env = os.environ
    html = get(env["SITE_URL"].rstrip("/") + "/portfolio/print", {})
    version = live_version(html)
    if not version:
        print("the site serves no portfolio version")
        return 0
    names = folder(env["REGISTRY"], env["ASSETS_BRANCH"], version, env["GH_TOKEN"])
    wanted = due(version, names, env.get("REPRINT") == "true")
    print(f"live version {version}: " + ("PDF to print" if wanted else "has its PDF"))
    if wanted and env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a") as fh:
            fh.write(f"version={version}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
