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

"""Audits every SDK in the workspace: structure, manifest imports,
cross-feature SDK imports (ADR-005), and gateway cmds (every cmd a dart
half POSTs must be whitelisted by the same SDK's frappe half).

The enforced structure is re-derived from a 2026-08 census of all 25 fleet
SDKs (directory -> SDKs having it, counted with the same combined
common/ + persona logic validate_structure uses):

    di 24 | application 18 | infrastructure/repositories 16 |
    domain/interface 13 | infrastructure/services 9 |
    infrastructure/models 6 | utils 5 | infrastructure/database 2

Rules follow the census: near-universal dirs (>=90%) are ERRORs,
common-but-not-universal (>=50%) are WARNINGs, minority patterns are not
required at all. Uniformity rules stay strict regardless of counts: the
repository folder must be spelled `infrastructure/repositories` (plural),
`infrastructure/models` must be sliced into data/ + response/ wherever it
exists, and `infrastructure/database` is required exactly when the
manifest declares the `database` key (2/2 correlation in the fleet).

Beyond the dart halves, SDK modules also ship sibling flavor halves —
`<module>/frappe/` and `<module>/nextjs/` (e.g. corporate's tender/frappe +
tender/nextjs), each with its own manifest.json. Those are discovered and
audited ADDITIVELY, after the dart pass: the dart discovery, registry,
structure rules, import validation and audit ordering are untouched (shared
CI tooling — existing consumers must see byte-identical dart results).
Flavor halves get proportional checks only: manifest parses, declared
install `from` paths exist, plus the compliance scan (with --compliance)
over their src/ and tests/. The dart-census structure rules above are
dart-only and are never applied to frappe/nextjs halves.
"""
import argparse
import os
import json
import re
import sys
import subprocess
from pathlib import Path
from datetime import datetime

class SDKLogger:
    def __init__(self, log_dir="."):
        self.audit_log = os.path.join(log_dir, "sdk_audit.log")
        self.error_log = os.path.join(log_dir, "sdk_errors.log")
        self.valid_log = os.path.join(log_dir, "sdk_valid.log")
        self.issues = {} # sdk_name -> [messages]
        self.valid_sdks = []
        
        # Clear old logs
        open(self.audit_log, 'w').close()
        open(self.error_log, 'w').close()
        open(self.valid_log, 'w').close()

    def log(self, message, level="INFO", sdk_name=None):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        formatted_msg = f"[{timestamp}] [{level}] {message}"
        
        with open(self.audit_log, 'a', encoding='utf-8') as f:
            f.write(formatted_msg + "\n")
        
        if level in ["ERROR", "WARNING"] and sdk_name:
            if sdk_name not in self.issues:
                self.issues[sdk_name] = []
            self.issues[sdk_name].append(formatted_msg)
        
        print(formatted_msg)

    def write_summaries(self, all_sdks):
        # Write Valid SDKs
        invalid_sdks = self.issues.keys()
        valid_sdks = [sdk for sdk in all_sdks if sdk not in invalid_sdks]
        
        with open(self.valid_log, 'w', encoding='utf-8') as f:
            f.write("=== 100% VALID SDKS ===\n")
            for sdk in sorted(valid_sdks):
                f.write(f"{sdk}\n")
        
        # Write Grouped Errors
        with open(self.error_log, 'w', encoding='utf-8') as f:
            f.write("=== SDK ISSUES SUMMARY ===\n\n")
            for sdk in sorted(self.issues.keys()):
                f.write(f"SDK: {sdk}\n")
                for issue in self.issues[sdk]:
                    f.write(f"  - {issue}\n")
                f.write("\n")


def run_compliance_scanner(sdk_name, dart_dir, root_dir, logger, scan_dirs=None):
    # Relative to this script's own location, not a hardcoded personal path -
    # this script and compliance_scanner.py live side by side in
    # shared-workflows/scripts/, so this resolves correctly whether run
    # locally or from a CI checkout, on any machine/account.
    scanner_path = Path(__file__).resolve().parent / "compliance_scanner.py"
    if not scanner_path.exists():
        logger.log(f"Compliance scanner not found at {scanner_path}", "ERROR")
        return False

    logger.log(f"Running compliance scanner in {dart_dir}...")
    
    env = os.environ.copy()
    env["EVIDENCE_REPO_DIR"] = str(root_dir)
    
    # scan_dirs (used for frappe/nextjs flavor halves) narrows the scan to
    # specific subdirectories (e.g. src/ + tests/) instead of the whole tree.
    # Running with cwd inside the SDK half is also what lifts the scanner's
    # vendored-framework directory exclusion ("frappe" et al. in
    # compliance/config.py DEFAULT_EXCLUDE_DIRS) for exactly this SDK's own
    # tree: os.walk pruning only ever removes CHILD directories of the walk
    # root, so a vendored frappe/ checkout elsewhere stays excluded while the
    # SDK's own frappe half — the walk root itself — gets scanned.
    cmd = [sys.executable, str(scanner_path)]
    if scan_dirs:
        cmd += [str(d) for d in scan_dirs]

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(dart_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env
        )
        
        out = proc.stdout + proc.stderr
        if "ARCHITECTURAL COMPLIANCE FAILED" in out:
            # Try to extract violation count
            match = re.search(r"ARCHITECTURAL COMPLIANCE FAILED: (\d+)", out)
            count = match.group(1) if match else "some"
            logger.log(f"Compliance check FAILED for {sdk_name} ({count} violations).", "ERROR", sdk_name)
            return False
        
        logger.log(f"Compliance check PASSED for {sdk_name}.", "INFO")
        return True
    except Exception as e:
        logger.log(f"Error running compliance scanner for {sdk_name}: {e}", "ERROR", sdk_name)
        return False

def find_manifests(root_dir):
    manifests = []
    for root, dirs, files in os.walk(root_dir):
        if 'node_modules' in dirs:
            dirs.remove('node_modules')
        if '.next' in dirs:
            dirs.remove('.next')
        if '.kilo' in dirs:
            dirs.remove('.kilo')
        if '.rokct' in dirs:
            dirs.remove('.rokct')
        if 'manifest.json' in files and 'dart' in root:
            manifests.append(os.path.join(root, 'manifest.json'))
    return manifests

# The non-dart SDK flavor halves the fleet layout doctrine defines: an SDK
# module is <module>/<flavor>/ with a manifest.json per flavor
# (e.g. tender/dart, tender/frappe, tender/nextjs — see the app_type flavor
# blocks handled in parse_manifests). dart is handled by find_manifests /
# parse_manifests exactly as before; these are discovered additively.
FLAVOR_DIRS = ('frappe', 'nextjs')

