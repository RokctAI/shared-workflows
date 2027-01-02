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
"""ROKCT house rules: reject a change that breaks our standing rules.

Runs on the DIFF of a branch against its base, so old code never fails a new PR.
The same script runs in three places, so it does not depend on who opened the PR:
  1. CI (reusable workflow house-rules.yml) on public repos;
  2. the verifier before every merge (scripts/house_rules/verify_pr.sh), which covers
     private repos whose Actions minutes are used up;
  3. an optional local pre-push hook (scripts/house_rules/pre-push).

Usage:
  python3 check.py --repo PATH --base origin/main [--head HEAD] [--pr-body-file F] [--pr-title T]
Exit 0 = clean, 1 = a rule was broken (each failure prints a how-to-fix line).

Per-repo settings: .rokct/house-rules.json (all keys optional, see RULES.md).
A single line can be excused with the marker  house-rules: allow <rule-id>  on that line.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from sdk_validator import SPINNER_EXTS, SPINNER_RE, uncovered_template_files  # noqa: E402  one implementation, shared with the SDK validator
from dataclasses import dataclass, field

DEFAULTS = {
    "disable": [],
    # Rule: Frappe is frozen (Ray 2026-12-06). Any changed path matching these fails.
    "frozen_paths": ["frappe/**", "**/frappe/**"],
    # Paths named frappe that are not the frozen Frappe code (e.g. a skill ABOUT Frappe).
    "frozen_allow": [],
    # Rule: branding. Only checked in user-facing copy files.
    "copy_paths": ["**/*.arb", "**/*.html", "**/l10n/**", "**/i18n/**", "**/copy/**",
                   "**/content/**", "**/marketing/**", "**/*.mdx", "**/templates/branding/**"],
    "engine_names": ["Rakazo", "Hermes"],
    # Rule: icons live in the SDK templates/branding folder, never in app shells.
    "app_shell": False,
    # Rule: UI changes need a render reference in the PR body.
    "ui_paths": [],
    # Rule: secrets workflows may use. Anything else new needs a reason (MONOREPO_PAT does GitHub).
    "allowed_secrets": ["MONOREPO_PAT", "GITHUB_TOKEN"],
    # Rule: Rakazo patch set (sticks-server).
    "patch_dir": None,
    # Rule: template files need a manifest entry. Globs of manifest.json files.
    "manifests": [],
    # Rule: no email address in one piece on a page that anybody can open (Ray 2026-12-23). A repo with a next.config.* at
    # its root is a website: SITE_FOLDERS count there too.
    "site_paths": ["**/nextjs/templates/**", "**/nextjs/src/**"],
    # Signed-in pages, what only the server reads, and the shared code that hides an address.
    "site_private": ["**/handson/**", "**/admin/**", "**/manager/**", "**/app/api/**", "**/hidden-email.ts", "**/hidden-email.client.tsx"],
    # Rule: a screen takes the running app's colours (Ray 2026-12-28). Files that may name a colour of their own: an app's
    # palette, drawings, logos, pictures to share and the sign-in pages Ray approved with a look of their own.
    "own_color_free": ["**/app_style.dart", "**/*brand_color*.dart", "**/*palette*.dart", "**/theme/**", "**/*logo*.dart",
                       "**/*splash*.dart", "**/*share_card*.dart", "**/*share_cover*.dart", "**/*login_page*.dart", "**/*painter*.dart"],
    # Rule: what an app shows people under "What's new" is written for any customer (Ray 2027-01-02).
    "people_paths": ["docs/releases/*.md", "platform/whats_new.json"],
    # The owner's own businesses. An app may say its own name: the one its release file has in the heading.
    "people_names": ["Supacharge", "Juvo", "Cortex", "Polaris"],
    # Rule: PR body format.
    "require_pr_body": True,
    # Conventional PR title (feat:, fix(scope): ...), for repos whose semantic check needs it.
    "conventional_title": False,
    "exclude_paths": [".rokct/**", "**/CHANGELOG.md", "**/RULES.md", "**/house_rules/**",
                      "AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "**/decision_log.md"],
}

SECRET_PATTERNS = [
    (r"gh[pousr]_[A-Za-z0-9]{30,}", "GitHub token"),
    (r"github_pat_[A-Za-z0-9_]{40,}", "GitHub fine-grained token"),
    (r"sk-ant-[A-Za-z0-9_\-]{20,}", "Anthropic API key"),
    (r"sk-(?:proj-)?[A-Za-z0-9]{32,}", "OpenAI-style API key"),
    (r"gsk_[A-Za-z0-9]{40,}", "Groq API key"),
    (r"AKIA[0-9A-Z]{16}", "AWS access key"),
    (r"AIza[0-9A-Za-z_\-]{35}", "Google API key"),
    (r"xox[baprs]-[A-Za-z0-9\-]{10,}", "Slack token"),
    (r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----", "private key"),
    (r"sk_live_[A-Za-z0-9]{20,}", "Stripe live key"),
]

ALIAS_PATTERNS = [
    # Compatibility for old NAMES (not old data): an alias/old name/param kept "for backwards compatibility".
    r"(?:accepted|kept|alias|old name|deprecated|parameter|argument|flag)\b.{0,40}backwards?[- ]compat",
    r"backwards?[- ]compat\w*.{0,40}\b(?:alias|shim|old name)",
    r"\bdeprecated alias\b",
    r"\blegacy alias\b",
    r"\bkept for compat",
    r"\bfor compatibility with (?:the )?old\b",
    r"\bold name kept\b",
    r"\balias(?:ed)? for (?:the )?old\b",
    r"\bshim\b.*\b(?:old|legacy|rename)",
]

BRANDING = [
    (r"\b(?:made |built |powered )?by ROKCT\b", "Sticks is never 'by ROKCT' / 'made by ROKCT'. Remove the ROKCT credit."),
    (r"\bSticks OS\b", "Never 'Sticks OS'. Say 'Sticks' or 'the Sticks platform'."),
    (r"\b(?:chat)?bots?\b", "A Stick is never a 'bot'. Say 'Stick'."),
]

# A colour written down in a screen. AppStyle's names here are single colours that no app can change and no mode turns.
OWN_COLOR_RE = re.compile(
    r"\bColor\(0x[0-9A-Fa-f]{6,8}\s*\)|\bColor\.from(?:ARGB|RGBO)\(\s*\d|(?<![\w.])Colors\.(?!transparent\b)\w+"
    r"|\bAppStyle\.(?:black|blackColor|white|blackWithOpacity|whiteWithOpacity|textGrey|text|textHint|hintColor|icons|green|red|redBg|"
    r"starColor|doorColor|bgGrey|mainBack|mainBackDark|dontHaveAccBtnBack|dontHaveAnAccBackDark|borderColor|borderDark|differBorderColor|"
    r"tabBarBorderColor|outlineButtonBorder|iconButtonBack|dragElement|dragElementDark|separatorDot|recommendBg|bannerBg|"
    r"enterOrderButton|orderButtonColor|dotColor|switchBg|bottomNavigationBarColor|unselected\w+)\b")

# Words that tell a customer who asked, who made it or how it is built, in place of what they can do now.
NOT_FOR_PEOPLE = [
    (r"\b(?:as |when |since |because )?you(?: had| have|'ve)? (?:asked|wanted|approved|said|reported|told us|pointed out|ruled)\b", "it answers one person"),
    (r"\byour (?:ruling|feedback)\b", "it answers one person"),
    (r"\b(?:Ray|Claude|Duet)\b", "it names who asked or who made it"),
    (r"\b(?:[Pp]ulsar|[Ff]rappe|[Tt]enants?|[Hh]ub|[Bb]ackend|[Ee]ngine|[Pp]atch(?:es)?|[Pp]ull request|PR|CI|API|SDK|APK)\b", "it says how it is built"),
    (r"(?<![\w&])#\d{2,}\b", "it has a number from our own work"),
    (r"\b[Uu]nit tests?\b|\b\d+ tests?\b|\btests? passed\b", "it is about our tests"),
]


def not_for_people(path, text, names, heading):
    """Why a line under What's new isn't for any customer, or None."""
    if path.endswith(".json"):  # only the words people read, not the reason an update shows nothing
        text = " ".join(re.findall(r'"(?:text|way)"\s*:\s*"((?:[^"\\\\]|\\\\.)*)"', text))
    for pat, why in NOT_FOR_PEOPLE:
        found = re.search(pat, text)
        if found:
            return f"{why}: {found.group(0)}"
    for name in names:
        if re.search(r"\b" + re.escape(name) + r"\b", text, re.I) and name.lower() not in heading.lower():
            return f"it is about one business: {name}"
    return None


ICON_GLOBS = ["**/ic_launcher*.png", "**/ic_launcher*.webp", "**/AppIcon.appiconset/**",
              "**/*.icns", "**/app_icon*.png", "**/app_icon*.ico", "**/launcher_icon*.png",
              "**/mipmap-*/ic_*"]


SITE_FOLDERS = ["app/**", "components/**", "lib/**", "public/**", "data/**", "extensions/**"]
SITE_EXTS = (".tsx", ".ts", ".jsx", ".js", ".mjs", ".html", ".htm", ".mdx", ".md", ".txt", ".json", ".xml", ".svg")
EMAIL_RE = re.compile(r"(?<![\w.+%-])[A-Za-z0-9][\w.+%'-]*(?:@|%40|&#0*64;|&#x0*40;|&commat;)((?:[A-Za-z0-9-]+\.)+([A-Za-z]{2,}))(?![\w-])", re.I)
# you@example.com, a picture's name@2x.png, git@github.com
NOT_EMAIL_RE = re.compile(r"(?:^|\.)(?:example(?:\.\w+)*|test|invalid|png|jpe?g|webp|gif|svg|ico|pdf|[cm]?js|tsx?|css|json|html?|woff2?)$|^github\.com$", re.I)
MAIL_LINK_RE = re.compile(r"[\"'`=(]\s*mailto:", re.I)
# <td>{row.email}</td>: an address that comes from a setting or the server.
SHOWN_EMAIL_RE = re.compile(r"(?:>|^\s*)\{\s*(?:tx\(\s*)?\w+(?:\??\.\w+)*\??\.\w*e?mail(?:_?id|_?address)?\s*\)?\s*\}", re.I)


def plain_email(path, text):
    """What a line would show the programs that collect addresses, or None."""
    if re.match(r"\s*(?://|/?\*|#|<!--|\{/\*)", text) or re.search(r"placeholder|[\"']ph_", text, re.I):
        return None  # a comment, a licence or author line, the hint in an empty form field
    for m in EMAIL_RE.finditer(text):
        if not NOT_EMAIL_RE.search(m.group(1)):
            return "has an email address in one piece"
    if MAIL_LINK_RE.search(text):
        return "has a plain mail link"
    if path.endswith((".tsx", ".jsx")) and SHOWN_EMAIL_RE.search(text):
        return "draws an email address as it is"
    return None


@dataclass
class Result:
    failures: list = field(default_factory=list)

    def fail(self, rule: str, where: str, what: str, fix: str):
        self.failures.append((rule, where, what, fix))


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, encoding="utf-8", errors="replace").stdout


def match(path, globs):
    return any(fnmatch.fnmatch(path, g) or (g.startswith("**/") and fnmatch.fnmatch(path, g[3:])) for g in globs)


def load_config(repo):
    cfg = dict(DEFAULTS)
    p = os.path.join(repo, ".rokct", "house-rules.json")
    if os.path.exists(p):
        with open(p) as f:
            user = json.load(f)
        for k, v in user.items():
            if k.startswith("_"):
                continue
            if k.endswith("_extra") and isinstance(v, list):
                cfg[k[:-6]] = list(cfg.get(k[:-6]) or []) + v
            else:
                cfg[k] = v
    return cfg


def changed_files(repo, base, head):
    out = git(repo, "diff", "--name-status", "-M", f"{base}...{head}")
    files = []
    for line in out.splitlines():
        parts = line.split("\t")
        status = parts[0][0]
        files.append((status, parts[-1], parts[1] if status == "R" else None))
    return files


def added_lines(repo, base, head, path):
    out = git(repo, "diff", "-U0", f"{base}...{head}", "--", path)
    lines, n = [], 0
    for line in out.splitlines():
        m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
        if m:
            n = int(m.group(1))
            continue
        if line.startswith("+") and not line.startswith("+++"):
            lines.append((n, line[1:]))
            n += 1
    return lines


def removed_lines(repo, base, head, path):
    out = git(repo, "diff", "-U0", f"{base}...{head}", "--", path)
    return {line[1:].strip() for line in out.splitlines() if line.startswith("-") and not line.startswith("---")}


def allowed(line, rule):
    return re.search(r"house-rules:\s*allow\s+" + re.escape(rule), line) is not None


def check(repo, base, head, pr_body, pr_title, pr_artifacts=()) -> Result:
    cfg = load_config(repo)
    off = set(cfg["disable"])
    r = Result()
    files = changed_files(repo, base, head)
    # Secrets the repo's workflows already use on the base branch are known; only brand-new ones fail.
    try:
        wf = git(repo, "grep", "-h", "-o", r"secrets\.[A-Za-z0-9_]*", base, "--", ".github/workflows")
        cfg["allowed_secrets"] = list(cfg["allowed_secrets"]) + [l.split(".", 1)[1] for l in wf.splitlines()]
    except subprocess.CalledProcessError:
        pass
    on = lambda rule: rule not in off  # noqa: E731
    site_paths = list(cfg["site_paths"])
    if any(f.startswith("next.config.") for f in git(repo, "ls-tree", "--name-only", head).splitlines()):
        site_paths += SITE_FOLDERS

    for status, path, old in files:
        frozen = lambda x: x and match(x, cfg["frozen_paths"]) and not match(x, cfg["frozen_allow"])  # noqa: E731
        # Deleting a frappe/ file is allowed: Frappe code is being removed where pulsar/ already
        # covers it (Ray 2026-12-18). Adding, editing or renaming one still fails.
        if on("frozen-frappe") and status != "D" and (frozen(path) or frozen(old)):
            r.fail("frozen-frappe", path, "changes a frappe/ path; Frappe is frozen (Ray 2026-12-06).",
                   "Revert this file and make the change in the SDK's pulsar/ folder instead. "
                   "Only deleting a frappe/ file is allowed.")
        if on("icons-in-shell") and cfg["app_shell"] and status in "AR" and match(path, ICON_GLOBS):
            r.fail("icons-in-shell", path, "adds an app icon to an app shell.",
                   "Delete it here. Icons live in the home SDK's templates/branding/ and are copied in by the installer.")

    for status, path, _ in files:
        if status == "D" or match(path, cfg["exclude_paths"]):
            continue
        try:
            lines = added_lines(repo, base, head, path)
        except subprocess.CalledProcessError:
            continue
        is_copy = match(path, cfg["copy_paths"])
        is_workflow = path.startswith(".github/workflows/")
        # A test may name a spinner to prove that none shows.
        is_test = path.endswith("_test.dart") or re.search(r"(^|/)(tests?|__tests__)/|\.(test|spec)\.[jt]sx?$", path)
        is_site = path.endswith(SITE_EXTS) and match(path, site_paths) and not match(path, cfg["site_private"]) and not is_test
        is_screen = on("own-color") and re.search(r"(^|/)dart/(lib|templates)/.*\.dart$", path) and not is_test \
            and not match(path, cfg["own_color_free"])
        is_people = on("words-for-people") and match(path, cfg["people_paths"])
        heading = git(repo, "show", f"{head}:{path}").split("\n", 1)[0] if is_people and path.endswith(".md") else ""
        was = []

        def gone():  # the lines this change takes away here: one that only moved is not new
            if not was:
                was.append(removed_lines(repo, base, head, path))
            return was[0]

        for n, text in lines:
            where = f"{path}:{n}"
            if on("secrets"):
                for pat, name in SECRET_PATTERNS:
                    if re.search(pat, text) and not allowed(text, "secrets"):
                        r.fail("secrets", where, f"looks like a real {name} in the code.",
                               "Remove it, rotate the key, and read it from a secret or env var instead.")
            if on("new-secret") and is_workflow:
                for name in re.findall(r"secrets\.([A-Za-z0-9_]+)", text):
                    if name not in cfg["allowed_secrets"] and not allowed(text, "new-secret"):
                        r.fail("new-secret", where, f"uses secret {name}, which is not on this repo's list.",
                               "For GitHub access use secrets.MONOREPO_PAT. If a new secret is truly needed, add it to "
                               "allowed_secrets in .rokct/house-rules.json and say why in the PR.")
            if on("no-aliases"):
                for pat in ALIAS_PATTERNS:
                    if re.search(pat, text, re.I) and not allowed(text, "no-aliases"):
                        r.fail("no-aliases", where, "keeps an old name / compatibility shim (NO ALIASES, Ray 2026-12-07).",
                               "Nothing is live: rename every caller and delete the old name in the same change.")
                        break
            if on("no-spinners") and path.endswith(SPINNER_EXTS) and not is_test and SPINNER_RE.search(text) \
                    and not allowed(text, "no-spinners"):
                r.fail("no-spinners", where, "adds a loading spinner; our UI loads with shimmers only (Ray).",
                       "Show the shape of what is loading instead: Skeleton and SkeletonList in an app (core base/dart "
                       "components/loading/skeleton.dart), components/ui/loading-shapes.tsx on the web (core base/nextjs).")
            if is_screen and not text.lstrip().startswith("//") and OWN_COLOR_RE.search(text) and not allowed(text, "own-color") \
                    and text.strip() not in gone():
                r.fail("own-color", where, f"names a colour of its own: {OWN_COLOR_RE.search(text).group(0)} (Ray 2026-12-28).",
                       "Ask for its role, so every app shows its own in light and dark: AppStyle.inkFor, secondaryInkFor, faintFor, cardFor, "
                       "cardAltFor, surfaceFor, strokeFor and primaryFor take Theme.of(context).brightness; onPrimaryFor and onInkFor are for "
                       "words on those fills; good, waiting, alert and onAlert mean something; scrim and onScrim lie over a picture, shadow "
                       "under a card. Meant to be this colour anywhere? Say why on the line: house-rules: allow own-color (reason).")
            if on("no-plain-email") and is_site and plain_email(path, text) and not allowed(text, "no-plain-email"):
                r.fail("no-plain-email", where, f"{plain_email(path, text)}; no public page shows bots an address (Ray 2026-12-23).",
                       "Draw it with <HiddenEmail name=\"help\" site=\"example.com\" />, or words that may hold one with "
                       "<EmailText text={words} /> (core base/nextjs docs/hidden-email.md). Only for signed-in people? Mark the "
                       "line: house-rules: allow no-plain-email.")
            if is_people and not allowed(text, "words-for-people"):
                why = not_for_people(path, text, cfg["people_names"], heading)
                if why:
                    r.fail("words-for-people", where, f"What's new speaks to every customer, and {why} (Ray 2027-01-02).",
                           "Say what anybody who uses it can do now, and the way there. What changed for the owner behind the screens goes to "
                           "him in the chat, never into this file.")
            if on("branding") and is_copy:
                for pat, fix in BRANDING:
                    if re.search(pat, text, re.I if "bot" in pat else 0) and not allowed(text, "branding"):
                        r.fail("branding", where, f"copy says: {text.strip()[:80]}", fix)
                for name in cfg["engine_names"]:
                    if re.search(r"\b" + re.escape(name) + r"\b", text) and not allowed(text, "branding"):
                        r.fail("branding", where, f"names the engine ({name}) in product copy.",
                               "Never name the engine in copy. A Stick runs on the Sticks platform.")

    if on("rakazo-patches") and cfg["patch_dir"]:
        check_patches(repo, base, head, files, cfg["patch_dir"], r)
    if on("template-manifest") and cfg["manifests"]:
        check_manifests(repo, head, files, cfg["manifests"], r)
    if on("sdk-di-class"):
        check_sdk_di_class(repo, head, files, r)
    if on("render-reference") and cfg["ui_paths"] and pr_body is not None:
        check_ui_proof(repo, base, head, files, pr_body, cfg, r, pr_artifacts)
    if on("pr-format") and pr_body is not None and cfg["require_pr_body"]:
        if len(pr_body.strip()) < 40:
            r.fail("pr-format", "PR body", "is empty or too short.",
                   "Say what changed, why (cite Ray's ruling if any), and how it was tested.")
        if pr_title is not None and re.match(r"^(update|fix|changes?|wip)\b\s*\S*$", pr_title.strip(), re.I):
            r.fail("pr-format", "PR title", f"'{pr_title}' does not say what changed.",
                   "Use a sentence that says what the change does.")
        if pr_title is not None and cfg["conventional_title"] and not re.match(
                r"^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([^)]+\))?!?: \S", pr_title):
            r.fail("pr-format", "PR title", f"'{pr_title}' is not a conventional title.",
                   "Start it with a type, e.g. 'feat(scope): what it does' or 'fix: what it fixes'.")
    return r


IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif")
RENDER_STAMP = b"rokct-render"
UI_EXEMPT = "Nothing to see? Write 'no visible change' in the PR body, or 'removal only' for a removal."


def _ui_kind(path, cfg):
    """ui_paths is a list (kind from ui_proof) or {glob: "render"|"screenshot"}."""
    up = cfg["ui_paths"]
    if isinstance(up, dict):
        for g, kind in up.items():
            if match(path, [g]):
                return kind
        return None
    return cfg.get("ui_proof", "screenshot") if match(path, up) else None


def _is_image(b):
    return b[:8] == b"\x89PNG\r\n\x1a\n" or b[:3] == b"\xff\xd8\xff" or b[:4] == b"RIFF" or b[:4] == b"GIF8"


def _fetch(url):
    import urllib.request
    req = urllib.request.Request(url)
    tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if tok and ("github.com" in url or "githubusercontent.com" in url):
        req.add_header("Authorization", f"token {tok}")
    m = re.match(r"https://github\.com/([^/]+/[^/]+)/blob/([^/]+)/(.+)", url)
    if m:  # blob page -> raw file
        req.full_url = f"https://api.github.com/repos/{m.group(1)}/contents/{m.group(3)}?ref={m.group(2)}"
        req.add_header("Accept", "application/vnd.github.raw")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.read(20_000_000)
    except Exception:  # noqa: BLE001
        return None


def has_renders_artifact(artifacts):
    """The PR's Artifacts tab holds a `renders` page with a picture in it (agent repo's pr_artifact.py).
    Renders go there and in the project folder, not in the repo (Ray 2026-12-19). The page keeps
    small JPEG copies, so the render tool's stamp cannot be checked on them."""
    return any(a.get("name") == "renders" and "data:image/" in (a.get("body") or "") for a in artifacts)


