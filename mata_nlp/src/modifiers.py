"""
Severity, onset, duration and progression: the details a yes/no symptom
column cannot hold.

Every one of the 327 columns is a yes/no switch, so "severe stomach pain"
becomes `sharp abdominal pain = 1` and the word "severe" has nowhere to go.
This module finds those words and attaches each one to the nearest symptom,
so later stages can use them as facts:

    `sharp abdominal pain` + severity "high"   (severe, excruciating, ...)
    `diminished vision`    + onset "sudden"
    `fever`                + duration 96 hours  ("for 4 days")

It only reports what the person said. Deciding what a severity word means
for urgency belongs to the triage stage, not here.

Owner: Aljoury.
"""

import re

SEVERITY = "severity"
ONSET = "onset"
DURATION = "duration"
PROGRESSION = "progression"

# (pattern, kind, value). `value` is the normalised reading that later rules
# use; the matched text is kept for showing the user. Severity has only three
# levels (low, moderate, high) because free text supports no finer scale.
PATTERNS = [
    # ---- severity, high -------------------------------------------------
    (r"\bsevere(?:ly)?\b", SEVERITY, "high"),
    (r"\bexcruciating\b", SEVERITY, "high"),
    (r"\bunbearable\b", SEVERITY, "high"),
    (r"\bagonis(?:ing|ed)\b|\bagoniz(?:ing|ed)\b", SEVERITY, "high"),
    (r"\bworst\b.{0,20}\b(?:ever|of my life|pain)\b", SEVERITY, "high"),
    (r"\bthe worst (?:pain|headache|i have ever)\b", SEVERITY, "high"),
    (r"\bcrushing\b", SEVERITY, "high"),
    (r"\bintense\b", SEVERITY, "high"),
    (r"\bextremely\b", SEVERITY, "high"),
    (r"\bkilling me\b", SEVERITY, "high"),
    (r"\bcannot (?:stand|bear|take) (?:it|the pain)\b", SEVERITY, "high"),
    (r"\bdoubled over\b", SEVERITY, "high"),
    (r"\bscreaming\b", SEVERITY, "high"),
    (r"\b10 out of 10\b|\b9 out of 10\b", SEVERITY, "high"),
    # ---- severity, moderate ---------------------------------------------
    (r"\bmoderate(?:ly)?\b", SEVERITY, "moderate"),
    (r"\bquite bad\b|\bpretty bad\b|\breally bad\b", SEVERITY, "moderate"),
    (r"\bbad enough to\b", SEVERITY, "moderate"),
    # ---- severity, low ---------------------------------------------------
    (r"\bmild(?:ly)?\b", SEVERITY, "low"),
    (r"\bslight(?:ly)?\b", SEVERITY, "low"),
    (r"\ba (?:bit|little)\b", SEVERITY, "low"),
    (r"\bnot (?:too|that) bad\b", SEVERITY, "low"),
    (r"\bmanageable\b", SEVERITY, "low"),
    (r"\bbarely\b", SEVERITY, "low"),
    (r"\bniggl(?:e|ing)\b|\bdull\b", SEVERITY, "low"),

    # ---- onset, sudden ---------------------------------------------------
    # "Sudden" changes the urgency of vision loss, weakness, headache and
    # chest pain, and no column can carry it.
    (r"\bsudden(?:ly)?\b", ONSET, "sudden"),
    (r"\ball of a sudden\b", ONSET, "sudden"),
    (r"\bout of nowhere\b", ONSET, "sudden"),
    (r"\bout of the blue\b", ONSET, "sudden"),
    (r"\bcame on (?:fast|quickly|suddenly|within)\b", ONSET, "sudden"),
    (r"\bstarted (?:suddenly|all at once)\b", ONSET, "sudden"),
    (r"\bin an instant\b|\bwithin (?:seconds|minutes)\b", ONSET, "sudden"),
    (r"\bone (?:minute|moment) .{0,30}\bthe next\b", ONSET, "sudden"),
    # ---- onset, gradual --------------------------------------------------
    (r"\bgradual(?:ly)?\b", ONSET, "gradual"),
    (r"\bslowly\b|\bover (?:weeks|months|years)\b", ONSET, "gradual"),
    (r"\bcrept up\b|\bbuilt up slowly\b", ONSET, "gradual"),

    # ---- progression -----------------------------------------------------
    (r"\bgetting worse\b|\bgot worse\b|\bworsening\b", PROGRESSION, "worse"),
    (r"\bspreading\b|\bspread to\b", PROGRESSION, "worse"),
    (r"\bworse (?:than|each|every) (?:yesterday|day|time)\b", PROGRESSION, "worse"),
    (r"\bnot (?:getting )?(?:any )?better\b|\bwill not go away\b",
     PROGRESSION, "persistent"),
    (r"\bstill (?:there|here|going on)\b|\bhas not shifted\b", PROGRESSION, "persistent"),
    (r"\bcomes and goes\b|\bon and off\b|\bin waves\b", PROGRESSION, "intermittent"),
    (r"\bgetting better\b|\beasing (?:off|up)\b|\bimproving\b", PROGRESSION, "better"),
]

