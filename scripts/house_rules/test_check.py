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
#
#   write   collects what the run knows into failure-record.json
#   render  turns a record (plus optional overlay fields) into Markdown for
#           failure PRs, the central build-failure issue and the SDK poller
#
# The record is additive: unknown fields stay null. Nothing here may ever
# fail the calling step - every error is swallowed and the script exits 0.
#
# Usage:
#   python3 failure_record.py write --out failure-record.json --stage build \
#       [--log build_log.txt] [--class build] [--screenshot-artifact NAME]
#   python3 failure_record.py render failure-record.json [--overlay JSON] \
#       [--out file.md]
"""Tests for check.py: python3 -m unittest scripts/house_rules/test_check.py"""
import json, os, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(__file__))
import check  # noqa: E402


def sh(repo, *a):
    subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True)


class T(unittest.TestCase):
    def repo(self, cfg, files):
        d = tempfile.mkdtemp()
        sh(d, "init", "-q", "-b", "main"); sh(d, "config", "user.email", "t@t"); sh(d, "config", "user.name", "t")
        os.makedirs(f"{d}/.rokct"); json.dump(cfg, open(f"{d}/.rokct/house-rules.json", "w"))
        open(f"{d}/x", "w").write("x\n"); sh(d, "add", "-A"); sh(d, "commit", "-qm", "base")
        sh(d, "checkout", "-qb", "pr")
        for p, t in files.items():
            os.makedirs(os.path.dirname(f"{d}/{p}") or d, exist_ok=True); open(f"{d}/{p}", "w", encoding="latin1").write(t)
        sh(d, "add", "-A"); sh(d, "commit", "-qm", "pr")
        return d

    def rules(self, cfg, files, body=None):
        return sorted({f[0] for f in check.check(self.repo(cfg, files), "main", "pr", body, None).failures})

    def test_frappe(self):
        self.assertEqual(self.rules({}, {"lms/frappe/a.py": "x\n"}), ["frozen-frappe"])

    def frappe_change(self, change):
        """A repo whose base holds lms/frappe/a.py; change(d) makes the PR commit."""
        d = tempfile.mkdtemp()
        sh(d, "init", "-q", "-b", "main"); sh(d, "config", "user.email", "t@t"); sh(d, "config", "user.name", "t")
        os.makedirs(f"{d}/lms/frappe")
        open(f"{d}/lms/frappe/a.py", "w").write("def a():\n    return 1\n")
        sh(d, "add", "-A"); sh(d, "commit", "-qm", "base"); sh(d, "checkout", "-qb", "pr")
        change(d)
        sh(d, "add", "-A"); sh(d, "commit", "-qm", "pr")
        return sorted({f[0] for f in check.check(d, "main", "pr", None, None).failures})

    def test_frappe_delete_allowed(self):
        self.assertEqual(self.frappe_change(lambda d: os.remove(f"{d}/lms/frappe/a.py")), [])

    def test_frappe_edit_and_rename_still_fail(self):
        self.assertEqual(self.frappe_change(lambda d: open(f"{d}/lms/frappe/a.py", "a").write("x = 2\n")),
                         ["frozen-frappe"])
        def move(d):
            os.makedirs(f"{d}/lms/pulsar"); os.rename(f"{d}/lms/frappe/a.py", f"{d}/lms/pulsar/a.py")
        self.assertEqual(self.frappe_change(move), ["frozen-frappe"])

    def test_spinners(self):
        self.assertEqual(self.rules({}, {"lib/a.dart": "return const CircularProgressIndicator();\n"}), ["no-spinners"])
        self.assertEqual(self.rules({}, {"lib/a.dart": "return const AppShimmer();\n"}), [])

    def test_spinners_on_the_web(self):
        for name, line in {
            "app/a.tsx": '<RiLoader4Line className="size-4 animate-spin" />',
            "app/b.tsx": "<LoaderCircle />",
            "app/c.tsx": "<Loader />",
            "www/a.html": '<div class="spinner-border" role="status">',
            "www/b.html": '<i class="fa fa-spin"></i>',
            "app/a.css": "@keyframes spin { to { transform: rotate(360deg); } }",
            "app/b.scss": "  animation: spin 1s linear infinite;",
        }.items():
            self.assertEqual(self.rules({}, {name: line + "\n"}), ["no-spinners"], name)
        for name, line in {
            "app/a.tsx": '<Skeleton className="h-9 w-40" />',
            "app/a.css": "  animation: loading-shimmer 1.5s linear infinite;",
            "app/b.tsx": "import { TableLoading } from '@/components/ui/loading-shapes'",
            "docs/a.md": "never a CircularProgressIndicator",
        }.items():
            self.assertEqual(self.rules({}, {name: line + "\n"}), [], name)

    def test_a_test_may_look_for_a_spinner(self):
        line = "expect(find.byType(CircularProgressIndicator), findsNothing);\n"
        self.assertEqual(self.rules({}, {"lms/dart/test/a_test.dart": line}), [])

    def test_a_marked_spinner_is_allowed(self):
        line = "CircularProgressIndicator(), // house-rules: allow no-spinners (inside a pressed button)\n"
        self.assertEqual(self.rules({}, {"lib/a.dart": line}), [])

    def test_a_screen_names_no_colour_of_its_own(self):
        for line in ("color: const Color(0xFFFF6600),", "color: Colors.white,", "color: Colors.grey.shade300,", "color: AppStyle.black,",
                     "final c = Color.fromRGBO(0, 0, 0, 0.8);", "color: dark ? AppStyle.white : AppStyle.blackColor,"):
            for path in ("pay/dart/lib/src/a_page.dart", "pay/dart/templates/pages/a_page.dart"):
                self.assertEqual(self.rules({}, {path: line + "\n"}), ["own-color"], line)
        for line in ("color: AppStyle.inkFor(Theme.of(context).brightness),", "color: AppStyle.onPrimary,", "color: Colors.transparent,",
                     "color: AppStyle.whiteOnPrimary,", "color: AppStyle.textPrimary,", "// once Color(0xFFFF6600)", "return Color(0xFF000000 | n);",
                     "color: Colors.white, // house-rules: allow own-color (the paper a receipt prints on)"):
            self.assertEqual(self.rules({}, {"pay/dart/lib/src/a_page.dart": line + "\n"}), [], line)

    def test_whats_new_is_for_any_customer(self):
        for line in ("- The list is shorter, as you asked.", "- Ray's cashier records sales.", "- Supacharge opens on 13 January.",
                     "- The engine is faster.", "- Mends #2264.", "- 1,513 tests passed.", "- Made by Claude.", "- Shaped by your feedback."):
            self.assertEqual(self.rules({}, {"docs/releases/v1.2.59.md": "# Sticks v1.2.59\n\n" + line + "\n"}), ["words-for-people"], line)
        for line in ("- Tell a Stick what you sold, and after your yes it is in your books.", "- When a Stick asks, you see the next question at once.",
                     "- Ask for more whenever you want the long version.", "- Take an array of tests with you to class.", "- Press 1 to start."):
            self.assertEqual(self.rules({}, {"docs/releases/v1.2.59.md": "# Sticks v1.2.59\n\n" + line + "\n"}), [], line)
        self.assertEqual(self.rules({}, {"docs/releases/v2.0.0.md": "# Juvo v2.0.0\n\n- Juvo brings parcels now.\n"}), [])
        self.assertEqual(self.rules({}, {"docs/notes.md": "- The list is shorter, as you asked.\n"}), [])

    def test_the_servers_whats_new_is_for_any_customer(self):
        def rules(row):
            return self.rules({}, {"platform/whats_new.json": json.dumps({"updates": [row]}, indent=2)})
        self.assertEqual(rules({"update": "2.5.127", "nothing": "only the engine, #812"}), [])
        self.assertEqual(rules({"update": "2.5.127", "lines": [{"text": "Send a quote as a PDF.", "way": "Home, tap a Stick"}]}), [])
        self.assertEqual(rules({"update": "2.5.127", "lines": [{"text": "Cortex gets its quotes back.", "way": "Home"}]}), ["words-for-people"])
        self.assertEqual(rules({"update": "2.5.127", "lines": [{"text": "A new list.", "way": "On the hub, Tasks"}]}), ["words-for-people"])

    def test_where_a_colour_may_stand(self):
        line = "const lime = Color(0xFFB8E05A);\n"
        for path in ("polaris/dart/lib/src/theme/polaris_brand_colors.dart", "base/dart/lib/src/presentation/theme/app_style.dart",
                     "a/dart/test/a_test.dart", "a/dart/lib/src/forex_login_page.dart", "a/dart/lib/src/stick_logo.dart"):
            self.assertEqual(self.rules({}, {path: line}), [], path)

    def test_a_colour_that_only_moved(self):
        path = "a/dart/lib/src/a_page.dart"
        d = self.repo({}, {path: "  color: Colors.white,\n"})
        sh(d, "checkout", "-qb", "next")
        with open(f"{d}/{path}", "w") as f:
            f.write("if (x)\n      color: Colors.white,\n")
        sh(d, "commit", "-qam", "next")
        self.assertEqual(check.check(d, "pr", "next", None, None).failures, [])

    def test_no_public_page_shows_an_address(self):
        page = "agent/nextjs/templates/app/help/page.tsx"
        at = "help" + "@usesticks.com"
        for line in (f"<p>Write to {at}</p>", f'<a href="mailto:{at}">Write to us</a>', "<a href={`mailto:${mail}`}>{mail}</a>",
                     f'export const HELP = "{at}";', "<p>help&#64;usesticks.com</p>", "<dd>{row.email}</dd>", "  {tx(tender.contact_email)}"):
            self.assertEqual(self.rules({}, {page: line + "\n"}), ["no-plain-email"], line)
        # A website's own folders count once the repo is one.
        text = f'{{"contact": "{at}"}}\n'
        self.assertEqual(self.rules({}, {"next.config.mjs": "", "data/site.json": text}), ["no-plain-email"])
        self.assertEqual(self.rules({}, {"data/site.json": text}), [])

    def test_what_may_hold_an_address(self):
        at = "help" + "@usesticks.com"
        page = "agent/nextjs/templates/app/help/page.tsx"
        for line in ('<HiddenEmail name="help" site="usesticks.com" />', "<EmailText text={row.email} link={false} />", f"// by Ann <{at}>",
                     f" * Copyright (c) 2026 Ann <{at}>", 'placeholder="name@company.co"', '"ph_email": "user@acme.com",', "const a = 'you@example.com';",
                     '<img src="/logo@2x.png" />', "value={form.email}", 'import x from "@/lib/x";', "git@github.com:RokctAI/core.git",
                     "// @rokct-sdk-landing-start", f'<p>{at}</p> {{/* house-rules: allow no-plain-email (signed-in) */}}'):
            self.assertEqual(self.rules({}, {page: line + "\n"}), [], line)
        for path in ("agent/nextjs/templates/app/handson/a/page.tsx", "agent/nextjs/tests/a.test.mts", "agent/pulsar/cmds.py", "sticks/dart/lib/a.dart",
                     "hosting/nextjs/templates/app/api/order/route.ts", "agent/nextjs/CHANGELOG.md", "LICENSE", "src/server/mail.ts"):
            self.assertEqual(self.rules({}, {path: f"const a = '{at}'\n"}), [], path)

    def test_frozen_allow(self):
        self.assertEqual(self.rules({"frozen_allow": ["skills/.rok/frappe/**"]}, {"skills/.rok/frappe/a.py": "x\n"}), [])

    def test_branding(self):
        self.assertEqual(self.rules({}, {"app/l10n/en.arb": '{"a": "Made by ROKCT"}\n'}), ["branding"])
        self.assertEqual(self.rules({}, {"app/l10n/en.arb": '{"a": "Your bot is ready"}\n'}), ["branding"])
        self.assertEqual(self.rules({}, {"src/bot-messages.ts": "const bot = 1\n"}), [])

    def test_secret_and_new_secret(self):
        self.assertEqual(self.rules({}, {"a.py": "k='ghp_" + "a" * 36 + "'\n"}), ["secrets"])
        self.assertEqual(self.rules({}, {".github/workflows/c.yml": "t: ${{ secrets.MY_TOKEN }}\n"}), ["new-secret"])
        self.assertEqual(self.rules({}, {".github/workflows/c.yml": "t: ${{ secrets.MONOREPO_PAT }}\n"}), [])

    def test_alias(self):
        self.assertEqual(self.rules({}, {"a.py": "old = new  # kept for backwards compatibility\n"}), ["no-aliases"])
        self.assertEqual(self.rules({}, {"a.py": "old = new  # alias kept for backward compat  house-rules: allow no-aliases\n"}), [])
        self.assertEqual(self.rules({}, {"a.py": "# backwards compatibility: old questions.md files still compile\n"}), [])
        self.assertEqual(self.rules({}, {"a.py": "`root` is accepted for backwards compatibility\n"}), ["no-aliases"])

    def test_icons(self):
        self.assertEqual(self.rules({"app_shell": True}, {"android/res/mipmap-hdpi/ic_launcher.png": "x"}), ["icons-in-shell"])

    def test_manifest(self):
        m = {"installs": [{"from": "templates/app/a", "to": "app/a"}]}
        files = {"sdk/nextjs/manifest.json": json.dumps(m), "sdk/nextjs/templates/app/a/ok.ts": "x\n",
                 "sdk/nextjs/templates/app/b/missing.ts": "x\n"}
        self.assertEqual(self.rules({"manifests": ["*/nextjs/manifest.json"]}, files), ["template-manifest"])

    def test_sdk_di_class(self):
        cls = "class ErpSdkDependencies {\n  static void register(GetIt getIt) {}\n}\n"

        def sdk(barrel, **more):
            return {"erp/dart/pubspec.yaml": "name: erp_sdk\n", "erp/dart/manifest.json": "{}",
                    "erp/dart/lib/erp_sdk.dart": barrel, **more}

        di = {"erp/dart/lib/src/di/erp_di.dart": cls}
        ok = [sdk(cls), sdk("export 'src/di/erp_di.dart';\n", **di),
              sdk("export 'package:erp_sdk/src/di/erp_di.dart' show ErpSdkDependencies;\n", **di),
              sdk("export 'src/all.dart';\n", **{"erp/dart/lib/src/all.dart": "export 'di/erp_di.dart';\n"}, **di)]
        for files in ok:
            self.assertEqual(self.rules({}, files), [], files["erp/dart/lib/erp_sdk.dart"])
        bad = [sdk("export 'src/a.dart';\n"), sdk("// export 'src/di/erp_di.dart';\n", **di), sdk("library;\n", **di),
               sdk("export 'src/di/erp_di.dart' hide ErpSdkDependencies;\n", **di),
               sdk("class ErpDependencies {\n  static void register(GetIt getIt) {}\n}\n"),
               sdk("class ErpSdkDependencies {}\n")]
        for files in bad:
            self.assertEqual(self.rules({}, files), ["sdk-di-class"], files["erp/dart/lib/erp_sdk.dart"])
        # Not an SDK: a composed copy in an app's cache, and a package with another name.
        self.assertEqual(self.rules({}, {f".rokct/cache/{k}": v for k, v in sdk("library;\n").items()}), [])
        self.assertEqual(self.rules({}, {**sdk("library;\n"), "erp/dart/pubspec.yaml": "name: erp_app\n"}), [])

    def test_render(self):
        import base64
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 20
        stamped = png + b"tEXtrokct-render\x00shared-workflows"
        cfg = {"ui_paths": {"ui/**": "render", "web/**": "screenshot"}}
        body = "Adds a button to the chat screen for users."
        self.assertEqual(self.rules(cfg, {"ui/a.dart": "x\n"}, body), ["render-reference"])
        self.assertEqual(self.rules(cfg, {"ui/a.dart": "x\n", "r/a.png": png.decode("latin1")}, body), ["render-reference"])
        self.assertEqual(self.rules(cfg, {"web/a.tsx": "x\n", "r/a.png": png.decode("latin1")}, body), [])
        self.assertEqual(self.rules(cfg, {"web/a.tsx": "x\n"}, body + " see shot.png"), ["render-reference"])
        self.assertEqual(self.rules(cfg, {"ui/a.dart": "x\n"}, "Removal only: drops the old banner from the chat screen."), [])
        self.assertEqual(self.rules(cfg, {"ui/a.dart": "x\n", "r/a.png": stamped.decode("latin1")}, body), [])

    def test_patches(self):
        good = "From x\nSubject: [PATCH] Sticks: do a thing\n\ndiff --git a/f b/f\n"
        cfg = {"patch_dir": "patches"}
        self.assertEqual(self.rules(cfg, {"patches/series": "0001-a.patch\n", "patches/0001-a.patch": good,
                                          "patches/CHANGES.md": "| 0001 | a |\n"}), [])
        self.assertEqual(self.rules(cfg, {"patches/series": "0001-a.patch\n", "patches/0001-a.patch": good}), ["rakazo-patches"])
        bad = "Subject: [PATCH] do a thing\n\ndiff --git a/f b/f\n"
        self.assertEqual(self.rules(cfg, {"patches/series": "\n", "patches/0001-a.patch": bad,
                                          "patches/CHANGES.md": "0001"}), ["rakazo-patches"])


if __name__ == "__main__":
    unittest.main()