def find_flavor_manifests(root_dir):
    """Discovers `*/frappe/manifest.json` and `*/nextjs/manifest.json`.

    Returns [(manifest_path, flavor)]. Additive alongside find_manifests():
    any path find_manifests() already claims ('dart' in the path) is skipped
    here so nothing is ever audited twice, and dart discovery itself is
    untouched. The discriminator is a manifest.json sitting directly inside a
    frappe/ or nextjs/ directory — a vendored copy of the Frappe FRAMEWORK
    (or a nextjs app checkout) has no manifest.json at its root, so vendored
    trees are naturally not picked up as SDK halves.
    """
    manifests = []
    for root, dirs, files in os.walk(root_dir):
        if 'node_modules' in dirs:
            dirs.remove('node_modules')
        if '.next' in dirs:
            dirs.remove('.next')
        if '.kilo' in dirs:
            dirs.remove('.kilo')
        if '.rokct' in dirs:
            dirs.remove('.rokct')
        if 'manifest.json' in files and 'dart' not in root:
            flavor = os.path.basename(os.path.normpath(root))
            if flavor in FLAVOR_DIRS:
                manifests.append((os.path.join(root, 'manifest.json'), flavor))
    return manifests

def parse_flavor_manifests(flavor_manifest_paths):
    """Parses frappe/nextjs SDK-half manifests into their own table.

    Deliberately kept separate from parse_manifests()'s registry/sdk_data:
    flavor halves must not perturb the dart install registry or the dart
    audit (a module's dart and nextjs manifests can even share the same
    "name", e.g. polaris_sdk). Keys are "<name> (<flavor>)" so labels stay
    unique across flavors and never collide with a dart SDK name.
    """
    flavor_data = {}
    for path, flavor in flavor_manifest_paths:
        try:
            with open(path, 'r', encoding='utf-8-sig') as f:
                data = json.load(f)
            sdk_name = data.get('name')
            if not sdk_name:
                continue
            label = f"{sdk_name} ({flavor})"
            flavor_data[label] = {
                'manifest_path': path,
                'root_dir': Path(path).parent.parent,
                'flavor_dir': Path(path).parent,
                'flavor': flavor,
            }
        except Exception as e:
            print(f"[!] Error parsing {path}: {e}")
    return flavor_data

def install_froms(manifest_data):
    """Every install `from` path in a manifest (top-level plus app_type flavor blocks)."""
    froms = []

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == 'from' and isinstance(v, str):
                    froms.append(v.rstrip('/'))
                else:
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(manifest_data)
    return froms


def uncovered_template_files(manifest_data, rel_paths):
    """Template files (paths relative to the SDK half) that no install entry copies.
    A file nothing installs never reaches the app (missing entries broke sticks-web).
    Also used by house rules (scripts/house_rules/check.py) on a PR's new files."""
    froms = install_froms(manifest_data)
    return [p for p in rel_paths
            if p.startswith('templates/') and not any(p == f or p.startswith(f + '/') for f in froms)]


def validate_flavor_manifest(label, flavor_dir, manifest_path, logger):
    """Minimal structure rules for a frappe/nextjs SDK half.

    Deliberately proportional — the dart census rules (validate_structure)
    are dart-only. Here: the manifest must parse, and every install entry's
    declared `from` path (top-level installs plus app_type flavor blocks)
    must exist inside the SDK half.
    """
    try:
        with open(manifest_path, 'r', encoding='utf-8-sig') as f:
            data = json.load(f)
    except Exception as e:
        logger.log(f"[{str(flavor_dir).replace(chr(92), '/')}] "
                   f"Manifest does not parse: {e}", "ERROR", label)
        return False

    install_blocks = [data.get('installs', [])]
    for flavor_block in (data.get('app_type') or {}).values():
        if isinstance(flavor_block, dict):
            install_blocks.append(flavor_block.get('installs', []))

    valid = True
    for installs in install_blocks:
        for install in installs:
            if not isinstance(install, dict):
                continue
            from_path = install.get('from')
            if from_path and not (flavor_dir / from_path).exists():
                logger.log(
                    f"[{str(flavor_dir).replace(chr(92), '/')}] Manifest "
                    f"declares install from '{from_path}' but that path does "
                    f"not exist in the SDK half.", "ERROR", label)
                valid = False
    tdir = flavor_dir / 'templates'
    if tdir.is_dir():
        rels = [str(f.relative_to(flavor_dir)).replace(chr(92), '/') for f in tdir.rglob('*') if f.is_file()]
        for rel in uncovered_template_files(data, rels):
            logger.log(f"[{str(flavor_dir).replace(chr(92), '/')}] Template file '{rel}' has no "
                       f"install entry, so it never reaches the app.", "ERROR", label)
            valid = False
    return valid

def parse_manifests(manifest_paths):
    registry = {} 
    sdk_data = {} 
    
    for path in manifest_paths:
        try:
            with open(path, 'r', encoding='utf-8-sig') as f:
                data = json.load(f)
                sdk_name = data.get('name')
                if not sdk_name:
                    continue
                
                sdk_root = Path(path).parent.parent
                dart_dir = Path(path).parent
                sdk_data[sdk_name] = {
                    'manifest_path': path,
                    'root_dir': sdk_root,
                    'dart_dir': dart_dir,
                    # Whatever this SDK's own manifest declares under
                    # "app_type" - not every SDK has every role, so the
                    # structure check must only look for folders this SDK
                    # actually claims (e.g. booking_sdk only ever declares
                    # 'customer', revenue_sdk only 'manager').
                    'personas': list((data.get('app_type') or {}).keys()),
                    # infrastructure/database is only expected when the SDK
                    # actually declares tables via the manifest's "database"
                    # key (optional per SDK_ECOSYSTEM.md).
                    'declares_database': 'database' in data
                }
                
                # Top-level installs are flavor-independent; `app_type.<flavor>`
                # blocks install only into an app whose .rokct/config/app_type
                # matches. Both land real files in the host shell, so both must
                # register here - otherwise a route declared inside an app_type
                # block is reported as an invalid ${package} import.
                install_blocks = [data.get('installs', [])]
                for flavor_block in (data.get('app_type') or {}).values():
                    if isinstance(flavor_block, dict):
                        install_blocks.append(flavor_block.get('installs', []))

                for installs in install_blocks:
                    for install in installs:
                        to_path = install.get('to')
                        if to_path:
                            norm_to = to_path.replace('lib/', '', 1) if to_path.startswith('lib/') else to_path
                            registry[norm_to] = sdk_name
        except Exception as e:
            print(f"[!] Error parsing {path}: {e}")
            
    return registry, sdk_data

def has_files(path):
    """Checks if a directory exists and contains at least one file recursively."""
    if not path.is_dir():
        return False
    for root, _, files in os.walk(path):
        if files:
            return True
    return False

