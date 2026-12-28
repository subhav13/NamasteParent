"""`frontend/src/lib/products.json` is the one list of Sarvam products in the app.

The README counts and names them from it, and each names code that the app, or a script a person
runs, imports. So the count is counted, not typed.
"""

import ast
import json
import re
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
LIST = json.loads((REPOSITORY / "frontend/src/lib/products.json").read_text())
PRODUCTS = LIST["products"]
README = (REPOSITORY / "README.md").read_text()
_WORDS = ["none", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]


def test_the_readme_counts_them():
    untried = sum(product["tried"] is None for product in PRODUCTS)
    said = f"uses **{len(PRODUCTS)} of Sarvam's {LIST['of']} products** ({_WORDS[untried]} of them not yet tried live)"
    assert said in " ".join(README.split())


def test_the_readme_has_a_row_for_each_with_its_model_code_and_whether_it_has_been_tried():
    table = README.split(f"\n## {len(PRODUCTS)} of Sarvam's {LIST['of']} products\n")[1].split("\n## ")[0]
    rows = [row for row in table.splitlines() if row.startswith("| **")]
    assert [row.split("**")[1] for row in rows] == [product["name"] for product in PRODUCTS]
    for product, row in zip(PRODUCTS, rows):
        _, _, model, code, job, tried = [cell.strip() for cell in row.split("|")][:6]
        assert model.replace("`", "") == product["model"], product["name"]
        assert re.findall(r"\]\(([^)]+)\)", code) == product["code"], product["name"]
        assert job == product["job"], product["name"]
        if product["tried"] is None:
            assert tried == "**Not yet tried live**", product["name"]
        else:
            untried = product.get("untried")
            rest = f"; {untried} **not yet tried live**" if untried else ""
            assert tried == f"{product['tried']}{rest}", product["name"]


def _imported() -> set[str]:
    """Every module that the app, or a script a person runs, imports."""
    backend = REPOSITORY / "backend"
    files = [backend / "main.py", *(backend / "app").rglob("*.py"), *(REPOSITORY / "scripts").glob("*.py")]
    names: set[str] = set()
    for path in files:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                names |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
    return names


def test_the_code_each_one_names_is_used():
    imported = _imported()
    for product in PRODUCTS:
        for code in product["code"]:
            assert (REPOSITORY / code).is_file(), code
            module = code.removeprefix("backend/").removesuffix(".py").replace("/", ".")
            assert module in imported, f"{product['name']}: nothing imports {module}"


def test_content_studio_is_marked_tried_exactly_when_the_demo_has_a_dub():
    """A dub can only have come from the real service. So once one is committed, the landing page and the
    README may no longer say "not yet tried live", and until then they must."""
    saved = json.loads((REPOSITORY / "frontend/public/demo/dubs.json").read_text(encoding="utf-8"))
    tried = next(product["tried"] for product in PRODUCTS if product["name"] == "Content Studio")
    assert (tried is not None) == bool(saved["dubs"])
    assert tried is None or re.fullmatch(r"\d{4}-\d\d-\d\d", tried)


def test_voice_agents_is_marked_tried_exactly_when_the_demo_has_marks():
    """Marks can only have come from a real run of the twelve calls, and the script says to date it."""
    saved = json.loads((REPOSITORY / "frontend/public/demo/rehearsal.json").read_text(encoding="utf-8"))
    tried = next(product["tried"] for product in PRODUCTS if product["name"] == "Voice Agents")
    assert (tried is not None) == bool(saved["results"])
    assert tried is None or re.fullmatch(r"\d{4}-\d\d-\d\d", tried)