def check_ui_proof(repo, base, head, files, body, cfg, r: Result, artifacts=()):
    kinds = {}
    for s_, p, _ in files:
        if s_ != "D":
            k = _ui_kind(p, cfg)
            if k:
                kinds.setdefault(k, p)
    if not kinds or re.search(r"no visible change|removal only", body, re.I) or has_renders_artifact(artifacts):
        return
    images = []  # (name, bytes)
    for s_, p, _ in files:
        if s_ in "AMR" and p.lower().endswith(IMG_EXT):
            try:
                images.append((p, subprocess.run(["git", "-C", repo, "show", f"{head}:{p}"], capture_output=True,
                                                 check=True).stdout))
            except subprocess.CalledProcessError:
                pass
    for url in set(re.findall(r"https://[^\s)\]\"'>]+", body)):
        if url.lower().split("?")[0].endswith(IMG_EXT) or "user-attachments" in url or "/blob/" in url:
            b = _fetch(url)
            if b:
                images.append((url, b))
    real = [(n, b) for n, b in images if _is_image(b)]
    if "render" in kinds:
        if not any(RENDER_STAMP in b for _, b in real):
            r.fail("render-reference", kinds["render"],
                   "changes app UI but the PR carries no render made by the render tool.",
                   "Make the render with RokctAI/shared-workflows scripts/render (render.py frame ...), then attach it "
                   "to the PR's Artifacts tab as `renders` (agent repo .rokct/tools/pr_artifact.py). " + UI_EXEMPT)
    if "screenshot" in kinds and not real:
        r.fail("render-reference", kinds["screenshot"],
               "changes web UI but the PR carries no screenshot (a real image file, not a mention).",
               "Screenshot the built page and attach it to the PR's Artifacts tab as `renders` "
               "(agent repo .rokct/tools/pr_artifact.py). " + UI_EXEMPT)