def validate_structure(sdk_name, dart_dir, logger, personas=None,
                       declares_database=False):
    # Determine the base path for structure checks
    # Check for lib/src first, then fallback to dart_dir
    base_path = dart_dir / 'lib' / 'src'
    if not base_path.is_dir():
        base_path = dart_dir

    # common/ (SDKs wrapped for forward-prep refork) and persona folders
    # (driver/, manager/, ...) are siblings under base_path, not parent/child -
    # nesting a role folder inside common/ buries role-only code inside the
    # "shared" directory instead of actually separating it from common. Only
    # whatever this SDK's own manifest declares under "app_type" counts as a
    # persona (see parse_manifests) - not a fixed universal list. A
    # non-marketplace SDK was never going to have a customer/ folder, and
    # requiring one there was the bug.
    common_dir = base_path / 'common'
    found_personas = [p for p in (personas or []) if (base_path / p).is_dir()]

    paths_to_validate = []
    if common_dir.is_dir():
        paths_to_validate.append(common_dir)
    paths_to_validate += [base_path / p for p in found_personas]
    if not paths_to_validate:
        paths_to_validate = [base_path]
    
    sdk_valid = True
    # A split SDK (common/ + one or more persona siblings, e.g. zones_sdk's
    # common/ + driver/) is a deliberate division of one structure across
    # multiple directories - common/ holding contracts+DI, a persona folder
    # holding the concrete implementation. Neither half is a complete SDK on
    # its own by design, so requiring every mandatory folder in EACH path
    # independently reports the split itself as a pile of errors. For a
    # split SDK, a requirement is satisfied if ANY scanned path has it;
    # missing entirely only if NONE of them do. A non-split SDK (a single
    # path, common/ absent or no personas declared) keeps the original
    # per-path behavior - there's only one path anyway.
    combined = len(paths_to_validate) > 1
    combined_label = ' + '.join(str(p).replace('\\', '/') for p in paths_to_validate)

    def report(rel_label, msg, level="ERROR"):
        label = combined_label if combined else path_str
        logger.log(f"[{label}] {msg}", level, sdk_name)
        if level == "ERROR":
            nonlocal sdk_valid
            sdk_valid = False

    for path in paths_to_validate:
        path_str = str(path).replace('\\', '/')
        logger.log(f"Checking structure at: {path_str}")

    def any_path_has(rel_path):
        return any(has_files(p / rel_path) for p in paths_to_validate)

    def any_path_is_dir(rel_path):
        return any((p / rel_path).is_dir() for p in paths_to_validate)

    # 1. Application (18/25 SDKs — common, not universal, so absence is a
    # WARNING). Where it exists it must be feature-sliced: subfolders per
    # feature, no bare pile of files.
    if any_path_is_dir('application'):
        subdirs_by_path = {
            p: [d for d in os.listdir(p / 'application') if (p / 'application' / d).is_dir()]
            for p in paths_to_validate if (p / 'application').is_dir()
        }
        if not any(subdirs_by_path.values()):
            report('application', "'application' must contain subfolders for different features.")
        else:
            for p, subdirs in subdirs_by_path.items():
                for sd in subdirs:
                    if not has_files(p / 'application' / sd):
                        logger.log(f"[{str(p).replace(chr(92), '/')}] 'application/{sd}' is empty. Expected files inside.", "WARNING", sdk_name)
    else:
        report('application', "Missing 'application' directory.", "WARNING")

    # 2. Infrastructure Models Slicing. Only a minority of SDKs (6/25) keep
    # API models under infrastructure/models, so the directory itself is not
    # required — but wherever it exists the canonical slices are data/ and
    # response/ (every conforming SDK has exactly those; request/ is not part
    # of the canonical slicing under infrastructure/models).
    if any_path_is_dir('infrastructure/models'):
        slices = ['data', 'response']
        for s in slices:
            if not any_path_has(f'infrastructure/models/{s}'):
                report(f'infrastructure/models/{s}', f"Missing or empty model slice: 'infrastructure/models/{s}'")
        for p in paths_to_validate:
            inf_models_dir = p / 'infrastructure' / 'models'
            if inf_models_dir.is_dir():
                for item in os.listdir(inf_models_dir):
                    if os.path.isfile(inf_models_dir / item):
                        logger.log(f"[{str(p).replace(chr(92), '/')}] File {item} found directly in 'infrastructure/models'. Files must be in data/response slices.", "WARNING", sdk_name)

    # 3. Repository folder naming: the fleet standard is the plural
    # 'infrastructure/repositories' (16/25 SDKs; zero conforming SDKs use the
    # singular). A singular 'infrastructure/repository' is a naming error so
    # the spelling stays uniform.
    if any_path_is_dir('infrastructure/repository'):
        report('infrastructure/repository',
               "'infrastructure/repository' found — fleet standard is the plural "
               "'infrastructure/repositories'. Rename the folder.")

    # 4. Required / expected folders with files, per the fleet census:
    #    - di (24/25) is near-universal -> ERROR when missing.
    #    - infrastructure/database is required exactly when this SDK's
    #      manifest declares the 'database' key -> ERROR then, not expected
    #      otherwise (only 2/25 SDKs declare it, and both have the folder).
    #    - infrastructure/repositories (16/25) and domain/interface (13/25)
    #      are common-but-not-universal -> WARNING when missing.
    #    (infrastructure/services (9/25) and utils (5/25) are minority
    #    patterns and no longer expected at all.)
    if not any_path_has('di'):
        report('di', "Dependency Injection configuration missing (Expected at di)")
    if declares_database and not any_path_has('infrastructure/database'):
        report('infrastructure/database',
               "Manifest declares the 'database' key but database definitions "
               "are missing (Expected at infrastructure/database)")
    expected = {
        'infrastructure/repositories': 'Repository implementations missing',
        'domain/interface': 'Domain interfaces missing',
    }
    for rel_path, msg in expected.items():
        if not any_path_has(rel_path):
            report(rel_path, f"{msg} (Expected at {rel_path})", "WARNING")

    return sdk_valid

# The one sanctioned cross-SDK dependency: base_sdk is the shared kernel that
# every SDK depends on by convention (it replaced core_sdk in the 2026-07
# refork). Do NOT add entries here without an explicit human decision —
# feature SDKs must stay decoupled from each other (consumer-owned
# interfaces + host-app adapters).
CROSS_SDK_IMPORT_ALLOWLIST = {"base_sdk"}

# Matches a real (non-commented) Dart import of another package, anchored to
# the start of the line so commented-out example adapters in di/ files are
# not flagged.
CROSS_SDK_IMPORT_RE = re.compile(r"^\s*(?:import|export)\s+['\"]package:([A-Za-z0-9_]+)/")


