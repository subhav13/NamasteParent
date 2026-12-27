#!/usr/bin/env python3
"""Have Sarvam Document AI read invented documents. Opt-in: about one rupee a page.

    pip install playwright            # draws the documents, with Chrome or `playwright install chromium`
    backend/.venv/bin/python scripts/check_documents_live.py --out DIR
    backend/.venv/bin/python scripts/check_documents_live.py --out DIR printed handwritten

It uses SARVAM_API_KEY from the environment or .env, draws each document, sends it the way the
app does, and compares what comes back with what was written. It never runs in CI. Every
document is invented: the people, clinic and laboratory do not exist, and each says SAMPLE.
"""

import argparse
import asyncio
import html
import json
import os
import sys
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / ".cursor/skills/verify-namasteparent/scripts"))  # every browser starts there
os.environ.setdefault("CRON_SECRET", "unused-by-this-script")  # the settings insist on one

from app.services import document_ai  # noqa: E402
from config import settings  # noqa: E402

WAIT_SECONDS = 180
FIELDS = ("name", "strength", "frequency", "food", "duration")
MEDICINES = [
    ("Metformin", "500 mg", "1-0-1", "After food", "30 days"),
    ("Amlodipine", "5 mg", "OD (morning)", "After food", "30 days"),
    ("Pantoprazole", "40 mg", "1-0-0", "Before food", "10 days"),
    ("Atorvastatin", "10 mg", "HS", "After food", "30 days"),
    ("Paracetamol", "650 mg", "SOS", "After food", "5 days"),
]
# The dashboard's demo shows this one, so nothing on it goes out of date.
DEMO = [
    ("Metformin", "500 mg", "0-0-1", "After food", "30 days"),
    ("Amlodipine", "5 mg", "OD (morning)", "After food", "30 days"),
    ("Paracetamol", "650 mg", "SOS", "After food", "5 days"),
]
HINDI = [
    ("मेटफॉर्मिन", "500 मि.ग्रा.", "दिन में दो बार", "खाने के बाद", "30 दिन"),
    ("एम्लोडिपिन", "5 मि.ग्रा.", "सुबह एक बार", "खाने के बाद", "30 दिन"),
    ("पैरासिटामोल", "650 मि.ग्रा.", "ज़रूरत पड़ने पर", "खाने के बाद", "5 दिन"),
]
TESTS = [
    ("Haemoglobin", "11.2", "g/dL", "12.0 - 15.0", "L"),
    ("Fasting Blood Sugar", "148", "mg/dL", "70 - 100", "H"),
    ("HbA1c", "7.4", "%", "4.0 - 5.6", "H"),
    ("Serum Creatinine", "0.9", "mg/dL", "0.6 - 1.1", ""),
    ("TSH", "2.8", "uIU/mL", "0.4 - 4.0", ""),
]
PAGE = """<!doctype html><meta charset="utf-8"><style>
body {{ width: 794px; height: 1123px; margin: 0; padding: 56px; box-sizing: border-box;
  background: #fff; color: #111; font: 17px/1.6 Georgia, serif; position: relative }}
h1 {{ font-size: 26px; margin: 0 }} .small {{ font-size: 14px; color: #333 }}
hr {{ border: 0; border-top: 2px solid #333 }} td, th {{ text-align: left; padding: 7px 10px 7px 0 }}
.stamp {{ position: absolute; right: 56px; bottom: 56px; font: bold 26px Arial; color: #888;
  border: 3px solid #888; padding: 2px 14px }}
.pen {{ font-family: "Bradley Hand", "Segoe Script", cursive; font-size: 25px; color: #15306b }}
.pen p {{ margin: 6px 0; transform: rotate(-.6deg) }} {style}
</style><body>{body}<div class="stamp">SAMPLE</div></body>"""
CLINIC = """<h1>Sample Clinic</h1><div class="small">12 Example Road, Anytown · General medicine</div><hr>
<p>Patient: Sample Patient &nbsp; Age: 70 &nbsp; Date: 21/12/2026</p>"""
NEXT = "<p>Review on 04/01/2027 with fasting sugar report.</p>"