def check_patches(repo, base, head, files, pdir, r: Result):
    series_path = f"{pdir}/series"
    try:
        series = [l.strip() for l in git(repo, "show", f"{head}:{series_path}").splitlines()
                  if l.strip() and not l.startswith("#")]
    except subprocess.CalledProcessError:
        return
    present = set(git(repo, "ls-tree", "--name-only", f"{head}:{pdir}").split())
    for name in series:
        if name not in present:
            r.fail("rakazo-patches", series_path, f"lists {name}, which does not exist.",
                   "Add the patch file or remove the line from series.")
    if len(set(series)) != len(series):
        r.fail("rakazo-patches", series_path, "lists a patch twice.", "Keep each patch once, in order.")
    nums = [n.split("-")[0] for n in series]
    if len(set(nums)) != len(nums):
        r.fail("rakazo-patches", series_path, "two patches share a number.", "Give the new patch the next free number.")
    for status, path, _ in files:
        if status == "D" or not path.startswith(pdir + "/") or not path.endswith(".patch"):
            continue
        name = path[len(pdir) + 1:]
        if name not in series:
            r.fail("rakazo-patches", path, "is not listed in patches/series, so it is never applied.",
                   "Add its file name to patches/series in order.")
        if not re.match(r"^\d{4}-[a-z0-9-]+\.patch$", name):
            r.fail("rakazo-patches", path, "name is not NNNN-short-name.patch.", "Rename it, e.g. 0056-what-it-does.patch.")
        body = git(repo, "show", f"{head}:{path}")
        header = body.split("\ndiff --git", 1)[0]
        if not re.search(r"^Subject: ", header, re.M):
            r.fail("rakazo-patches", path, "has no git format-patch header (From/Subject).",
                   "Make it with `git format-patch -1` from a checkout of the pinned tag, so it carries the change note.")
        elif not re.search(r"^Subject: \[PATCH[^\]]*\]\s*(Sticks|ROKCT)\b", header, re.M) and \
                not re.search(r"^Upstream: ", header, re.M):
            r.fail("rakazo-patches", path,
                   "Subject does not mark it as our modification (Apache-2.0 sec. 4b: modified files carry a change notice).",
                   "Start the Subject with 'Sticks: ' (e.g. 'Subject: [PATCH] Sticks: <what it changes>'), "
                   "or add 'Upstream: elie222/rakazo#NNNN' if it is a copy of an upstream PR.")
        if re.search(r"^diff --git a/(LICENSE|NOTICE)", body, re.M):
            r.fail("rakazo-patches", path, "edits upstream's LICENSE or NOTICE.", "Leave upstream's LICENSE/NOTICE untouched.")
    # A new patch must be in the change list.
    added = [p for s, p, _ in files if s == "A" and p.startswith(pdir + "/") and p.endswith(".patch")]
    if added:
        listed = git(repo, "diff", f"{base}...{head}", "--", f"{pdir}/CHANGES.md")
        for p in added:
            num = os.path.basename(p)[:4]
            if num not in listed:
                r.fail("rakazo-patches", p, "is new but not in the change list.",
                       f"Add a line for {num} (what it changes and why) to patches/CHANGES.md.")