def validate_cross_sdk_imports(sdk_name, dart_dir, sdk_data, logger):
    """Flags direct imports of another feature SDK's package.

    Scans the SDK's own package source (lib/). templates/ is intentionally
    not scanned: template files are copied INTO the host app at install time,
    and the host app is exactly where composing multiple installed SDKs is
    legitimate.
    """
    lib_dir = Path(dart_dir) / 'lib'
    if not lib_dir.is_dir():
        return True

    sdk_valid = True
    for root, _, files in os.walk(lib_dir):
        for fname in files:
            if not fname.endswith('.dart'):
                continue
            fpath = Path(root) / fname
            try:
                with open(fpath, 'r', encoding='utf-8-sig', errors='replace') as f:
                    for lineno, line in enumerate(f, 1):
                        match = CROSS_SDK_IMPORT_RE.match(line)
                        if not match:
                            continue
                        imported_sdk = match.group(1)
                        if imported_sdk == sdk_name:
                            continue
                        if imported_sdk in CROSS_SDK_IMPORT_ALLOWLIST:
                            continue
                        if imported_sdk not in sdk_data:
                            # Not a discovered local SDK. In per-repo (CI)
                            # mode a sibling repo's SDK also lands here, so a
                            # package that looks like one of ours by naming
                            # convention gets a heuristic WARNING instead of
                            # being silently treated as third-party.
                            if imported_sdk.endswith('_sdk'):
                                rel_file = os.path.relpath(fpath, dart_dir).replace('\\', '/')
                                logger.log(
                                    f"{sdk_name} imports {imported_sdk} at {rel_file}:{lineno} "
                                    f"— possible cross-repo SDK import — run full-workspace "
                                    f"mode to verify.",
                                    "WARNING",
                                    sdk_name,
                                )
                            continue  # third-party package, not one of ours
                        rel_file = os.path.relpath(fpath, dart_dir).replace('\\', '/')
                        logger.log(
                            f"Cross-feature SDK import: {sdk_name} imports {imported_sdk} "
                            f"directly at {rel_file}:{lineno} — consumer should define its own "
                            f"interface and receive an implementation via DI, not import the "
                            f"producer SDK's package.",
                            "ERROR",
                            sdk_name,
                        )
                        sdk_valid = False
            except Exception as e:
                logger.log(
                    f"Error scanning {fpath} for cross-SDK imports: {e}",
                    "ERROR",
                    sdk_name,
                )
                sdk_valid = False
    return sdk_valid



# ---------------------------------------------------------------------------
# Gateway cmd check: Dart cmds must resolve in the SAME SDK's frappe half.
#
# Every Dart SDK call POSTs {cmd, payload} to
# /api/v1/method/rokct.platform.api; the gateway resolves `cmd` against the
# whitelisted_methods the composed frappe halves register. A cmd string used
# in an SDK's dart half therefore has to be whitelisted by that same
# module's frappe half (<module>/frappe/manifest.json), or by a frappe SDK
# the half declares under app_type.<role>.dependencies (entries there that
# are not frappe SDK names are pip requirements and are ignored).
# A whitelisted key matches a cmd when it equals the cmd verbatim (e.g.
# `control:track_event`) or equals `{app_name}.<cmd>`.
# ---------------------------------------------------------------------------

# A literal that reads as a gateway cmd: control:<name>, or an optionally
# role-prefixed dotted api path (api.module.func, tenant.api.func, ...).
CMD_LITERAL_RE = re.compile(
    r"^(?:control:[a-z0-9_]+(?:\.[a-z0-9_]+)*"
    r"|(?:tenant\.|control\.)?api(?:\.[a-z0-9_]+)+)$")
DART_STRING_RE = re.compile(r"'([^'\\\n]*)'|\"([^\"\\\n]*)\"")
DART_CONST_RE = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=\s*['\"]([^'\"\n]*)['\"]")
DART_INTERP_RE = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?")
APP_NAME_PREFIX = '{app_name}.'


def extract_dart_cmds(text):
    """Returns the set of gateway cmd strings a Dart source uses.

    Plain literals that look like cmds are taken as-is. Interpolated
    literals (`'$_cmd.get_x'`) are expanded when every interpolated name is
    a string constant declared in the same file; a constant that only ever
    serves as such a prefix (e.g. `_cmd = 'api.blog'`) is not a cmd itself.
    Comments are stripped first so doc references are not counted.
    """
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"(?m)(^|[^:'\"])//.*$", r"\1", text)
    consts = {}
    for name, value in DART_CONST_RE.findall(text):
        if '$' not in value:
            consts.setdefault(name, value)
    prefixes = {v for n, v in consts.items()
                if re.search(r"\$\{?" + re.escape(n) + r"\b\}?\.", text)}
    cmds = set()
    for m in DART_STRING_RE.finditer(text):
        lit = m.group(1) if m.group(1) is not None else m.group(2)
        if '$' in lit:
            names = DART_INTERP_RE.findall(lit)
            if not names or any(n not in consts for n in names):
                continue
            lit = DART_INTERP_RE.sub(lambda x: consts[x.group(1)], lit)
        elif lit in prefixes:
            continue
        if CMD_LITERAL_RE.match(lit):
            cmds.add(lit)
    return cmds


def collect_sdk_cmds(dart_dir):
    """{cmd: first 'rel/path.dart'} over the dart half's lib/ and templates/."""
    found = {}
    for sub in ('lib', 'templates'):
        base = Path(dart_dir) / sub
        if not base.is_dir():
            continue
        for root, dirs, files in os.walk(base):
            dirs.sort()
            for fname in sorted(files):
                if not fname.endswith('.dart'):
                    continue
                fpath = Path(root) / fname
                try:
                    text = fpath.read_text(encoding='utf-8-sig', errors='replace')
                except OSError:
                    continue
                rel = os.path.relpath(fpath, dart_dir).replace('\\', '/')
                for cmd in extract_dart_cmds(text):
                    found.setdefault(cmd, rel)
    return found


def _collect_whitelisted(node, out):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == 'whitelisted_methods' and isinstance(v, dict):
                out.update(v.keys())
            else:
                _collect_whitelisted(v, out)
    elif isinstance(node, list):
        for v in node:
            _collect_whitelisted(v, out)


def load_frappe_whitelist(manifest_path):
    """Returns (whitelisted keys, declared dependency names) of a frappe half."""
    with open(manifest_path, 'r', encoding='utf-8-sig') as f:
        data = json.load(f)
    keys = set()
    _collect_whitelisted(data, keys)
    deps = set()
    blocks = [data] + [b for b in (data.get('app_type') or {}).values()
                       if isinstance(b, dict)]
    for block in blocks:
        for dep in block.get('dependencies') or []:
            if isinstance(dep, str):
                deps.add(dep)
    return keys, deps


def cmd_is_whitelisted(cmd, keys):
    return cmd in keys or (APP_NAME_PREFIX + cmd) in keys


