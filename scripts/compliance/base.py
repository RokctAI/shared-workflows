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

import ast
import fnmatch
import re


# ── Shared helpers ───────────────────────────────────────────────────────────

# API paths where @frappe.whitelist functions are expected to live. Shared by
# layer_2 (type safety) and layer_12 (observability) — keep the single copy here.
KNOWN_API_PATHS = [
    "*/api/auth/*",
    "*/api/brain/*",
    "*/api/plan_builder/*",
    "*/api/setup/*",
    "*/betassist/api*",
]


def get_known_api_paths(filename):
    """Return the known API path globs, plus a dynamic glob for the file's
    top-level app directory (the scanner always runs from repo root, so the
    first non-'.' path segment IS the app/module name)."""
    paths = list(KNOWN_API_PATHS)
    normalized = filename.replace("\\", "/").lower()
    parts = [p for p in normalized.split("/") if p and p != "."]
    if parts:
        paths.append(f"*/{parts[0]}/*")
    return paths


def _matches_known_api_path_glob(filename):
    normalized = filename.replace("\\", "/").lower()
    return any(fnmatch.fnmatch(normalized, x) for x in get_known_api_paths(filename))


def is_frappe_whitelisted(node):
    """True if a FunctionDef carries a (frappe.)whitelist decorator."""
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name) and target.id == "whitelist":
            return True
        if isinstance(target, ast.Attribute) and target.attr == "whitelist":
            return True
    return False


# ── Pulsar gateway handlers ─────────────────────────────────────────────────
# Pulsar cmds are plain top-level functions in pulsar/cmds*.py (no decorator);
# the gateway serves them by `cmd` manifest key. DOC_EVENTS hooks live in
# pulsar/cmds.py and scheduled jobs in pulsar/jobs_ported.py.

_PULSAR_CMD_FILE_RE = re.compile(r"(^|/)pulsar/(cmds[\w]*|jobs_ported)\.py$")


def is_pulsar_cmd_file(filename):
    """True for files whose top-level functions Pulsar serves as gateway cmds or jobs."""
    return bool(_PULSAR_CMD_FILE_RE.search(filename.replace("\\", "/").lower()))


def is_pulsar_handler(node, filename):
    """True for a public top-level function in a Pulsar cmds/jobs file."""
    return (
        is_pulsar_cmd_file(filename)
        and isinstance(node, ast.FunctionDef)
        and node.col_offset == 0
        and not node.name.startswith("_")
    )


def is_api_handler(node, filename):
    """True if node is a gateway-exposed function: Frappe @whitelist or a Pulsar cmd."""
    return is_frappe_whitelisted(node) or is_pulsar_handler(node, filename)


def tag_pulsar_new_handler(func):
    """Mark findings a function-def checker adds for a Pulsar-only handler
    (not @whitelist) as `pulsar_new`: they come from the new Pulsar detection."""
    def wrapper(visitor, node):
        n = len(visitor.errors)
        func(visitor, node)
        if is_pulsar_handler(node, visitor.filename) and not is_frappe_whitelisted(node):
            for e in visitor.errors[n:]:
                e["pulsar_new"] = True
    wrapper.__name__ = func.__name__
    wrapper.__doc__ = func.__doc__
    return wrapper


def is_fx_call(node):
    """True for fx.<name>(...) and fx.db.<name>(...) calls (pulsar.sdk_fx_v16)."""
    f = getattr(node, "func", None)
    if not isinstance(f, ast.Attribute):
        return False
    v = f.value
    if isinstance(v, ast.Name) and v.id == "fx":
        return True
    return isinstance(v, ast.Attribute) and v.attr == "db" and isinstance(v.value, ast.Name) and v.value.id == "fx"


def tag_pulsar_new_call(func):
    """Mark findings a call checker adds for an fx.* call as `pulsar_new`."""
    def wrapper(visitor, node):
        n = len(visitor.errors)
        func(visitor, node)
        if is_fx_call(node):
            for e in visitor.errors[n:]:
                e["pulsar_new"] = True
    wrapper.__name__ = func.__name__
    wrapper.__doc__ = func.__doc__
    return wrapper


def matches_known_api_path(filename):
    # Pulsar cmd files are always on a gateway path.
    if is_pulsar_cmd_file(filename):
        return True
    return _matches_known_api_path_glob(filename)


# ── Unified suppression syntax ───────────────────────────────────────────────
#
#   # compliance-ignore: <check-id>[, <check-id>...]      (same line or line above)
#   # compliance-ignore-file: <check-id>[, ...] | all     (anywhere in file)
#
# Works with any comment leader (#, //, ///, <!--, ...) — the directive token
# itself is what is matched. Check-ids are the keys of controls.CONTROLS.

_SUPPRESS_LINE_RE = re.compile(r"compliance-ignore:\s*([\w\-, ]+)")
_SUPPRESS_FILE_RE = re.compile(r"compliance-ignore-file:\s*([\w\-, ]+)")


def collect_suppressions(content):
    """Parse suppression directives out of file content.

    Returns (file_level: set[str], line_level: dict[int, set[str]]) where
    line numbers are 1-based and 'all' may appear in any set.
    """
    file_level = set()
    line_level = {}
    for i, line in enumerate(content.splitlines(), 1):
        m = _SUPPRESS_FILE_RE.search(line)
        if m:
            file_level.update(x.strip() for x in m.group(1).split(",") if x.strip())
            continue
        m = _SUPPRESS_LINE_RE.search(line)
        if m:
            ids = {x.strip() for x in m.group(1).split(",") if x.strip()}
            line_level.setdefault(i, set()).update(ids)
    return file_level, line_level


def is_suppressed(check_id, line_no, file_level, line_level):
    """True if check_id at line_no is silenced by a suppression directive.

    A line-level directive applies to its own line and the line directly below
    it (so a comment above the offending line works)."""
    if "all" in file_level or check_id in file_level:
        return True
    for directive_line in (line_no, line_no - 1):
        ids = line_level.get(directive_line)
        if ids and ("all" in ids or check_id in ids):
            return True
    return False


class PlatformComplianceVisitor(ast.NodeVisitor):
    def __init__(self, filename):
        self.filename = filename
        self.errors = []
        self.current_function = None

    def visit_FunctionDef(self, node):
        prev_func = self.current_function
        self.current_function = node
        
        # Invoke all registered FunctionDef AST checkers
        for checker in AST_FUNCTION_DEF_CHECKERS:
            checker(self, node)
            
        self.generic_visit(node)
        self.current_function = prev_func

    def visit_Call(self, node):
        # Invoke all registered Call AST checkers
        for checker in AST_CALL_CHECKERS:
            checker(self, node)
            
        self.generic_visit(node)

    def visit_Assign(self, node):
        # Invoke all registered Assign AST checkers
        for checker in AST_ASSIGN_CHECKERS:
            checker(self, node)
            
        self.generic_visit(node)

# Registry lists
AST_FUNCTION_DEF_CHECKERS = []
AST_CALL_CHECKERS = []
AST_ASSIGN_CHECKERS = []
FILE_CHECKERS = []

def register_ast_function_def(func):
    AST_FUNCTION_DEF_CHECKERS.append(func)
    return func

def register_ast_call(func):
    AST_CALL_CHECKERS.append(func)
    return func

def register_ast_assign(func):
    AST_ASSIGN_CHECKERS.append(func)
    return func

def register_file_checker(func):
    FILE_CHECKERS.append(func)
    return func
