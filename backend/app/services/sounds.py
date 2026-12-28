"""Words compared by how they sound, in whichever script they are typed.

A prescription gives a medicine's name in English letters. A family types or says it in their own
script, and a common word has five spellings in English letters. So both sides are brought to plain
Latin letters and the spellings people mix up are folded together: v and w, aa and a, dh and d, sh
and s. No request is needed, so typing stays free.

The match is wider than the letters on purpose. Where it is wrong, a harmless question is refused
and the family rings instead, which is the safe way to be wrong. The short words that are also
everyday words are matched only whole.
"""

import re
import unicodedata
from collections.abc import Collection
from functools import lru_cache
from typing import NamedTuple

# The nine Indic blocks keep one layout: the same letter sits at the same place in each of them.
_INDIC = range(0x0900, 0x0D80)
_VOWELS = dict(zip(range(0x05, 0x15), "a aa i ii u uu ri li e e e ai o o o au".split(), strict=True))
_VOWELS[0x60] = "ri"
_CONSONANTS = dict(
    zip(
        range(0x15, 0x3A),
        "k kh g gh ng ch chh j jh ny t th d dh n t th d dh n n p ph b bh m y r r l l l v sh sh s h".split(),
        strict=True,
    )
)
_VOWEL_SIGNS = dict(zip(range(0x3E, 0x4D), "aa i ii u uu ri ri e e e ai o o o au".split(), strict=True))
_VOWEL_SIGNS[0x57] = "au"  # the second half of a vowel written on both sides
_NUKTA_SOUNDS = {"k": "q", "j": "z", "d": "r", "dh": "rh", "ph": "f", "s": "sh"}
# Letters that do not follow the layout.
_ODD_ONES = {
    0x0A70: "n", 0x09CE: "t", 0x09F0: "r", 0x09F1: "v", 0x0B71: "v", 0x0B5F: "y",
    0x0D7A: "n", 0x0D7B: "n", 0x0D7C: "r", 0x0D7D: "l", 0x0D7E: "l", 0x0D7F: "k",
}
# Tamil and Malayalam write a doubled t as two r's with the sign between them.
_DOUBLED_R = {"\u0bb1\u0bcd\u0bb1": "\u0b9f", "\u0d31\u0d4d\u0d31": "\u0d1f"}
# Scripts whose words are read without their last, unwritten "a".
_DROPS_LAST_A = {0x0900, 0x0980, 0x0A00, 0x0A80}
_VIRAMA, _NUKTA, _AYTHAM = 0x4D, 0x3C, 0x0B83

_MARKS = "".join(c for c in map(chr, _INDIC) if unicodedata.category(c).startswith("M"))
# A word is letters and the signs written on them. Python's `\w` leaves the signs out.
_WORD = re.compile(rf"(?:[^\W\d_]|[{_MARKS}\u200c\u200d])+")


def _latin(word: str) -> str:
    """An Indian word in plain Latin letters. Latin letters are left as they are."""
    text = unicodedata.normalize("NFC", word).replace("\u200c", "").replace("\u200d", "")
    for written, plain in _DOUBLED_R.items():
        text = text.replace(written, plain)
    out: list[str] = []
    waiting = False  # a consonant whose unwritten "a" is still to come
    block = 0
    for at, letter in enumerate(text):
        code = ord(letter)
        if code not in _INDIC:
            out.append(("a" if waiting else "") + letter.lower())
            waiting = False
            continue
        block, offset = 0x0900 + (code - 0x0900) // 0x80 * 0x80, (code - 0x0900) % 0x80
        if offset == _VIRAMA:
            waiting = False
        elif offset == _NUKTA and out:
            out[-1] = _NUKTA_SOUNDS.get(out[-1], out[-1])
        elif offset in _VOWEL_SIGNS:
            out.append(_VOWEL_SIGNS[offset])
            waiting = False
        else:
            if waiting:
                out.append("a")
            waiting = False
            if code == _AYTHAM and text[at + 1 : at + 2] == "\u0baa":
                continue  # "ஃப" is f, read with the letter after it
            if code == 0x0BAA and text[at - 1 : at] == chr(_AYTHAM):
                out.append("f")
                waiting = True
            elif code in _ODD_ONES:
                out.append(_ODD_ONES[code])
            elif offset in _CONSONANTS:
                out.append(_CONSONANTS[offset])
                waiting = True
            elif offset in _VOWELS:
                out.append(_VOWELS[offset])
            elif offset in (0x00, 0x01, 0x02):
                out.append("n")
    joined = "".join(out)
    if waiting and (block not in _DROPS_LAST_A or not re.search(r"[aeiou]", joined)):
        joined += "a"
    return joined