def validate_gateway_cmds(sdk_name, info, frappe_by_root, frappe_by_name, logger,
                          unresolved=None):
    """Checks every Dart cmd of one SDK against its own frappe half (+deps).

    Returns the number of unresolved cmds, or None when the SDK has no
    frappe half in this workspace (nothing to check against). When
    `unresolved` is a list, each unresolved cmd is appended to it as
    {'cmd': ..., 'file': first 'rel/path.dart'}.
    """
    root = Path(info['root_dir']).resolve()
    manifest = frappe_by_root.get(root)
    if manifest is None:
        return None
    keys, deps = load_frappe_whitelist(manifest)
    for dep in sorted(deps):
        dep_manifest = frappe_by_name.get(dep)
        if dep_manifest and dep_manifest != manifest:
            keys |= load_frappe_whitelist(dep_manifest)[0]
    missing = 0
    for cmd, rel in sorted(collect_sdk_cmds(info['dart_dir']).items()):
        if cmd_is_whitelisted(cmd, keys):
            continue
        missing += 1
        if unresolved is not None:
            unresolved.append({'cmd': cmd, 'file': rel})
        logger.log(
            f"Gateway cmd '{cmd}' (first used at {rel}) is not whitelisted by "
            f"this SDK's frappe half ({os.path.relpath(manifest, root.parent).replace(chr(92), '/')})"
            f"{' or its declared deps' if deps & frappe_by_name.keys() else ''}.",
            "WARNING", sdk_name)
    return missing


# ---------------------------------------------------------------------------
# Raw Frappe path check (report-only). SDK code must reach Frappe through the
# gateway (rokct.platform.api), not by calling /api/method/... or
# /api/resource/... directly. A line may opt out with a comment containing
# "bypasses gateway: <reason>" (e.g. multipart upload, login before session).
# ---------------------------------------------------------------------------

RAW_PATH_RE = re.compile(r"/api/(?:v1/)?method/|/api/resource\b")
GATEWAY_PATH_RE = re.compile(r"/api/(?:v1/)?method/rokct\.platform\.api\b")
BYPASS_ALLOW_RE = re.compile(r"(?://|/\*|#)[^\n]*bypasses gateway:\s*\S")
RAW_PATH_EXTS = ('.dart', '.ts', '.tsx', '.js', '.jsx', '.mjs')
SKIP_DIRS = {'node_modules', '.next', 'build', '.dart_tool', 'test', 'tests',
             '__tests__', 'example', 'examples', 'generated'}
GENERATED_SUFFIXES = ('.g.dart', '.freezed.dart', '.gr.dart', '.config.dart',
                      '.mocks.dart', '.d.ts')


def find_raw_paths(text):
    """Returns [(line_no, line)] of lines that call Frappe directly.

    Comment-only lines, lines whose only /api/... match is the gateway path itself, and lines
    carrying a `bypasses gateway: <reason>` comment, are not reported.
    """
    hits = []
    for no, line in enumerate(text.splitlines(), 1):
        if re.match(r"\s*(?://|/\*|\*|#)", line):
            continue  # doc/comment prose, not a call
        stripped = GATEWAY_PATH_RE.sub('', line)
        if not RAW_PATH_RE.search(stripped):
            continue
        if BYPASS_ALLOW_RE.search(line):
            continue
        hits.append((no, line.strip()))
    return hits


# Hardcoded UI string check (report-only, dart). A `Text('Literal')` in lib/
# should be `Text(AppHelpers.getTranslation(TrKeys.x))`. Opt out per line with
# `// i18n-ignore: <reason>`. Literals with no letters left once
# interpolations are removed (e.g. Text('$count'), Text('')) are not UI copy.
UI_TEXT_RE = re.compile(
    r"\bText\(\s*(?:'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\")")
I18N_IGNORE_RE = re.compile(r"//\s*i18n-ignore:\s*\S")
_INTERP_STRIP_RE = re.compile(r"\$\{[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*")


def find_hardcoded_ui_strings(text):
    """Returns [(line_no, literal)] of Text('...') literals not using TrKeys."""
    hits = []
    for no, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith('//') or I18N_IGNORE_RE.search(line):
            continue
        for m in UI_TEXT_RE.finditer(line):
            lit = m.group(1) if m.group(1) is not None else m.group(2)
            if not re.search(r"[A-Za-z]", _INTERP_STRIP_RE.sub('', lit)):
                continue
            hits.append((no, lit))
    return hits


def _iter_source_files(base, exts):
    base = Path(base)
    if not base.is_dir():
        return
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS
                         and not d.startswith('.'))
        for fname in sorted(files):
            if not fname.endswith(exts) or fname.endswith(GENERATED_SUFFIXES):
                continue
            if re.search(r"(_test|\.test|\.spec)\.[a-z]+$", fname):
                continue
            yield Path(root) / fname


def _scan_counts(base, rel_to, exts, finder):
    counts = {}
    for fpath in _iter_source_files(base, exts):
        try:
            text = fpath.read_text(encoding='utf-8-sig', errors='replace')
        except OSError:
            continue
        n = len(finder(text))
        if n:
            counts[os.path.relpath(fpath, rel_to).replace('\\', '/')] = n
    return counts


def collect_raw_paths(src_dir, rel_to=None):
    """{rel file: count} of raw Frappe paths under one SDK half's source."""
    return _scan_counts(src_dir, rel_to or src_dir, RAW_PATH_EXTS,
                        find_raw_paths)


def collect_hardcoded_ui_strings(dart_dir, rel_to=None):
    """{rel file: count} of hardcoded Text literals under a dart half's lib/."""
    return _scan_counts(Path(dart_dir) / 'lib', rel_to or dart_dir,
                        ('.dart',), find_hardcoded_ui_strings)


# Icon set check (report-only, dart + nextjs). The fleet's one icon set is
# Remixicon: `Remix.*` from package:remixicon in dart, `@remixicon/react`
# (RiXxxLine) on the web. Material/Cupertino `Icons.*` and other icon
# packages are flagged. Opt out per line with `// icon-exception: <reason>`.
DART_ICON_RE = re.compile(r"\b(?:Cupertino)?Icons\.[a-z_]\w*")
OTHER_ICON_PKG_RE = re.compile(
    r"""(?:import\s+['"]package:|from\s+['"]|require\(\s*['"])"""
    r"(font_awesome_flutter|flutter_remix|lucide_icons|heroicons|iconsax"
    r"|phosphor_flutter|lucide-react|react-icons|@radix-ui/react-icons"
    r"|@heroicons/|@fortawesome/|@mui/icons-material|@tabler/icons-react"
    r"|react-feather|@phosphor-icons/)")
ICON_EXCEPTION_RE = re.compile(r"(?://|/\*|#)[^\n]*icon-exception:\s*\S")


