"""
Shared vocabulary facts and helpers used by the matcher at runtime:
how a column name splits into body site + sensation, the display labels,
and the tables that drive the body-part family questions.

Owner: Aljoury.
"""

import csv
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

# The sensations a column name can end with, longest first so that
# "stiffness or tightness" is tried before "sore" would match inside it.
SENSATIONS = [
    "stiffness or tightness",
    "cramps or spasms",
    "lump or mass",
    "swelling",
    "weakness",
    "numbness",
    "bleeding",
    "redness",
    "burning",
    "discharge",
    "itch",
    "pain",
    "sore",
]

# Words that narrow a body site without changing which part of the body it
# is: "upper abdominal" and "sharp abdominal" are both the abdomen.
QUALIFIERS = {"sharp", "burning", "upper", "lower", "low"}


def split_compositional(name):
    """
    Return (body_site, sensation) if the column is site + sensation, else
    (None, None).

        "knee swelling"        -> ("knee", "swelling")
        "lower abdominal pain" -> ("lower abdominal", "pain")
        "fever"                -> (None, None)
    """
    for s in SENSATIONS:
        if name.endswith(" " + s):
            return name[: -len(s)].strip(), s
    return None, None


def anatomical_root(site):
    """Drop qualifier words so 'upper abdominal' and 'sharp abdominal' share a root."""
    toks = [t for t in site.split() if t not in QUALIFIERS]
    return " ".join(toks) if toks else site


def load_display_labels(path=None):
    """{column: plain words to show the user}, from data/display_labels.csv."""
    path = path or DATA / "display_labels.csv"
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            out[r["column"]] = r["display"]
    return out


# ------------------------------------------------ body-part family questions
#
# A family is a group of columns for one region, such as lower-limb pain
# (hip, knee, ankle, foot, leg). When the user names only the region, the app
# asks which part. The tables below stop it asking when the user already
# said which part.

# The member that names the whole region rather than a part of it. "my leg
# hurts" stays a question; "my knee hurts" does not.
FAMILY_GENERIC = {
    "lower-limb-pain": "leg pain",
    "upper-limb-pain": "arm pain",
}

# Words that never tell one family member from another, so `foot or toe
# pain` does not count "or" as distinguishing.
FAMILY_GLUE = {"or", "and", "of", "the", "a", "in", "pain", "ache"}

# Body parts a member covers but is not named after: the heel is part of
# `foot or toe pain`, the calf of `leg pain`. Naming one of these answers the
# family question, including for the generic member ("my calf hurts" is not
# vague). Single words only, because the matcher tests word membership.
# `groin` is left out on purpose: `groin pain` is a column of its own.
# Each word must also be a site the compositional matcher knows, or there is
# no match for it to resolve.
FAMILY_SYNONYMS = {
    ("lower-limb-pain", "foot or toe pain"):
        {"heel"},
    ("lower-limb-pain", "leg pain"):
        {"calf", "calves", "shin", "thigh"},
    ("lower-limb-pain", "knee pain"):
        {"kneecap"},
    ("upper-limb-pain", "hand or finger pain"):
        {"thumb", "knuckle"},
    ("upper-limb-pain", "arm pain"):
        {"forearm"},
}
