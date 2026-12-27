"""Python replaces a name defined twice without a word: a helper takes another's place, or a test is never run."""

import ast
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
WHERE = ("backend/app", "backend/tests", "scripts", ".cursor/skills")


def defined_twice(source: str) -> list[str]:
    """The names a module or a class defines a second time. A property's setter is not one."""
    tree = ast.parse(source)
    found = []
    for scope in [tree, *[node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]]:
        seen = set()
        for node in scope.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if any(ast.unparse(mark).endswith((".setter", ".deleter", "overload")) for mark in node.decorator_list):
                continue
            if node.name in seen:
                found.append(f"{node.lineno}: {node.name}")
            seen.add(node.name)
    return found


def test_no_file_defines_a_name_twice():
    files = [path for folder in WHERE for path in sorted((REPOSITORY / folder).rglob("*.py"))]
    assert len(files) > 100, "the folders to look in have moved"
    assert [
        f"{path.relative_to(REPOSITORY)}:{again}" for path in files for again in defined_twice(path.read_text("utf-8"))
    ] == []


def test_it_would_notice():
    assert defined_twice("def a():\n    pass\n\n\ndef a():\n    pass\n") == ["5: a"]
    assert defined_twice("class C:\n    def b(self):\n        pass\n\n    def b(self):\n        pass\n") == ["5: b"]
    assert defined_twice(
        "class C:\n    @property\n    def c(self):\n        pass\n\n    @c.setter\n    def c(self, v):\n        pass\n"
    ) == []