def find_non_remix_icons(text):
    """Returns [(line_no, match)] of icons from a set other than Remixicon."""
    hits = []
    for no, line in enumerate(text.splitlines(), 1):
        if re.match(r"\s*(?://|/\*|\*)", line) or ICON_EXCEPTION_RE.search(line):
            continue
        for m in OTHER_ICON_PKG_RE.finditer(line):
            hits.append((no, m.group(1)))
        for m in DART_ICON_RE.finditer(line):
            hits.append((no, m.group(0)))
    return hits


# Loading UI: shimmers only, never spinners (Ray). Blocking on a PR's added lines through
# house rules (scripts/house_rules/check.py, rule no-spinners), which uses this pattern.
SPINNER_RE = re.compile(
    r"\b(?:CircularProgressIndicator|LinearProgressIndicator|RefreshProgressIndicator|"
    r"CupertinoActivityIndicator|SpinKit\w+|LoadingAnimationWidget|Spinner)\b"
    r"|\banimate-spin\b|\bfa-spin\b|\bspinner-(?:border|grow)\b"
    r"|<(?:Loader\w*|RiLoader\w*|LoadingSpinner)\b|\bri-loader\w*|\bLoader(?:2|Circle|Pinwheel)\b"
    r"|@(?:-webkit-)?keyframes\s+[\w-]*spin\w*|\banimation(?:-name)?:\s*[\w-]*spin\b")
# Where a loading spinner can be written: app code, web pages, their styles and plain HTML.
SPINNER_EXTS = (".dart", ".tsx", ".jsx", ".vue", ".svelte", ".html", ".css", ".scss", ".less")


def collect_non_remix_icons(base, rel_to=None, subdirs=None):
    """{rel file: count} of non-Remixicon icons under one SDK half."""
    base = Path(base)
    counts = {}
    for sub in (subdirs or ['.']):
        counts.update(_scan_counts(base / sub, rel_to or base, RAW_PATH_EXTS,
                                   find_non_remix_icons))
    return counts


def _log_counts(title, counts, logger, sdk_name):
    if not counts:
        return 0
    total = sum(counts.values())
    logger.log(f"{title}: {total} in {len(counts)} file(s).", "WARNING",
               sdk_name)
    for rel in sorted(counts):
        logger.log(f"  {rel}: {counts[rel]}", "WARNING", sdk_name)
    return total


def extract_imports(manifest_data):
    """Collects package: imports from the manifest's structured fields.

    Walks the parsed JSON instead of regex-scanning the raw text, skipping
    every `_comment*` key — those fields are the ecosystem's prose
    documentation and routinely mention package paths that are not imports.
    Real imports only live in structured fields (routes/app_routes/
    database/boot_hooks/embedded_widgets/app_type flavor blocks/...) as an
    "import" string or an "imports" list of Dart import statements; walking
    all non-comment string values covers every such shape.
    """
    found = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key.startswith('_comment'):
                    continue
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str):
            found.extend(re.findall(r"package:([^'\"]+)", node))

    walk(manifest_data)
    return found

# ${package}/ paths generated into the host app shell by the composer itself
# (see protocol core/utils/flutter/sdk_installer_base.py, ROUTER_FILE): no
# SDK manifest "installs" these, yet importing them is valid because the
# composer guarantees they exist in every composed app. Paths are relative
# to lib/ (same normalization as the install registry).
COMPOSER_GENERATED_PATHS = {
    'presentation/routes/app_router.dart',
}

def validate_import(import_path, registry, sdk_data):
    if import_path.startswith('${package}/'):
        rel_path = import_path[len('${package}/'):]
        if rel_path in COMPOSER_GENERATED_PATHS:
            return True, None
        for to_path, provider in registry.items():
            if rel_path.startswith(to_path):
                return True, None
        return False, f"No SDK installs a file to {rel_path}"

    if '/' in import_path:
        parts = import_path.split('/', 1)
        pkg_name = parts[0]
        internal_path = parts[1]
        
        if pkg_name in sdk_data:
            filename = os.path.basename(internal_path)
            dart_dir = sdk_data[pkg_name]['dart_dir']
            
            found = False
            for root, _, files in os.walk(dart_dir):
                if filename in files:
                    found = True
                    break
            
            if found:
                return True, None
            return False, f"File {filename} not found in {pkg_name} SDK"
        else:
            return False, f"Package {pkg_name} not found in SDK registry"
    
    pkg_name = import_path.split('/')[0] if '/' in import_path else import_path
    if pkg_name in sdk_data:
        return True, None
        
    return False, f"Unknown package {import_path}"

def load_consumers_map(root_dir, override_path, logger):
    """sdk_name -> [consuming shell repos], from the protocol's reverse index.

    The Rokct Protocol repo commits sdk_consumers.json (generated by its
    tools/gen_sdk_consumers.py) mapping every SDK to the app shells that
    compose it. When that map is reachable — either via --consumers-map or at
    the default <workspace>/The-Rokct-Protocol/sdk_consumers.json — each
    validated SDK gets an informational line naming its consumers. Purely
    advisory: a missing or unreadable map is silently skipped so this can
    never introduce a new failure mode.
    """
    path = override_path or os.path.join(
        root_dir, "The-Rokct-Protocol", "sdk_consumers.json"
    )
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            data = json.load(f)
        consumers_map = {
            sdk: info.get('consumers', [])
            for sdk, info in (data.get('sdks') or {}).items()
        }
    except Exception:
        return {}
    if consumers_map:
        logger.log(f"Loaded SDK consumers map from {path} ({len(consumers_map)} SDKs).")
    return consumers_map


# --- Tablet planes (Ray, 2026-11-27: "rule just got forgotten") -------------
# Fleet rule: on a tablet every routed screen shows as planes (list | detail),
# never one stretched column. A routed screen (an auto_route @RoutePage class)
# passes when it, or a widget it builds (followed up to 5 levels through the
# classes of every SDK in this run), uses base_sdk's plane mechanism. A screen
# that is full-screen by design (sign-in, kids mode, lock, player) says so with
# a `// planes: single <reason>` comment directly above its @RoutePage.
PLANE_TOKEN_RE = re.compile(
    r"\b(PlaneHost|PlanePage|PlaneSpan|planeCountFor|\w+Plane(?:Flow|Host)s?)\b")
PLANE_OPT_OUT_RE = re.compile(r"//\s*planes:\s*single\b")
ROUTE_PAGE_RE = re.compile(r"@RoutePage\b")
DART_CLASS_RE = re.compile(r"^(?:abstract\s+|final\s+|base\s+)*class\s+(\w+)", re.M)
DART_CTOR_RE = re.compile(r"\b(_?[A-Z]\w*)\s*[(<.]")


def _dart_classes(text):
    ms = list(DART_CLASS_RE.finditer(text))
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        yield m.group(1), m.start(), text[m.start():end]


