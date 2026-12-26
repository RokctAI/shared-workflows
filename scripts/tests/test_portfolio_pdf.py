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
"""Tests for the portfolio's PDF: every version has one, and gets its own.

Run:  python3 scripts/tests/test_portfolio_pdf.py
"""
import datetime as dt
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "portfolio"))
import pdf_due  # noqa: E402
import snapshot as snap  # noqa: E402

BASE = "https://example.test/assets"


class PortfolioPdf(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.registry = Path(self.tmp.name) / "registry"
        self.assets = Path(self.tmp.name) / "assets"
        (self.registry / "showcase").mkdir(parents=True)
        self.assets.mkdir()
        card = {"repo": "A/b", "name": "B", "shots": {"branch": "s", "desktop": "d.webp", "phone": "p.webp"}}
        (self.registry / "showcase" / "b.json").write_text(json.dumps(card))

    def take(self, day, body):
        return snap.snapshot(self.registry, self.assets, BASE, dt.date.fromisoformat(day), lambda url: body)

    def names(self, version):
        return {p.name for p in (self.assets / version).iterdir()}

    def test_new_version_starts_with_the_previous_pdf_and_is_due(self):
        _, first, _ = self.take("2026-12-07", b"one")
        self.assertTrue(pdf_due.due(first, self.names(first)))
        (self.assets / first / snap.pdf_name(first)).write_bytes(b"%PDF first")
        (self.assets / first / snap.PDF_PENDING).unlink()
        self.assertFalse(pdf_due.due(first, self.names(first)))

        changed, second, _ = self.take("2026-12-14", b"two")
        self.assertTrue(changed)
        self.assertEqual((self.assets / second / snap.pdf_name(second)).read_bytes(), b"%PDF first")
        self.assertTrue(pdf_due.due(second, self.names(second)))

    def test_nothing_changed_writes_no_pdf(self):
        self.take("2026-12-07", b"one")
        changed, _, _ = self.take("2026-12-14", b"one")
        self.assertFalse(changed)
        self.assertEqual(len(list(self.assets.iterdir())), 1)

    def test_missing_and_reprint_are_due(self):
        self.assertTrue(pdf_due.due("2026.50-c", set()))
        self.assertTrue(pdf_due.due("2026.50-c", {snap.pdf_name("2026.50-c")}, reprint=True))

    def test_reads_a_packed_page(self):
        page = '<div data-portfolio-version="2026.52">'
        self.assertEqual(pdf_due.page_text(gzip.compress(page.encode())), page)
        self.assertEqual(pdf_due.page_text(page.encode()), page)

    def test_live_version(self):
        self.assertEqual(pdf_due.live_version('<div data-portfolio-version="2026.50-c">'), "2026.50-c")
        self.assertIsNone(pdf_due.live_version('<div data-portfolio-version="../x">'))


if __name__ == "__main__":
    unittest.main()
