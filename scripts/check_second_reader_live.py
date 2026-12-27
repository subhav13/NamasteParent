#!/usr/bin/env python3
"""Have Sarvam's two picture-reading models read invented prescriptions. Opt-in: about ₹2.

    pip install playwright            # draws the pages, with Chrome or `playwright install chromium`
    backend/.venv/bin/python scripts/check_second_reader_live.py               # the pages, printed
    backend/.venv/bin/python scripts/check_second_reader_live.py --save-demo   # and keep the sample

It uses SARVAM_API_KEY from the environment or .env. Every page is invented and says SAMPLE. One of
them is the printed page saved on its side with a note of how to turn it, as a phone saves a photo. Each
is sent the way the app sends a second reading, to gemma4 and to glm5.3-flash, and what comes back is
compared with what was written by the rules the dashboard uses. A model that takes over 20 seconds
is reported as late, because that is what a family would see. The price is printed first, and
nothing is sent until you type yes.

`--save-demo` also sends the demo's own picture and writes what the configured model read into
`frontend/src/lib/demo/second_reading.json`. The demo shows it first, then our own example of a
difference, which stays. Then run `npm test`, which counts that the exhibit still fits twenty seconds.
"""

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "scripts"))
os.environ.setdefault("CRON_SECRET", "unused-by-this-script")  # the settings insist on one

import check_documents_live  # noqa: E402  the invented pages, and how they are drawn
import rebuild_demo  # noqa: E402

from app.services import comparison, prescriptions, second_reader  # noqa: E402
from config import settings  # noqa: E402

DEMO = rebuild_demo.SECOND
DEMO_PICTURE = REPO / "frontend" / "public" / "demo" / "prescription.png"
DRAWN = ("printed", "table", "hindi", "handwritten", "blurred")
PAGES = (*DRAWN, "sideways")
PRINTED = ("printed", "table", "hindi")  # nine in ten of these have to be found
# Rupees for a million tokens in and out, as published on 27 December 2026, before tax.
PRICES = {"gemma4": (35.0, 90.0), "glm5.3-flash": (13.5, 45.0)}
TOKENS_IN = 3000  # about what a page at high detail comes to
TYPICAL_OUT = {"gemma4": 600, "glm5.3-flash": 2000}  # GLM thinks before it answers


def rupees(model: str, pages: int, tokens_out: int) -> float:
    cost_in, cost_out = PRICES[model]
    return pages * (TOKENS_IN * cost_in + tokens_out * cost_out) / 1_000_000


def estimate(extra: int = 0) -> tuple[float, float]:
    """What a run is likely to cost, and what it costs if every answer runs to its limit."""
    likely = sum(rupees(model, len(PAGES), TYPICAL_OUT[model]) for model in PRICES)
    most = sum(rupees(model, len(PAGES), second_reader.MAX_TOKENS) for model in PRICES)
    configured = settings.SARVAM_SECOND_READER_MODEL
    return (
        likely + rupees(configured, extra, TYPICAL_OUT[configured]),
        most + rupees(configured, extra, second_reader.MAX_TOKENS),
    )


def written(name: str) -> list[dict]:
    """What is on the page, tidied as a reading is."""
    fields = check_documents_live.FIELDS
    rows = check_documents_live.DOCUMENTS["printed" if name == "sideways" else name][3]
    return [prescriptions.tidy_row("prescription", dict(zip(fields, row))) for row in rows]


def rows_of(looked: second_reader.Reading) -> list[dict]:
    return [row for read in looked.medicines or [] if (row := prescriptions.tidy_row("prescription", read))]


def sideways(page: Path) -> Path:
    """The page as a phone held upright often saves it: on its side, with a note to turn it back."""
    from PIL import ExifTags, Image

    note = Image.Exif()
    note[ExifTags.Base.Orientation] = 6  # show it turned a quarter turn clockwise
    saved = page.with_name("sideways.jpg")
    with Image.open(page) as picture:
        picture.convert("RGB").transpose(Image.Transpose.ROTATE_90).save(saved, quality=92, exif=note)
    return saved


async def read(model: str, path: Path) -> tuple[second_reader.Reading, float]:
    """One reading, made exactly as the app makes it."""
    settings.SARVAM_SECOND_READER_MODEL = model
    started = time.perf_counter()
    form = "image/jpeg" if path.suffix == ".jpg" else "image/png"
    looked = await second_reader.read(path.read_bytes(), form)
    return looked, time.perf_counter() - started


