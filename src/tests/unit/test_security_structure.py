#  Perpetua - open-source and cross-platform KVM software.
#  Copyright (c) 2026 Federico Izzi.
#
#  This program is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program.  If not, see <https://www.gnu.org/licenses/>.
#

"""Security rules over the source, checked on the syntax tree.

Comments and docstrings are not part of the tree, so mentioning a forbidden
API in prose is fine.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2]

# The only function allowed to skip certificate verification: it reads a
# device id and never exchanges data (plan, requirement 6).
CERT_NONE_ALLOWED = {("utils/crypto/tls.py", "read_peer_device_id")}


def _sources():
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if not rel.startswith("tests/"):
            yield rel, ast.parse(path.read_text(encoding="utf-8"), filename=rel)


def _matches(tree, predicate):
    """(enclosing function, line) of every node matching ``predicate``."""
    found = []

    def visit(node, function):
        for child in ast.iter_child_nodes(node):
            name = (
                child.name
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                else function
            )
            if predicate(child):
                found.append((name, child.lineno))
            visit(child, name)

    visit(tree, None)
    return found


def _offenders(predicate, allowed=frozenset()):
    return [
        (rel, function, line)
        for rel, tree in _sources()
        for function, line in _matches(tree, predicate)
        if (rel, function) not in allowed
    ]


def _is_cert_none(node):
    return (isinstance(node, ast.Attribute) and node.attr == "CERT_NONE") or (
        isinstance(node, (ast.Name, ast.alias))
        and getattr(node, "id", getattr(node, "name", None)) == "CERT_NONE"
    )


def _is_start_tls_call(node):
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "start_tls"
    )


def _is_empty_cadata(node):
    return isinstance(node, ast.Call) and any(
        kw.arg == "cadata" and isinstance(kw.value, ast.Constant) and not kw.value.value
        for kw in node.keywords
    )


def test_the_whole_source_is_scanned():
    files = [rel for rel, _ in _sources()]
    assert "daemon.py" in files and "utils/crypto/tls.py" in files


def test_cert_none_only_in_the_allowed_function():
    assert _offenders(_is_cert_none, CERT_NONE_ALLOWED) == []


def test_the_allowed_exception_is_not_stale():
    assert _offenders(_is_cert_none) != []


def test_no_start_tls():
    # Broken on upstream uvloop: connections are wrapped in TLS from accept.
    assert _offenders(_is_start_tls_call) == []


def test_no_empty_trust_anchors():
    assert _offenders(_is_empty_cadata) == []