_COMPILED = [(re.compile(p), kind, value) for p, kind, value in PATTERNS]

# Duration is parsed into hours, because the number matters: "fever for 2
# days" and "fever for 3 weeks" are different decisions.
_NUMBER = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "a few": 3,
    "couple of": 2, "couple": 2, "several": 4,
}
_UNIT_HOURS = {"hour": 1, "hours": 1, "day": 24, "days": 24,
               "week": 168, "weeks": 168, "month": 720, "months": 720,
               "year": 8760, "years": 8760}

_DURATION = re.compile(
    r"\b(?:for|over|since|in)\s+(?:the\s+(?:past|last)\s+)?"
    r"(\d+|a few|couple of|couple|several|a|an|one|two|three|four|five|six|"
    r"seven|eight|nine|ten)\s+"
    r"(hour|hours|day|days|week|weeks|month|months|year|years)\b")

# "since Monday", "since yesterday": a duration that needs today's date to
# become a number, so only the words are reported (value None).
_SINCE_NAMED = re.compile(
    r"\bsince\s+(yesterday|this morning|last night|monday|tuesday|wednesday|"
    r"thursday|friday|saturday|sunday)\b")


def find(text):
    """
    [{kind, value, text, span}] - every modifier in the normalised text.

    `value` is what a rule should branch on. `text` is what to show the user.
    """
    out = []
    for pattern, kind, value in _COMPILED:
        for m in pattern.finditer(text):
            out.append({"kind": kind, "value": value, "text": m.group().strip(),
                        "span": (m.start(), m.end())})

    for m in _DURATION.finditer(text):
        n_raw, unit = m.group(1), m.group(2)
        n = int(n_raw) if n_raw.isdigit() else _NUMBER.get(n_raw, 1)
        hours = n * _UNIT_HOURS[unit]
        out.append({"kind": DURATION, "value": hours, "text": m.group().strip(),
                    "span": (m.start(), m.end())})

    for m in _SINCE_NAMED.finditer(text):
        out.append({"kind": DURATION, "value": None, "text": m.group().strip(),
                    "span": (m.start(), m.end())})

    # Two patterns can fire on one phrase ("the worst headache" and "worst
    # headache of my life"). Keep the longest reading of each kind so one
    # complaint is not counted twice.
    out.sort(key=lambda d: (-(d["span"][1] - d["span"][0]), d["span"][0]))
    kept = []
    for d in out:
        s, e = d["span"]
        if any(d["kind"] == k["kind"]
               and not (e <= k["span"][0] or s >= k["span"][1])
               for k in kept):
            continue
        kept.append(d)
    kept.sort(key=lambda d: d["span"][0])
    return kept


def attach(mods, symptoms):
    """
    Give each modifier the nearest symptom, by character distance.

    `symptoms` is [(column, (start, end))] in the same coordinates as the text
    the modifiers were found in. A modifier with no symptom within reach keeps
    `column: None` - it is still reported, because "severe" on its own is worth
    showing even when Layer 1 could not place the symptom it described.
    """
    out = []
    for m in mods:
        ms, me = m["span"]
        best = None
        for col, (ss, se) in symptoms:
            gap = 0 if (ms < se and ss < me) else min(abs(ms - se), abs(ss - me))
            if best is None or gap < best[0]:
                best = (gap, col)
        # 60 characters is about one clause; further away, no link is made.
        col = best[1] if best is not None and best[0] <= 60 else None
        out.append({**m, "column": col})
    return out
