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
