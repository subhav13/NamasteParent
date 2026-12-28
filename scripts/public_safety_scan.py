#!/usr/bin/env python3
"""Fail if anything private is about to be published.

Scans every tracked and untracked-but-not-ignored file, plus commit metadata.
Findings show the rule and location, never the matched text, so CI logs stay safe.

Private words (names, project IDs) must not be listed in this public repo. Supply
them, one per line, in an untracked `.public-safety-denylist` file or in the
PUBLIC_SAFETY_DENYLIST environment variable.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SELF = "scripts/public_safety_scan.py"

CONTENT_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("OpenAI or Anthropic style key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("Sarvam key", re.compile(r"\bsk_[a-z0-9]{6,}_[A-Za-z0-9]{16,}")),
    ("Groq key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,})")),
    ("Slack token or webhook", re.compile(r"\bxox[abprs]-[\w-]{10,}|hooks\.slack\.com/services/T")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Supabase key", re.compile(r"\bsb_(?:secret|publishable)_[A-Za-z0-9_-]{16,}")),
    ("Cloudflare API token", re.compile(r"\bcf(?:ut|at)_[A-Za-z0-9]{40,}")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.")),
    ("payment key", re.compile(r"\brzp_(?:live|test)_\w+")),
    ("Sentry DSN", re.compile(r"https://[0-9a-f]{20,}@[\w.-]*sentry\.io")),
    ("Supabase project URL", re.compile(r"\b[a-z]{20}\.supabase\.(?:co|in)\b")),
    ("Cloud Run URL", re.compile(r"\b[\w-]+\.run\.app\b")),
    ("Firebase hosting URL", re.compile(r"\b[\w-]+\.(?:web\.app|firebaseapp\.com)\b")),
    ("private product domain", re.compile(r"\bnamasteparent\.(?:in|com)\b", re.I)),
    # A storage address that carries its own permission: a dubbing upload or download, or a bucket's.
    ("signed address", re.compile(r"[?&](?:sig|signature|x-amz-signature|x-goog-signature)=[A-Za-z0-9%+/=_-]{20,}", re.I)),
    ("hardcoded Piopiy agent", re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{22,}@", re.I)),
    ("personal email", re.compile(r"[\w.+-]+@(?:gmail|yahoo|outlook|hotmail|icloud)\.\w+", re.I)),
    ("home directory path", re.compile(r"/Users/(?!<)\w+|/home/(?!runner\b)\w+/")),
]

PATH_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("environment file", re.compile(r"(^|/)\.env(\.(?!example$)[^/]+)?$")),
    ("Firebase project file", re.compile(r"(^|/)\.firebaserc$")),
    ("credential file", re.compile(r"\.(pem|p12|key)$|service-account.*\.json$")),
    ("database file", re.compile(r"\.(db|sqlite3?)(-wal|-shm)?$")),
    (
        "stripped area",
        re.compile(
            r"(^|/)(\.agents|\.Jules|worktrees|agent_knowledge|claude-startups|pr-assets|superpowers|codex-feature)/"
            r"|(^|/)(billing|razorpay_service|sms|whatsapp|whatsapp_meta|admin)\.py$"
            r"|(^|/)(CheckoutButton\.tsx|patch_amd\.py|submit\.py|GEMINI[^/]*\.md|amd_research_prompt\.md)$"
            r"|(^|/)deploy[^/]*\.sh$"
        ),
    ),
]

INDIAN_PHONE = re.compile(r"(?<![\d.])(?:\+?91[\s-]?)?([6-9]\d{4})[\s-]?(\d{5})(?![\d.])")
# Ten digits turn up inside a SHA-256 by chance, and the demo's list of rehearsals is stamped with them.
SHA256 = re.compile(r"\b[0-9a-f]{64}\b")
# Package lockfiles hold integrity hashes and long digit runs, not contacts.
LOCKFILES = ("package-lock.json",)


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def looks_fictional(digits: str) -> bool:
    """Accept obvious placeholders: five or more of the same digit in a row."""
    return re.search(r"(\d)\1{4}", digits) is not None


def private_terms() -> list[str]:
    raw = os.environ.get("PUBLIC_SAFETY_DENYLIST", "")
    local = ROOT / ".public-safety-denylist"
    if local.exists():
        raw += "\n" + local.read_text(encoding="utf-8")
    return sorted({line.strip().lower() for line in raw.splitlines() if line.strip()})


def term_patterns(terms: list[str]) -> list[re.Pattern[str]]:
    return [re.compile(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", re.I) for t in terms]


def scan_text(label: str, text: str, terms: list[re.Pattern[str]], phones: bool = True) -> list[str]:
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        where = f"{label}:{number}"
        found += [f"{where}: {name}" for name, rule in CONTENT_RULES if rule.search(line)]
        found += [f"{where}: private term #{i}" for i, t in enumerate(terms, 1) if t.search(line)]
        if phones:
            for match in INDIAN_PHONE.finditer(SHA256.sub("", line)):
                if not looks_fictional("".join(match.groups())):
                    found.append(f"{where}: real-looking phone number")
    return found


def main() -> int:
    terms = term_patterns(private_terms())
    findings: list[str] = []
    files = [f for f in git("ls-files", "-co", "--exclude-standard", "-z").split("\0") if f]

    for name in files:
        findings += [f"{name}: {rule}" for rule, pattern in PATH_RULES if pattern.search(name)]
        findings += [f"{name}: private term #{i} in path" for i, t in enumerate(terms, 1) if t.search(name)]
        path = ROOT / name
        if name == SELF or path.is_symlink() or not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8", errors="ignore")
        findings += scan_text(name, text, terms, phones=not name.endswith(LOCKFILES))

    findings += scan_text("commit metadata", git("log", "--format=%an <%ae>%n%cn <%ce>%n%B"), terms)

    if findings:
        print("Public safety scan FAILED:")
        print("\n".join(f"  {f}" for f in findings))
        return 1
    note = f"{len(terms)} private terms" if terms else "no private denylist supplied, generic rules only"
    print(f"Public safety scan passed: {len(files)} files, {note}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