def _table(rows, headings) -> str:
    cells = lambda row, tag: "".join(f"<{tag}>{html.escape(c)}</{tag}>" for c in row)  # noqa: E731
    lines = "".join(f"<tr>{cells(row, 'td')}</tr>" for row in rows)
    return f"<table><tr>{cells(headings, 'th')}</tr>{lines}</table>"


def _lines(rows, mark="Tab.") -> str:
    return "".join(
        f"<p>{n}. {mark} {name} {strength} &nbsp; {when} &nbsp; {food} &nbsp; x {days}</p>"
        for n, (name, strength, when, food, days) in enumerate(rows, 1)
    )


# The way a doctor would shorten them.
PENNED = [
    (name, strength.replace(" ", ""), when.split(" (")[0], "PC" if food == "After food" else "AC", days)
    for name, strength, when, food, days in MEDICINES
]


def _pen() -> str:
    return f'{CLINIC}<div class="pen"><p>Rx</p>{_lines(PENNED, "T.")}<p>Review 4/1/27</p></div>'


_HEADINGS = ("Medicine", "Strength", "When", "Food", "For")
# name: (kind, language, page, what it should find, whether a PDF)
DOCUMENTS = {
    "printed": ("prescription", "en-IN", PAGE.format(
        style="", body=f"{CLINIC}<h2>Rx</h2>{_lines(MEDICINES)}{NEXT}"), MEDICINES, True),
    "table": ("prescription", "en-IN", PAGE.format(
        style="", body=f"{CLINIC}<h2>Rx</h2>{_table(MEDICINES, _HEADINGS)}{NEXT}"), MEDICINES, False),
    "hindi": ("prescription", "hi-IN", PAGE.format(
        style="", body="<h1>नमूना क्लिनिक</h1><hr><p>मरीज़: नमूना &nbsp; दिनांक: 21/12/2026</p>"
        f"{_lines(HINDI, 'गोली')}<p>04/01/2027 को दोबारा दिखाएँ।</p>"), HINDI, False),
    "handwritten": ("prescription", "en-IN", PAGE.format(style="", body=_pen()), PENNED, False),
    "blurred": ("prescription", "en-IN", PAGE.format(
        style="html { background: #9a9488 } body { transform: rotate(4deg) scale(.86);"
        " filter: blur(1.1px) brightness(.88) contrast(.85) }",
        body=f"{CLINIC}<h2>Rx</h2>{_lines(MEDICINES)}{NEXT}"), MEDICINES, False),
    "demo": ("prescription", "en-IN", PAGE.format(
        style="body { height: 640px } .stamp { bottom: 40px }",
        body="<h1>Sample Clinic</h1><div class='small'>12 Example Road, Anytown · General medicine</div>"
        f"<hr><p>Patient: Sample Patient &nbsp; Age: 70</p><h2>Rx</h2>{_table(DEMO, _HEADINGS)}"
        "<p>Come again after one month with a fasting sugar report.</p>"), DEMO, False),
    "lab": ("lab_report", "en-IN", PAGE.format(
        style="", body="<h1>Sample Laboratory</h1><hr><p>Patient: Sample Patient &nbsp; "
        "Collected: 20/12/2026 &nbsp; Reported: 21/12/2026</p>"
        + _table(TESTS, ("Test", "Result", "Unit", "Reference range", "Flag"))
        + "<p>Repeat HbA1c after three months.</p>"), TESTS, True),
}  # fmt: skip


def draw(names: list[str], out: Path, pictures: bool = False) -> dict[str, Path]:
    """Each document as a file. With `pictures`, those that would be PDFs are PNGs too."""
    import browsers
    from playwright.sync_api import sync_playwright

    drawn = {}
    with sync_playwright() as playwright:
        browser = browsers.start(playwright)
        page = browser.new_page(viewport={"width": 794, "height": 1123}, device_scale_factor=2)
        for name in names:
            _, _, content, _, as_pdf = DOCUMENTS[name]
            as_pdf = as_pdf and not pictures
            page.set_content(content)
            drawn[name] = out / f"{name}.{'pdf' if as_pdf else 'png'}"
            if as_pdf:
                page.pdf(path=drawn[name], width="794px", height="1123px", print_background=True)
            else:
                page.locator("html" if name != "demo" else "body").screenshot(path=drawn[name])
        browser.close()
    return drawn