def show(truth: list[dict], looked: second_reader.Reading, seconds: float) -> int:
    """Print what a family would be asked to settle. Returns how many medicines were found."""
    if looked.why_not:
        print(f"    no reading: {looked.why_not} ({seconds:.0f} s)")
        return 0
    marked, also = comparison.compare(truth, rows_of(looked))
    found = sum(row["check"] != "only_first" for row in marked)
    same = sum(row["check"] == "same" for row in marked)
    print(f"    {found} of {len(truth)} found, {same} as written, {seconds:.0f} s")
    for row in marked:
        if row["check"] == "differ":
            other = row["other"]
            print(f"      {row['name']}: differs in {', '.join(row['differs'])}: read {json.dumps(other, ensure_ascii=False)}")
        elif row["check"] == "only_first":
            print(f"      {row['name']}: NOT READ")
    for name in also:
        print(f"      not written: {name}")
    return found


async def check(drawn: dict[str, Path], out: Path) -> bool:
    """Every page to both models. True if the configured model finds nine in ten of the printed."""
    configured = settings.SARVAM_SECOND_READER_MODEL
    found = total = 0
    for name, path in drawn.items():
        print(f"\n{name}")
        truth, answers = written(name), {}
        for model in PRICES:
            print(f"  {model}")
            looked, seconds = await read(model, path)
            (out / f"{name}-{model}.json").write_text(json.dumps(looked.kept(), ensure_ascii=False, indent=1))
            hits = show(truth, looked, seconds)
            answers[model] = rows_of(looked) if not looked.why_not else None
            if model == configured and name in PRINTED:
                found, total = found + hits, total + len(truth)
        one, other = answers["gemma4"], answers["glm5.3-flash"]
        if one is not None and other is not None:
            marked, also = comparison.compare(one, other)
            apart = sum(row["check"] != "same" for row in marked) + len(also)
            print(f"  between the two models: {apart} line(s) they do not agree on")
    settings.SARVAM_SECOND_READER_MODEL = configured
    print(f"\n{configured}, printed prescriptions: {found} of {total}; 9 in 10 are needed")
    return total > 0 and found >= 0.9 * total


async def save(demo: Path, out: Path) -> bool:
    """The demo's own picture, read once by the configured model, kept only if it was read."""
    model = settings.SARVAM_SECOND_READER_MODEL
    print(f"\nThe demo's prescription, {model}")
    looked, seconds = await read(model, DEMO_PICTURE)
    (out / "demo.json").write_text(json.dumps(looked.kept(), ensure_ascii=False, indent=1))
    if not looked.medicines:
        print(f"    no reading: {looked.why_not or 'no medicine'} ({seconds:.0f} s). Nothing was saved.")
        return False
    data = json.loads(rebuild_demo.DATA.read_text(encoding="utf-8"))
    saved = json.loads(demo.read_text(encoding="utf-8"))
    saved["recorded"] = {"by": model, "on": date.today().isoformat(), "medicines": looked.medicines}
    demo.write_text(rebuild_demo.compared(data, saved), encoding="utf-8")
    after = json.loads(demo.read_text(encoding="utf-8"))["recorded"]
    differing = [row["name"] for row in after["compared"] if row["check"] != "same"] + after["also"]
    print(f"    {seconds:.0f} s. Lines to settle: {', '.join(differing) or 'none'}")
    print(
        f"Saved to {demo}. Now: run `npm test`; take out of the README that no second model has read it;\n"
        "and put today's date as `tried` for Token Factory in products.json and in the README's table."
    )
    return True


async def run(drawn: dict[str, Path], out: Path, keep: bool) -> int:
    passed = await check(drawn, out)
    if keep:
        passed = await save(DEMO, out) and passed
    print(f"\nPages and answers are in {out}")
    return 0 if passed else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--save-demo", action="store_true", help="keep the demo's second reading")
    parser.add_argument("--out", type=Path, help="folder for the pages and answers, outside the repository")
    args = parser.parse_args(argv)
    if not settings.SARVAM_API_KEY:
        sys.exit("Set SARVAM_API_KEY in the environment or .env first.")
    out = (args.out or Path(tempfile.mkdtemp(prefix="namasteparent-pages-"))).resolve()
    if out.is_relative_to(REPO):
        sys.exit("Choose a folder outside the repository.")
    out.mkdir(parents=True, exist_ok=True)
    likely, most = estimate(1 if args.save_demo else 0)
    requests = len(PAGES) * len(PRICES) + (1 if args.save_demo else 0)
    print(
        f"This sends {requests} requests with invented pages to two models: about ₹{likely:.1f} of your "
        f"Sarvam credits, and no more than about ₹{most:.1f}, before tax."
    )
    if input("Type yes to spend them: ").strip().lower() != "yes":
        print("Nothing was sent.")
        return 0
    drawn = check_documents_live.draw(list(DRAWN), out, pictures=True)
    drawn["sideways"] = sideways(drawn["printed"])
    return asyncio.run(run(drawn, out, args.save_demo))


if __name__ == "__main__":
    sys.exit(main())