_FOLDS = (
    ("chh", "c"), ("ch", "c"), ("ck", "k"), ("sh", "s"), ("ph", "f"), ("bh", "b"), ("dh", "d"),
    ("th", "t"), ("kh", "k"), ("gh", "g"), ("jh", "j"), ("zh", "l"), ("q", "k"), ("x", "ks"),
    ("w", "v"), ("z", "j"), ("aa", "a"), ("ee", "i"), ("ii", "i"), ("oo", "u"), ("uu", "u"),
    ("au", "o"), ("ou", "o"),
)


def fold(word: str) -> str:
    """One spelling of the many: "davaa", "dawa" and "दवा" are all "dava"."""
    word = _latin(word)
    for written, plain in _FOLDS:
        word = word.replace(written, plain)
    return re.sub(r"(.)\1+", r"\1", word)


def _as_said(word: str) -> str:
    """An English spelling nearer to its sound: "Cardace" is said "kardas"."""
    word = re.sub(r"tion$", "shan", word.lower())
    word = re.sub(r"c(?=[eiy])", "s", word)
    word = re.sub(r"c(?!h)", "k", word)
    word = re.sub(r"(?<=[^aeiou])y(?=[^aeiou])", "ai", word)  # "thyro" is said "thairo"
    return re.sub(r"(?<=[^aeiou])e$", "", word) if len(word) > 3 else word


class _Sound(NamedTuple):
    consonants: str
    first: frozenset[str]  # the kinds its first vowel may be: "a", "i" (and e), "u" (and o)
    syllables: int


_ALIKE = str.maketrans("gdbfjc", "ktppss")  # sounds that one script or ear does not tell apart


def _sound(folded: str) -> _Sound:
    vowels = re.findall(r"[aeiou]+", folded)
    first = frozenset()
    if vowels:
        # "ai" is how an Indian script writes the vowel of "met" as often as the one of "my".
        kinds = {"a": "a", "e": "i", "i": "i", "o": "u", "u": "u"}
        first = frozenset("ai" if vowels[0].startswith("ai") else kinds[vowels[0][0]])
    text = folded.translate(_ALIKE).replace("y", "").replace("h", "")
    lead = "a" if text[:1] in "aeiou" else ""
    text = lead + re.sub(r"[aeiou]", "", text[len(lead) :])
    return _Sound(re.sub(r"(.)\1+", r"\1", text), first, len(vowels))


def _heard(word: str) -> str:
    return fold(_as_said(word) if word.isascii() else word)


def _short(word: str) -> frozenset[str]:
    """The ways a very short word is compared: whole, with its vowels as they are written. "Pan"
    is "पैन" and not "पान", the leaf."""
    one = _latin(word).translate(str.maketrans("gdb", "ktp"))
    return frozenset({one, one.replace("ai", "a")})


class Word(NamedTuple):
    text: str
    start: int
    end: int


def words(text: str) -> list[Word]:
    return [Word(found[0], *found.span()) for found in _WORD.finditer(text)]


def _alike(said: _Sound, name: _Sound, suffixed: bool) -> bool:
    """Whether a word sounds like a name. An Indian word may carry an ending after it."""
    if not said.first & name.first:
        return False
    if said.consonants == name.consonants:
        return name.syllables <= said.syllables <= name.syllables + (1 if not suffixed else 2)
    extra = len(said.consonants) - len(name.consonants)
    if not (suffixed and said.consonants.startswith(name.consonants) and said.syllables >= name.syllables):
        return False
    return (len(name.consonants) >= 4 and extra <= 3) or (len(name.consonants) == 3 and extra == 1)


# Words in a name that do not say which medicine it is.
_GENERAL = frozenset(
    fold(word)
    for word in (
        "bp blood pressure sugar diabetes diabetic heart thyroid cholesterol medicine medicines "
        "medication tablet tablets capsule capsules syrup injection pill pills drops dose morning night "
        "evening the my her his for of goli gulika dawai dava dawa vali wali wala ki ka ke "
        "गोली दवा दवाई बीपी शुगर टैबलेट कैप्सूल इंजेक्शन खुराक सुबह शाम रात वाली वाला की का के"
    ).split()
)