def _same(found: object, written: str) -> bool:
    def plain(value: object) -> str:
        return "".join(c for c in str(value or "").lower() if not c.isspace() and c not in ".-()")

    found, written = plain(found), plain(written)
    return found == written or bool(written) and bool(found) and (written in found)


async def read(name: str, path: Path, out: Path) -> tuple[int, int]:
    """How many medicines or tests were found by name, and how many were written."""
    kind, language, _, written, _ = DOCUMENTS[name]
    media_type = "application/pdf" if path.suffix == ".pdf" else "image/png"
    started = time.perf_counter()
    job = await document_ai.submit(path.read_bytes(), media_type, kind, language, str(uuid.uuid4()))
    while (reading := await document_ai.check(job)).status == "reading":
        if time.perf_counter() - started > WAIT_SECONDS:
            raise RuntimeError("still reading after three minutes")
        await asyncio.sleep(2)
    seconds = time.perf_counter() - started
    answer = {"result": reading.result, "annotations": reading.annotations}
    (out / f"{name}.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1))
    if reading.status == "failed":
        print(f"\n{name}: could not be read ({seconds:.0f} s)")
        return 0, len(written)

    rows = (reading.result or {}).get("medicines" if kind == "prescription" else "tests") or []
    notes = (reading.annotations or {}).get("medicines" if kind == "prescription" else "tests")
    fields = FIELDS if kind == "prescription" else ("name", "value", "unit", "range", "flag")
    found = right = 0
    print(f"\n{name}: {len(rows)} read of {len(written)} written, {seconds:.0f} s")
    for row in written:
        match = next((r for r in rows if _same(r.get("name"), row[0])), None)
        found += match is not None
        right += sum(_same(match.get(f), v) for f, v in zip(fields[1:], row[1:])) if match else 0
        print(f"  {row[0]}: {json.dumps(match, ensure_ascii=False) if match else 'NOT FOUND'}")
    print(f"  other fields right: {right} of {4 * len(written)}")
    for extra in rows:
        if not any(_same(extra.get("name"), row[0]) for row in written):
            print(f"  not written: {json.dumps(extra, ensure_ascii=False)}")
    follow_up = {k: v for k, v in (reading.result or {}).items() if k.startswith("follow_up")}
    print(f"  {json.dumps(follow_up, ensure_ascii=False)}")
    first = notes[0] if isinstance(notes, list) and notes else notes
    print(f"  confidence of the first row: {json.dumps(_confidences(first), ensure_ascii=False)}")
    return found, len(written)


def _confidences(node: object) -> object:
    if isinstance(node, dict):
        if "confidence" in node:
            return node["confidence"]
        return {key: _confidences(value) for key, value in node.items()}
    return node


async def run(drawn: dict[str, Path], out: Path) -> bool:
    async def one(name: str, path: Path):
        try:
            return await read(name, path, out)
        except Exception as e:
            print(f"\n{name}: FAILED: {type(e).__name__}: {e}")
            return 0, len(DOCUMENTS[name][3])

    counts = dict(zip(drawn, await asyncio.gather(*(one(n, p) for n, p in drawn.items()))))
    print()
    for name, (found, written) in counts.items():
        print(f"{name:12} {found} of {written} found by name")
    printed = [counts[n] for n in ("printed", "table", "hindi") if n in counts]
    found, written = (sum(column) for column in zip(*printed)) if printed else (0, 0)
    if printed:
        print(f"printed prescriptions: {found} of {written}; 9 in 10 are needed")
    return found >= 0.9 * written


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("names", nargs="*", metavar="document", help=", ".join(DOCUMENTS))
    parser.add_argument("--out", type=Path, required=True, help="folder for documents and answers")
    parser.add_argument("--draw-only", action="store_true", help="send nothing")
    args = parser.parse_args()
    if unknown := [n for n in args.names if n not in DOCUMENTS]:
        parser.error(f"no such document: {', '.join(unknown)}")
    if not args.draw_only and not settings.SARVAM_API_KEY:
        sys.exit("Set SARVAM_API_KEY in the environment or .env first.")
    args.out.mkdir(parents=True, exist_ok=True)
    drawn = draw(args.names or list(DOCUMENTS), args.out)
    if args.draw_only:
        return
    sys.exit(0 if asyncio.run(run(drawn, args.out)) else 1)


if __name__ == "__main__":
    main()