def check_manifests(repo, head, files, globs, r: Result):
    manifests = [p for p in git(repo, "ls-tree", "-r", "--name-only", head).splitlines()
                 if p.endswith("manifest.json") and match(p, globs)]
    for mpath in manifests:
        root = os.path.dirname(mpath)
        tdir = (root + "/" if root else "") + "templates/"
        new = [p for s, p, _ in files if s in "AR" and p.startswith(tdir)]
        if not new:
            continue
        try:
            data = json.loads(git(repo, "show", f"{head}:{mpath}"))
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            r.fail("template-manifest", mpath, "is not valid JSON.", "Fix the JSON.")
            continue
        rels = {(p[len(root) + 1:] if root else p): p for p in new}
        for rel in uncovered_template_files(data, list(rels)):
            p = rels[rel]
            r.fail("template-manifest", p, f"is a new template file with no install entry in {mpath}.",
                   f"Add an installs entry whose 'from' covers {rel} (missing entries broke sticks-web).")


def check_sdk_di_class(repo, head, files, r: Result):
    """Every Dart SDK a PR touches exports <Name>SdkDependencies with a static register().

    The composer writes `<Name>SdkDependencies.register(GetIt.instance)` into main.dart for every SDK an app
    composes, importing only lib/<sdk>.dart, so an SDK without it breaks the app at release, not at its own PR."""
    def show(path):
        try:
            return git(repo, "show", f"{head}:{path}")
        except subprocess.CalledProcessError:
            return None

    tree = set(git(repo, "ls-tree", "-r", "--name-only", head).splitlines())
    touched = set()
    for _, path, _ in files:
        d = "" if path.startswith(".rokct/") else os.path.dirname(path)  # .rokct/cache/ holds composed copies
        while d:
            if f"{d}/pubspec.yaml" in tree and f"{d}/manifest.json" in tree:
                touched.add(d)
                break
            d = os.path.dirname(d)
    for d in sorted(touched):
        m = re.search(r"^name:\s*['\"]?(\w+_sdk)\b", show(f"{d}/pubspec.yaml") or "", re.M)
        barrel = f"{d}/lib/{m.group(1)}.dart" if m else None
        if not barrel or barrel not in tree:
            continue
        sdk = m.group(1)
        cls = "".join(part.capitalize() for part in sdk.split("_")) + "Dependencies"
        # The barrel, and every file of this SDK it exports, directly or through another export.
        todo, seen, found = [barrel], set(), False
        while todo and not found:
            f = todo.pop()
            if f in seen or f not in tree:
                continue
            seen.add(f)
            text = re.sub(r"^\s*//.*$", "", show(f) or "", flags=re.M)
            cm = re.search(r"\bclass\s+" + cls + r"\b(.*)", text, re.S)
            found = bool(cm and re.search(r"\bstatic\s+[\w<>?]+\s+register\s*\(", cm.group(1)))
            for uri, combinators in re.findall(r"^\s*export\s+['\"]([^'\"]+)['\"]([^;]*);", text, re.M):
                show_only = re.search(r"\bshow\b([^;]*)", combinators)
                hidden = re.search(r"\bhide\b([^;]*)", combinators)
                if (show_only and not re.search(rf"\b{cls}\b", show_only.group(1))) or \
                        (hidden and re.search(rf"\b{cls}\b", hidden.group(1))):
                    continue
                if uri.startswith(f"package:{sdk}/"):
                    todo.append(f"{d}/lib/{uri.split('/', 1)[1]}")
                elif ":" not in uri:
                    todo.append(os.path.normpath(os.path.join(os.path.dirname(f), uri)))
        if not found:
            r.fail("sdk-di-class", barrel, f"does not export {cls} with a static register(). Every app that composes "
                   f"{sdk} would stop building with \"Undefined name '{cls}'\".",
                   f"Add `class {cls} {{ static void register(GetIt getIt) {{}} }}` in lib/src/, export it from "
                   f"lib/{sdk}.dart and list get_it in pubspec.yaml (as pay's erp/dart does). It may stay empty.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--pr-body-file")
    ap.add_argument("--pr-title")
    ap.add_argument("--pr-artifacts-file", help="JSON from GET /repos/OWNER/REPO/pulls/N/artifacts")
    a = ap.parse_args()
    body = open(a.pr_body_file).read() if a.pr_body_file else None
    artifacts = json.load(open(a.pr_artifacts_file)) if a.pr_artifacts_file else []
    try:
        res = check(a.repo, a.base, a.head, body, a.pr_title, artifacts)
    except subprocess.CalledProcessError as e:
        print(f"House rules: could not compare {a.base}...{a.head}: {e.stderr.strip()}\n"
              "    How to fix: fetch more history (e.g. git fetch --depth=200 origin main) and run again.")
        return 2
    if not res.failures:
        print("House rules: all clear.")
        return 0
    print(f"House rules: {len(res.failures)} problem(s). This change is rejected until they are fixed.\n")
    for rule, where, what, fix in res.failures:
        print(f"[{rule}] {where}: {what}\n    How to fix: {fix}")
        if os.environ.get("GITHUB_ACTIONS") and ":" in where and not where.startswith("PR "):
            f, _, ln = where.rpartition(":")
            if ln.isdigit():
                print(f"::error file={f},line={ln},title=house rule {rule}::{what} {fix}")
    print("\nRules and how to excuse one line: RokctAI/shared-workflows scripts/house_rules/RULES.md")
    return 1


if __name__ == "__main__":
    sys.exit(main())
