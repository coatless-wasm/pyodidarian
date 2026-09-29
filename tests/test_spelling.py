"""American spelling in our own text (maintainer decision: American English everywhere).

Scans every tracked text file for British spellings and fails with ``file:line`` for each
hit. Third-party text we ship verbatim is exempt: the vendored exlibris bundle (its own
repository enforces the same rule, and its notices quote upstream licenses verbatim) and
the real Pyodide lock fixture. This file is exempt too, since it has to list the words.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Paths whose text is not ours to respell: vendored third-party bytes and fixtures copied
# from upstream, plus this guard, which spells out the British forms on purpose.
EXEMPT_PREFIXES = (
    "src/pyodidarian/_vendor/",
    "tests/fixtures/",
    "tests/conformance/package-lock.json",
    "uv.lock",
    "tests/test_spelling.py",
)

# Stems that take -ise/-ize (British -ise forms only; "raise", "otherwise", "promise",
# "exercise", "precise", "revise", "advertise" and the like are the same in both).
_ISE_STEMS = (
    "normal|canonical|organ|recogn|summar|serial|custom|optim|initial|minim|maxim|"
    "priorit|util|real|author|final|sanit|visual|special|standard|synchron|categor|"
    "parameter|parametr|local|memor|token|capital|character|general|stabil|material|"
    "central|random|modern|harmon|item|apolog|emphas|critic|symbol|vector|virtual|"
    "digit|formal|ideal|mobil|equal|external|internal|marginal|anonym|hypothes|quant|"
    "discret|trivial|familiar|legitim|monet|neutral|penal|personal|polar|public|"
    "rational|scrutin|theor|global|lexical|linear|modular|regular|colon|jeopard|"
    "subsid|sympath|fertil|immun|industrial|revital|pressur|compartmental|container|"
    "binar|lemmat|patron|stigmat|vapor|urban|agon|sensit|energ|euphem|fantas|homogen|"
    "hospital|human|hybrid|mechan|metabol|miniatur|moistur|monopol|oxid|plagiar|"
    "popular|pulver|radical|satir|scandal|secular|sensational|steril|terror|vandal"
)

PATTERN = re.compile(
    r"\b(?:"
    + "|".join(
        [
            r"licences?",
            r"licenced",
            r"colour(?:s|ed|ing|ful|less|ize|ise|ized|ised)?",
            r"behaviour(?:s|al)?",
            r"honour(?:s|ed|ing|able)?",
            r"favour(?:s|ed|ing|ite|ites|able)?",
            r"neighbour(?:s|ing|hood)?",
            r"flavour(?:s|ed)?",
            r"humour",
            r"rumour(?:s|ed)?",
            r"endeavour(?:s|ed)?",
            r"labour(?:s|ed)?",
            r"armour",
            r"harbour(?:s|ed)?",
            r"vapour",
            r"odour",
            r"labell(?:ed|ing|er|ers)",
            r"cancell(?:ed|ing)",
            r"modell(?:ed|ing|er|ers)",
            r"travell(?:ed|ing|er|ers)",
            r"levell(?:ed|ing)",
            r"signall(?:ed|ing)",
            r"fuell(?:ed|ing)",
            r"totall(?:ed|ing)",
            r"tunnell(?:ed|ing)",
            r"channell(?:ed|ing)",
            r"marshall(?:ed|ing)",
            r"funnell(?:ed|ing)",
            r"diall(?:ed|ing)",
            r"quarrell(?:ed|ing)",
            r"rivall(?:ed|ing)",
            r"[a-z]*(?:" + _ISE_STEMS + r")is(?:e|es|ed|ing|er|ers|ation|ations|able)",
            # "analyses" is also the plural of "analysis", so only the verb forms are listed.
            r"(?:anal|paral|catal)ys(?:e|ed|ing)",
            r"centres?",
            r"centred",
            r"metres?",
            r"litres?",
            r"fibres?",
            r"theatres?",
            r"calibre",
            r"sombre",
            r"meagre",
            r"spectre",
            r"catalogues?",
            r"catalogued",
            r"artefacts?",
            r"grey(?:s|ed|ish)?",
            r"judgements?",
            r"acknowledgements?",
            r"whilst",
            r"amongst",
            r"learnt",
            r"spelt",
            r"programmes?",
            r"defence",
            r"offence",
            r"pretence",
            r"fulfil(?:s|ment)?",
            r"enrol(?:s|ment)?",
            r"skilful",
            r"wilful",
            r"instalment",
            r"ageing",
            r"focuss(?:ed|ing)",
            r"manoeuvres?",
            r"cheques?",
            r"aeroplanes?",
            r"sceptic(?:al)?",
            r"practis(?:e|es|ed|ing)",
        ]
    )
    + r")\b",
    re.IGNORECASE,  # Colour, colour and _COLOURS alike
)


def tracked_text_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode()
    return [p for p in out.split("\0") if p and not p.startswith(EXEMPT_PREFIXES)]


def words(line: str) -> str:
    """Split identifiers into words so ``brand_colour`` and ``labelColour`` are checked too."""
    return _CAMEL.sub(" ", line.replace("_", " ").replace("-", " "))


_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")


def british_spellings() -> list[str]:
    hits = []
    for rel in tracked_text_files():
        path = ROOT / rel
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue  # binary
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for match in PATTERN.finditer(words(line)):
                hits.append(f"{rel}:{number}: {match.group(0)}")
    return hits


def test_the_pattern_catches_british_and_passes_american_spellings() -> None:
    for word in (
        "licence",
        "Licences",
        "colour",
        "behaviour",
        "labelled",
        "cancelled",
        "normalised",
        "canonicalises",
        "organisation",
        "analyse",
        "centre",
        "honour",
        "favour",
        "catalogue",
        "artefact",
        "grey",
        "modelled",
        "travelled",
        "judgement",
        "whilst",
        "amongst",
        "serialise",
        "customising",
        "brand_colour",
        "labelColour",
        "normalise-name",
        "_COLOURS",
    ):
        assert PATTERN.search(words(word)), word
    for word in (
        "license",
        "licenses",
        "licensed",
        "color",
        "behavior",
        "labeled",
        "canceled",
        "normalized",
        "raise",
        "otherwise",
        "promise",
        "exercise",
        "precise",
        "revised",
        "advertising",
        "catalog",
        "analyze",
        "center",
        "controlled",
        "installed",
        "arising",
        "noise",
        "Raises",
        "compiled",
    ):
        assert not PATTERN.search(words(word)), word


def test_our_text_uses_american_spelling() -> None:
    hits = british_spellings()
    assert not hits, "British spellings (use American English):\n" + "\n".join(hits)