def _dart_sources(dart_dir):
    for sub in ('lib', 'templates'):
        base = Path(dart_dir) / sub
        if not base.is_dir():
            continue
        for p in sorted(base.rglob('*.dart')):
            if p.name.endswith(('.g.dart', '.gr.dart', '.freezed.dart')):
                continue
            yield p


WIDGET_CLASS_RE = re.compile(
    r"^[^{]*\b(?:extends|with)\s+[\w<>, ]*(?:Widget|State<|ConsumerState<)")
DART_COMMENT_RE = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)


def _lead_block(head):
    """The annotations and comments directly above a class declaration."""
    out = []
    for ln in reversed(head.splitlines()):
        st = ln.strip()
        if st == '' or st.startswith(('//', '@', '*', '/*')):
            out.append(st)
            continue
        break
    return '\n'.join(out)


def index_dart_classes(dart_dirs):
    """Widget class name -> body text (comments stripped) across every SDK
    in the run. Only widgets and their State classes are followed, so a
    store or another route cannot lend a screen its planes."""
    bodies = {}
    for d in dart_dirs:
        for p in _dart_sources(d):
            try:
                text = p.read_text(encoding='utf-8', errors='ignore')
            except OSError:
                continue
            code = DART_COMMENT_RE.sub('', text)
            for name, _, body in _dart_classes(code):
                if WIDGET_CLASS_RE.search(body):
                    bodies.setdefault(name, body)
    return bodies


def find_single_plane_routes(dart_dir, bodies, depth=5):
    """[(rel_path, line, class)] for routed screens that never reach a plane."""
    found = []
    for p in _dart_sources(dart_dir):
        try:
            text = p.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        if '@RoutePage' not in text:
            continue
        routed = set()
        for name, start, _ in _dart_classes(text):
            if ROUTE_PAGE_RE.search(_lead_block(text[:start])):
                routed.add(name)
        for name, start, body in _dart_classes(text):
            # The annotation block between the previous declaration and this class.
            head = text[:start]
            lead = _lead_block(head)
            if not ROUTE_PAGE_RE.search(lead) or PLANE_OPT_OUT_RE.search(lead):
                continue
            body = DART_COMMENT_RE.sub('', body)
            seen, todo, ok = {name} | routed, [(body, 0)], False
            while todo:
                b, d = todo.pop()
                if PLANE_TOKEN_RE.search(b):
                    ok = True
                    break
                if d >= depth:
                    continue
                for c in set(DART_CTOR_RE.findall(b)):
                    if c in bodies and c not in seen:
                        seen.add(c)
                        todo.append((bodies[c], d + 1))
            if not ok:
                found.append((str(p.relative_to(dart_dir)).replace('\\', '/'),
                              head.count('\n') + 1, name))
    return found


def validate_tablet_planes(sdk_name, dart_dir, bodies, logger):
    bad = find_single_plane_routes(dart_dir, bodies)
    for rel, line, name in bad:
        logger.log(
            f"Tablet planes: screen {name} ({rel}:{line}) shows as one stretched "
            f"column on a tablet. Build it on PlaneHost/PlanePage (list | detail), "
            f"or mark it `// planes: single <reason>` above @RoutePage if it is "
            f"full-screen by design.", "ERROR", sdk_name)
    return not bad