# The units of a strength. They say how much of a medicine, never which.
_UNITS = frozenset("mg mcg µg ml iu unit units microgram micrograms milligram milligrams".split())


@lru_cache(maxsize=512)
def _name_keys(name: str) -> tuple[tuple[_Sound, ...], frozenset[str]]:
    """The sounds that mean this medicine, and, for a very short word, the spellings."""
    sounds, short = [], set()
    for found in words(name):
        folded = _heard(found.text)
        if len(folded) < 3 or folded in _GENERAL or found.text.casefold() in _UNITS:
            continue
        sound = _sound(folded)
        if len(sound.consonants) >= 3:
            sounds.append(sound)
        else:
            short |= _short(found.text)
    return tuple(sounds), frozenset(short)


def named(text: str, medicines: Collection[str]) -> list[tuple[int, int]]:
    """Where the text names one of the medicines, in any script and any spelling."""
    said = words(text)
    spans: list[tuple[int, int]] = []
    keys = [_name_keys(name) for name in medicines]
    sounds = [sound for found, _ in keys for sound in found]
    short = frozenset().union(*(found for _, found in keys)) if keys else frozenset()
    for at, word in enumerate(said):
        folded = _heard(word.text)
        if len(folded) < 3:
            continue
        sound = _sound(folded)
        if any(_alike(sound, name, not word.text.isascii()) for name in sounds) or _short(word.text) & short:
            spans.append((word.start, word.end))
            continue
        # "glim e piride" for Glimepiride: a long name heard as two or three words.
        for size in (2, 3):
            run = said[at : at + size]
            if len(run) < size:
                break
            joined = _sound(_heard("".join(part.text for part in run)))
            if any(len(name.consonants) >= 5 and _alike(joined, name, False) for name in sounds):
                spans.append((word.start, run[-1].end))
                break
    return spans


# Romanised words for a medicine or a treatment, as they are once folded. Matched whole: most are a
# short step from an everyday word.
_ROMANISED = re.compile(
    r"dava(?:[iyeo][a-z]{0,5}|n)?"  # dawa, dawaiyan, but not "davat", a feast
    r"|os[aeou]d[a-z]{0,4}|avs[ae]d[a-z]{0,3}"  # aushadh, oshudh, oushadham
    r"|maru(?:nd|nt|n)[uai][a-z]{0,4}"  # marundhu, marunnu
    r"|mandu(?:l[a-z]{0,4})?"
    r"|mat(?:i)?r(?:a|e|ai)(?:l[a-z]{0,2}|ya|yai|g[a-z]{0,4})?"  # maatre, maathiraigal
    r"|guli(?:k|g)[a-z]{0,5}"  # gulika, gulige
    r"|gol(?:i|io[a-z]{0,2}|iy[a-z]{0,3}|y[a-z]{0,3}|ian)"
    r"|batika[a-z]{0,3}|kurak[a-z]{0,2}|(?:i|e)laj[a-z]{0,2}|upcar[a-z]{0,2}"
    r"|cikit[a-z]{0,6}|sikic[a-z]{0,4}|kasay(?:a|am)?|kutivay[a-z]*"
)
# English medicine words spelled in an Indian script. The common ones are listed for each script
# (`question_words.py`); these are the ones no list has, as they sound.
_ENGLISH_IN_INDIC = tuple(
    _sound(fold(word))
    for word in ("medisin", "medikeshan", "priskripshan", "penkilar", "saplimant", "antibayotik")
)


def medicine_words(text: str) -> list[tuple[int, int]]:
    """Where the text has a word for a medicine or a treatment that the script lists miss."""
    said = words(text)
    spans = []
    for at, word in enumerate(said):
        if word.text.isascii():
            found = _ROMANISED.fullmatch(fold(word.text))
            # "Sui lagi kya": a needle only when it was given.
            after = said[at + 1].text.lower() if at + 1 < len(said) else ""
            found = found or (word.text.lower() == "sui" and after.startswith("lag"))
        else:
            sound = _sound(fold(word.text))
            found = any(_alike(sound, name, True) for name in _ENGLISH_IN_INDIC)
        if found:
            spans.append((word.start, word.end))
    return spans


def replace(text: str, spans: list[tuple[int, int]], by: str) -> str:
    """The text with each span, the first of any that overlap, put as one word."""
    out, done = [], 0
    for start, end in sorted(spans):
        if start >= done:
            out += [text[done:start], by]
            done = end
    return "".join(out) + text[done:]
