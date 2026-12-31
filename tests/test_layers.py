"""The library does not know that there is a terminal or a command line tool."""

import ast
from pathlib import Path

import pytest

import openprovider

ROOT = Path(openprovider.__file__).parent
LIBRARY = [
    path
    for path in sorted(ROOT.rglob("*.py"))
    if path.parent.name != "cli" and path.name != "__main__.py"
]


@pytest.mark.parametrize("path", LIBRARY, ids=[str(p.relative_to(ROOT)) for p in LIBRARY])
def test_library_leaves_the_terminal_alone(path: Path) -> None:
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        match node:
            case ast.Call(func=ast.Name(id=name)):
                assert name not in ("print", "input", "exit", "quit")
            case ast.Attribute(value=ast.Name(id="sys"), attr=name):
                assert name not in ("exit", "stdout", "stderr", "argv")
            case ast.Import(names=names):
                assert not {n.name for n in names} & {"argparse", "getpass"}
            case ast.ImportFrom(module=module, names=names):
                assert "cli" not in {*(module or "").split("."), *(n.name for n in names)}
