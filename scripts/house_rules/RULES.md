# ROKCT house rules

Every PR, whoever opened it (a thread, Claude Duet, the Aider CI fixer, a Stick builder, a person),
is checked against these rules. A broken rule rejects the PR with a how-to-fix line. Only the
lines a PR adds are checked, so old code never blocks a new PR (`sdk-di-class` looks at the whole
SDK the PR touches).

Where it runs:
- **Public repos:** CI job "House rules" (reusable workflow `house-rules.yml`).
- **Private repos** (no Actions minutes until January): the verifier runs
  `bash scripts/house_rules/verify_pr.sh OWNER/REPO PR` before every merge and does not merge on a failure.
- **Locally (optional):** `scripts/house_rules/pre-push` as a git pre-push hook.

| Rule id | What it rejects | Source |
|---|---|---|
| `frozen-frappe` | Any change under a `frappe/` path. Change the SDK's `pulsar/` instead. Deleting a `frappe/` file is allowed, so code that `pulsar/` already covers can be removed. Adding, editing or renaming one still fails. Paths only named after Frappe (e.g. a skill about it) go in `frozen_allow`. | Ray 2026-12-06; deletions allowed Ray 2026-12-18 |
| `no-aliases` | Comments that keep an old name: "backward compat", "deprecated alias", "kept for compat", old-name shims. Rename every caller and delete the old name. | Ray 2026-12-07 |
| `rakazo-patches` | (sticks-server) a patch not in `series`, a `series` line with no file, duplicate numbers, a name not `NNNN-name.patch`, no format-patch header, a Subject not starting `Sticks:` (Apache-2.0 change notice) unless it has `Upstream: elie222/rakazo#N`, edits to upstream LICENSE/NOTICE, a new patch missing from `patches/CHANGES.md`. CI's Engine job proves the set still applies; the weekly sync flags patches upstream already has. | NOTICE, patches/README.md |
| `template-manifest` | A new file under an SDK `templates/` folder with no `installs` entry whose `from` covers it. | sticks-web break, agent #1034/#1044 |
| `sdk-di-class` | A Dart SDK the PR touches (a folder with `pubspec.yaml` and `manifest.json`, named `<name>_sdk`) that does not export `<Name>SdkDependencies` with a static `register()`. The composer registers that class in the `main.dart` of every app that composes the SDK, so without it the app stops building. | Sticks 1.2.46 release break (erp_sdk, projects_sdk), queue item 301 |
| `branding` | In product copy (arb, html, l10n/i18n, content, marketing, mdx, branding): "by ROKCT"/"made by ROKCT", "Sticks OS", calling a Stick a "bot", naming the engine (Rakazo, Hermes). | Ray 2026-12-04 |
| `no-spinners` | New loading spinners in an app, a web page, its styles or plain HTML: CircularProgressIndicator, LinearProgressIndicator, CupertinoActivityIndicator, SpinKit*, `animate-spin`, Loader and loader icons, `spinner-border`, `@keyframes spin`. Show the shape of what is loading instead: `Skeleton` in an app (core `base/dart/.../components/loading/skeleton.dart`), `components/ui/loading-shapes.tsx` on the web (core `base/nextjs`). A small one inside a pressed button, or a bar that shows real progress, carries `house-rules: allow no-spinners` with the reason. Only added lines; tests may name one. | Ray 2026-12-22: "no spinners, shimmers only" |
| `own-color` | A colour written down in an app's screen (`dart/lib`, `dart/templates`): `Color(0x...)`, `Colors.white`, or one of AppStyle's single colours such as `AppStyle.black`. Ask for the role instead, so every app shows its own in light and dark: `inkFor`, `secondaryInkFor`, `faintFor`, `cardFor`, `cardAltFor`, `surfaceFor`, `strokeFor`, `primaryFor`, `onPrimaryFor`, `onInkFor`, `good`, `waiting`, `alert`, `onAlert`, `scrim`, `onScrim`, `shadow` (core `base/dart/.../theme/app_style.dart`). An app's palette, drawings, logos, share pictures and sign-in pages are left out (`own_color_free`, more with `own_color_free_extra`). A colour that is meant anywhere, such as the paper a receipt prints on, carries `house-rules: allow own-color` with the reason. Only added lines; one that only moved counts as old. | Ray 2026-12-28: "sweep all sdks for colors" |
| `words-for-people` | What's new (an app's `docs/releases/*.md`, the server's `platform/whats_new.json`) in words that aren't for any customer: "as you asked", who asked or made it, one of the owner's businesses (`people_names`; an app may say the name in its own heading), how it is built (engine, hub, tenant, patch), tests or our own numbers. Say what anybody can do now and the way there. A line that is meant carries `house-rules: allow words-for-people`. | Ray 2027-01-02: "updates notes shouldn't be focused on me" |
| `no-plain-email` | An email address in one piece on a page that anybody can open: the address in the code or a text, a `mailto:` link, or `{row.email}` drawn as it is. In an SDK's `nextjs/` and in a website's own folders. Draw one address with `HiddenEmail`, words or HTML that may hold some with `EmailText` or `EmailHtml` (core `base/nextjs/docs/hidden-email.md`): people see it, the programs that collect addresses for spam don't. Not checked: tests, comments, licence and author lines, `you@example.com` in a form field, signed-in pages (`handson/`, `admin/`, `manager/`), `app/api/`. | Ray 2026-12-23: "Hide emails everywhere then so all sites have it hidden to bots", "add it as rule in SDK ecosystem" |
| `secrets` | Real-looking keys/tokens/private keys in code. | |
| `new-secret` | A workflow using a secret not in `allowed_secrets` (default MONOREPO_PAT, GITHUB_TOKEN). Use MONOREPO_PAT for GitHub. | Ray 2026-12-07 |
| `icons-in-shell` | (repos with `"app_shell": true`) app icon files added to the shell. Icons live in the home SDK's `templates/branding/`. | Ray 2026-12-04 |
| `render-reference` | A PR touching `ui_paths` must carry real proof of the changed UI: a `renders` page on the PR's Artifacts tab (read by `verify_pr.sh`), or an image file added in the PR or linked in its body (not just a mention). `render` paths (Flutter app UI) need a PNG made by the render tool (`scripts/render`, `render.py frame`, which stamps it); `screenshot` paths (sites, Frappe-style/Pulsar web pages) need a screenshot of the built page. Exempt: "removal only" / "no visible change" in the body. | Ray 2026-12-12; Artifacts tab Ray 2026-12-19 |
| `missing-call` | (SDK repos, `verify_pr.sh` only) An app or website names a call that the server doesn't have once the PR is in, or a part of the server no longer starts. Merge the server part first, or take the button out. Old misses stand in agent `.rokct/tools/missing_calls_known.txt`, each under its queue item; that list only gets shorter. | Ray: nothing on screen may lead nowhere; queue item 672 |
| `same-name`, `missing-page` | (same look) Two SDKs of one app use one name for two things, so the app stops building; or a page of an SDK is missing from usesticks.com and nobody said so. Give the newer one another name; do what the details say. | agent queue items 312 and 1034 |
| `apps-to-mend` | (same look, a warning, not a refusal) An app keeps an older copy of a native template that the PR changes, so it can't be put together until its copy is new too. Merge the PR only when a branch in each named app is ready to go in right after it (core `base/dart/AGENTS.md`). | agent queue item 1034 |
| `pr-format` | Empty/too-short PR body, a title like "Update", or (with `"conventional_title": true`) a title without a `feat:`/`fix(scope):` type. | |

## Per-repo settings: `.rokct/house-rules.json`

```json
{
  "patch_dir": "patches",
  "manifests": ["*/nextjs/manifest.json"],
  "ui_paths": {"lib/**/*.dart": "render", "web/**/*.tsx": "screenshot"},
  "ui_proof": "screenshot",
  "app_shell": true,
  "copy_paths_extra": ["site/**"],
  "allowed_secrets_extra": ["PLAY_SERVICE_ACCOUNT"],
  "disable": ["pr-format"]
}
```

Any list key ending in `_extra` adds to the default list instead of replacing it.

## Excusing one line

Put `house-rules: allow <rule-id>` on that line (e.g. a test that must contain a fake key), and
say why in the PR. Never excuse `frozen-frappe`.

## Adding a rule

Add it to `check.py`, a test to `test_check.py`, and a row here, citing Ray's ruling.

## Auto-merge repos

`universal-merge.yml` (the auto-merge bot) runs the same check before arming auto-merge, on the PR
event and in its hourly sweep, and disarms auto-merge when a later push breaks a rule. So repos
whose PRs merge on green (PlatformStack, The-Rokct-Protocol, opportunities, RokctAI_frontend,
sticks) never auto-merge a PR that breaks house rules, even before the check is a required one.