def parse_args():
    parser = argparse.ArgumentParser(
        description="Audit every SDK in the workspace: structure, manifest "
        "imports, and cross-feature SDK imports."
    )
    parser.add_argument(
        "--consumers-map",
        default=None,
        help="Path to the protocol's sdk_consumers.json reverse index. "
        "Defaults to <workspace>/The-Rokct-Protocol/sdk_consumers.json when "
        "present; missing map = the consumer lines are simply skipped.",
    )
    parser.add_argument(
        "--compliance",
        action="store_true",
        help="Also run the architectural compliance scanner for each SDK "
        "(slow; skipped by default).",
    )
    parser.add_argument(
        "--root",
        default=None,
        help="Workspace root to scan. Defaults to $GITHUB_WORKSPACE in CI "
        "(a single-repo checkout - the per-repo/CI mode), or this script's "
        "own repo-sibling workspace root locally (scripts/ -> "
        "shared-workflows/ -> the folder holding every sibling repo - the "
        "full multi-repo scan mode). Override explicitly if neither fits.",
    )
    parser.add_argument(
        "--cmd-report",
        default=None,
        help="Write the gateway cmd check results as JSON to this path: "
        "{sdk_name: [{cmd, file}]} for every SDK that was checked (an empty "
        "list = fully resolved). Report-only; never changes the exit status.",
    )
    parser.add_argument(
        "--raw-path-report",
        default=None,
        help="Write the raw Frappe path check as JSON to this path: "
        "{sdk_label: {file: count}} for dart and nextjs halves that call "
        "/api/method or /api/resource directly. Report-only.",
    )
    parser.add_argument(
        "--ui-string-report",
        default=None,
        help="Write the hardcoded UI string check as JSON to this path: "
        "{sdk_name: {file: count}} of dart Text('literal') not routed "
        "through TrKeys. Report-only.",
    )
    parser.add_argument(
        "--icon-report",
        default=None,
        help="Write the icon set check as JSON to this path: "
        "{sdk_label: {file: count}} of icons not from Remixicon (dart "
        "Icons.*/CupertinoIcons.*, lucide-react and other icon packages). "
        "Report-only.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    if args.root:
        root_dir = args.root
    elif os.environ.get("GITHUB_WORKSPACE"):
        root_dir = os.environ["GITHUB_WORKSPACE"]
    else:
        root_dir = str(Path(__file__).resolve().parent.parent.parent)
    logger = SDKLogger()

    logger.log(f"Starting global SDK audit in {root_dir}...")
    if not args.compliance:
        logger.log("Compliance scan disabled (pass --compliance to enable).")
    
    manifest_paths = find_manifests(root_dir)
    flavor_manifest_paths = find_flavor_manifests(root_dir)
    if not manifest_paths and not flavor_manifest_paths:
        logger.log("No manifests found. Audit aborted.", "ERROR")
        return

    registry, sdk_data = parse_manifests(manifest_paths)
    logger.log(f"Loaded {len(sdk_data)} SDKs and {len(registry)} installation paths.")

    flavor_data = parse_flavor_manifests(flavor_manifest_paths)
    if flavor_data:
        logger.log(f"Discovered {len(flavor_data)} non-dart SDK flavor "
                   f"halves (frappe/nextjs).")

    consumers_map = load_consumers_map(root_dir, args.consumers_map, logger)

    overall_errors = 0
    plane_bodies = (index_dart_classes([i['dart_dir'] for i in sdk_data.values()])
                    if args.compliance else {})

    for sdk_name, info in sdk_data.items():
        logger.log(f"--- Auditing SDK: {sdk_name} ---")

        # 0. Consumers advisory (never failing): which app shells compose
        # this SDK, per the protocol's committed reverse index.
        consumers = consumers_map.get(sdk_name)
        if consumers:
            logger.log(
                f"{sdk_name} is composed into: {', '.join(consumers)} — a "
                f"breaking change must ship with fixes for these consumers "
                f"(backward-compatibility invariant, SDK_ECOSYSTEM.md)"
            )

        # 1. Structure Check
        if not validate_structure(sdk_name, info['dart_dir'], logger,
                                  info.get('personas'),
                                  info.get('declares_database', False)):
            overall_errors += 1

        # 2. Import Validation
        try:
            with open(info['manifest_path'], 'r', encoding='utf-8-sig') as f:
                content = json.load(f)

            imports = extract_imports(content)
            for imp in imports:
                # Extract just the path after 'package:'
                path_to_check = imp
                
                valid, msg = validate_import(path_to_check, registry, sdk_data)
                if not valid:
                    logger.log(f"Invalid Import [package:{imp}] - {msg}", "ERROR", sdk_name)
                    overall_errors += 1
        except Exception as e:
            logger.log(f"Error reading manifest for import check: {e}", "ERROR", sdk_name)
            overall_errors += 1

        # 3. Cross-feature SDK import check (consumer-owned interfaces + DI)
        if not validate_cross_sdk_imports(sdk_name, info['dart_dir'], sdk_data, logger):
            overall_errors += 1

        # 4. Architectural Compliance Scan (opt-in via --compliance)
        if args.compliance:
            if not run_compliance_scanner(sdk_name, info['dart_dir'], info['root_dir'], logger):
                overall_errors += 1
            if not validate_tablet_planes(sdk_name, info['dart_dir'],
                                          plane_bodies, logger):
                overall_errors += 1


    # Non-dart SDK flavor halves (frappe/nextjs), audited AFTER the whole
    # dart pass so dart findings and their ordering stay byte-identical.
    for label, info in flavor_data.items():
        logger.log(f"--- Auditing SDK flavor half: {label} ---")

        # 1. Minimal structure check (manifest parses, declared paths exist)
        if not validate_flavor_manifest(label, info['flavor_dir'],
                                        info['manifest_path'], logger):
            overall_errors += 1

        # 2. Architectural Compliance Scan (opt-in via --compliance).
        # Scans the half's src/ and tests/ where they exist; a half without
        # them (e.g. a templates-only nextjs half) is scanned whole, matching
        # how dart halves are scanned.
        if args.compliance:
            scan_dirs = [d for d in ('src', 'tests')
                         if (info['flavor_dir'] / d).is_dir()] or None
            if not run_compliance_scanner(label, info['flavor_dir'],
                                          info['root_dir'], logger,
                                          scan_dirs=scan_dirs):
                overall_errors += 1

    # Gateway cmd check (dart -> same SDK's frappe half). Runs after both
    # passes so the dart and flavor sections above stay byte-identical; SDKs
    # without a frappe half in this workspace are skipped. Warn-only: findings
    # never add to overall_errors, so they cannot fail a build.
    frappe_by_root = {Path(i['root_dir']).resolve(): i['manifest_path']
                      for i in flavor_data.values() if i['flavor'] == 'frappe'}
    frappe_by_name = {label[:-len(' (frappe)')]: i['manifest_path']
                      for label, i in flavor_data.items()
                      if i['flavor'] == 'frappe'}
    cmd_report = {}
    if frappe_by_root:
        logger.log("--- Gateway cmd check (dart cmds vs own frappe half) ---")
        for sdk_name, info in sdk_data.items():
            unresolved = []
            try:
                missing = validate_gateway_cmds(sdk_name, info, frappe_by_root,
                                                frappe_by_name, logger,
                                                unresolved)
            except Exception as e:
                logger.log(f"Error running gateway cmd check: {e}", "WARNING",
                           sdk_name)
                continue
            if missing is not None:
                cmd_report[sdk_name] = unresolved
            if missing:
                logger.log(f"{sdk_name}: {missing} unresolved gateway cmd(s).",
                           "WARNING", sdk_name)

    if args.cmd_report:
        try:
            with open(args.cmd_report, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(cmd_report, f, indent=2, sort_keys=True)
                f.write('\n')
        except OSError as e:
            logger.log(f"Could not write cmd report: {e}", "WARNING")

    # Raw Frappe path + hardcoded UI string checks. Report-only: findings
    # never add to overall_errors.
    raw_report, ui_report = {}, {}
    logger.log("--- Raw Frappe path check (bypassing the gateway) ---")
    for sdk_name, info in sdk_data.items():
        counts = collect_raw_paths(Path(info['dart_dir']) / 'lib',
                                   info['dart_dir'])
        if _log_counts("Raw Frappe path(s)", counts, logger, sdk_name):
            raw_report[sdk_name] = counts
    for label, info in flavor_data.items():
        if info['flavor'] != 'nextjs':
            continue
        counts = collect_raw_paths(info['flavor_dir'])
        if _log_counts("Raw Frappe path(s)", counts, logger, label):
            raw_report[label] = counts
    logger.log("--- Hardcoded UI string check (dart Text literals) ---")
    for sdk_name, info in sdk_data.items():
        counts = collect_hardcoded_ui_strings(info['dart_dir'])
        if _log_counts("Hardcoded UI string(s)", counts, logger, sdk_name):
            ui_report[sdk_name] = counts

    icon_report = {}
    logger.log("--- Icon set check (Remixicon only) ---")
    for sdk_name, info in sdk_data.items():
        counts = collect_non_remix_icons(info['dart_dir'],
                                         subdirs=['lib', 'templates'])
        if _log_counts("Non-Remixicon icon(s)", counts, logger, sdk_name):
            icon_report[sdk_name] = counts
    for label, info in flavor_data.items():
        if info['flavor'] != 'nextjs':
            continue
        counts = collect_non_remix_icons(info['flavor_dir'])
        if _log_counts("Non-Remixicon icon(s)", counts, logger, label):
            icon_report[label] = counts

    for path, report, what in ((args.raw_path_report, raw_report, 'raw path'),
                               (args.ui_string_report, ui_report, 'UI string'),
                               (args.icon_report, icon_report, 'icon')):
        if not path:
            continue
        try:
            with open(path, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(report, f, indent=2, sort_keys=True)
                f.write('\n')
        except OSError as e:
            logger.log(f"Could not write {what} report: {e}", "WARNING")

    logger.write_summaries(list(sdk_data.keys()) + list(flavor_data.keys()))

    if overall_errors == 0:
        logger.log("Global audit completed. No issues found!")
    else:
        logger.log(f"Global audit completed. Found {overall_errors} issues. Check sdk_errors.log for details.", "WARNING")

if __name__ == '__main__':
    main()
