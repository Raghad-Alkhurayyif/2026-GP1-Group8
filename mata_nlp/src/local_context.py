"""
Local context: the ConText algorithm run over the patient rule table.

For every matched symptom it decides one status: present, negated, family
(somebody else's), dependent (somebody the user may be asking for),
historical, or uncertain. Negation and hedges come from normalize.py; the
other axes come from the rules in patient_context_rules.py.

How a rule's scope works:

    FORWARD        applies to symptoms AFTER the trigger, up to the next
                   break                            "my mother has asthma"
    BACKWARD       applies to symptoms BEFORE it    "a fever last week"
    BIDIRECTIONAL  both, within the clause          "last week I had a fever"
    TERMINATE      ends any scope that reaches it   "but now", "the only thing"

Owner: Aljoury.
"""

import re

from normalize import _is_new_assertion, merge, scope_spans
from patient_context_rules import PATIENT_RULES

PRESENT = "present"
NEGATED = "negated"
FAMILY = "family"
HISTORICAL = "historical"
UNCERTAIN = "uncertain"
# Someone the user may be asking on behalf of, usually their child. Kept,
# not dropped; the app asks who the assessment is for.
DEPENDENT = "dependent"

# The rule table speaks ConText's category names; these are ours.
CATEGORY = {
    "FAMILY": FAMILY,
    "HISTORICAL": HISTORICAL,
    "POSSIBLE_EXISTENCE": UNCERTAIN,
    "DEPENDENT": DEPENDENT,
}

# Time expressions that work in both directions: "a fever LAST WEEK" and
# "LAST WEEK I had a fever". The rule table marks them BACKWARD; any trigger
# in this set is treated as bidirectional instead.
BIDIRECTIONAL = {
    "last week", "last weekend", "last month", "last year", "last night",
    "a few days ago", "a week ago", "a month ago", "years ago", "months ago",
    "days ago", "over the weekend", "a couple of days ago", "earlier",
    "last winter", "last summer", "last spring", "last autumn", "last fall",
    # Day words. "since yesterday" stays ongoing via ONGOING_PREFIXES below.
    "yesterday", "last nite",
    "on monday", "on tuesday", "on wednesday", "on thursday", "on friday",
    "on saturday", "on sunday",
}


def _has_present_marker(window):
    """True when `window` states the symptom is current. See DAY_WORDS."""
    w = (window or "").lower()
    return any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", w)
               for p in PRESENT_MARKERS)


# Where any scope stops, on top of the TERMINATE rules in the table. A comma
# counts too: in "a swollen ankle, also I barely slept LAST NIGHT" the time
# belongs to the sleeping, not the ankle.
SENTENCE_BREAKS = {".", ";", ","}
HARD_TERMINATORS = [
    # Conjunctions end a scope, as in ConText: "I was worried it was a chest
    # infection BUT it's just a cough" leaves the cough asserted.
    "but", "however", "although", "except", "instead", "whereas", "rather",
    "but now", "but i do not", "but i am not", "but that stopped",
    "not anymore", "but today", "today i", "now it is", "the only thing",
    "bothering me is", "right now i have", "currently", "now just",
    "i am the one with", "but this",
]

# "not me" corrects WHO the complaint is about and attaches to the clause
# before it across a comma ("My son has a cough, not me."), so these reach
# back past a comma. A time expression does not.
CROSSES_COMMA = {"not me", "not mine", "not myself"}

# Phrases that mean "...and it is over now". They reach back past a comma and
# past "but", which nothing else does: in "i had terrible migraines in high
# school BUT have not had one in years" the "but" continues the same past
# report. None of these phrases can describe a current symptom, so letting
# them cross is safe.
CROSSES_CONTRAST = {
    "have not had one in", "have not had them since", "have not had one since",
    "have not had it since", "have not had any since", "has not happened again",
    "never happened again", "completely cleared", "cleared now",
    "recovered fully", "fully recovered", "and it stopped", "but it stopped",
    "it has healed", "its healed",
}

# Day words are weaker evidence than other time expressions: "yesterday" is
# often about something the person did ("carried boxes YESTERDAY shoulder
# hurts NOW"). A day word is ignored when its scope also contains an explicit
# present marker. "today" is not a marker, because "then fine today" means
# the symptom has resolved.
DAY_WORDS = {"yesterday", "last nite", "on monday", "on tuesday",
             "on wednesday", "on thursday", "on friday", "on saturday",
             "on sunday"}
PRESENT_MARKERS = ("now", "still", "currently", "has been", "have been",
                   "getting", "keeps", "every morning", "every day",
                   "every night", "every time")

# "since last night", "for two weeks", "from yesterday": it started then and
# is still going, so a time expression after one of these is not history.
ONGOING_PREFIXES = ("since", "for the last", "for the past", "for", "over",
                    "from")


# A FAMILY scope ends when the person turns back to themselves: in "my mother
# has asthma and I have a cough" the cough is the user's.
FIRST_PERSON = [" i ", " i am ", " i have ", " my ", " me ", " mine "]


def _tokens(text):
    """[(token, start, end)] over normalised text."""
    return [(m.group(), m.start(), m.end())
            for m in re.finditer(r"[\w'-]+|[,;.]", text)]


# Words that can sit between "my" and the relative without changing who is
# meant: "my ELDERLY mother", "my 6 YEAR OLD son", "my LITTLE girl". Without
# them the rule `my mother` would miss "my elderly mother".
RELATIVE_MODIFIERS = (
    "elderly", "elder", "eldest", "old", "older", "oldest", "young", "younger",
    "youngest", "little", "lil", "baby", "newborn", "infant", "teenage",
    "teenaged", "teen", "adult", "grown", "poor", "dear", "sick", "step",
    "half", "great", "big", "small", "year", "years", "yr", "yrs", "month",
    "months", "week", "weeks", "old-", "yo",
)
_MOD_ALT = "|".join(RELATIVE_MODIFIERS)
# A number, or one of those words, up to four of them in a row.
_MOD_RUN = rf"(?:(?:{_MOD_ALT}|\d{{1,3}})[\s-]+){{0,4}}"


def _rule_pattern(literal):
    """
    The regex for a context rule. Rules that start with a possessive allow a
    short run of modifiers before the relative; everything else is literal.
    """
    for poss in ("my ", "his ", "her ", "their ", "our "):
        if literal.startswith(poss):
            return re.compile(rf"\b{poss.strip()}\s+{_MOD_RUN}"
                              rf"{re.escape(literal[len(poss):])}\b")
    return re.compile(rf"\b{re.escape(literal)}\b")


class LocalContext:
    """
    assess(normalised_text, spans) -> {span_index: status}

    Spans are (start, end) character offsets into the same normalised string.
    """

    def __init__(self, rules=None):
        self.rules = []
        self.terminators = list(HARD_TERMINATORS)
        for literal, category, direction in (rules or PATIENT_RULES):
            if category == "TERMINATE":
                self.terminators.append(literal)
                continue
            cat = CATEGORY.get(category)
            if cat is None:
                continue
            if literal in BIDIRECTIONAL:
                direction = "BIDIRECTIONAL"
            self.rules.append((literal, cat, direction, _rule_pattern(literal)))
        # Longest first, so "my grandmother" beats "my" if both were present.
        self.rules.sort(key=lambda r: -len(r[0]))
        self.n_rules = len(self.rules)

    # ------------------------------------------------------------- boundaries
    def _breaks(self, text):
        """Character positions where a scope must stop."""
        stops = set()
        for tok, s, _e in _tokens(text):
            if tok in SENTENCE_BREAKS:
                stops.add(s)
        for t in self.terminators:
            for m in re.finditer(rf"\b{re.escape(t)}\b", text):
                stops.add(m.start())
        return sorted(stops)

    @staticmethod
    def _next_break(stops, pos):
        for s in stops:
            if s >= pos:
                return s
        return None

    @staticmethod
    def _is_ongoing(text, trigger_start):
        """'since last night' / 'for two weeks' - started then, still going."""
        before = text[:trigger_start].split()
        tail = " ".join(before[-3:])
        return any(tail.endswith(p) or tail == p for p in ONGOING_PREFIXES)

    @staticmethod
    def _list_end(text, pos, stops):
        """
        How far a FAMILY or DEPENDENT scope reaches, continuing through a list.

        In "my mother has a fever, a cough, and a headache" all three are the
        mother's. As with denials, a comma continues the scope while the next
        clause is another list item, and ends it when the clause brings its
        own subject or verb. A full stop, semicolon or hard terminator always
        ends it.
        """
        end = len(text)
        for s in stops:
            if s < pos:
                continue
            sep = text[s:s + 1]
            if sep in (".", ";"):
                return s
            if sep != ",":
                return s          # a hard terminator such as "but"
            nxt = text[s + 1:]
            cut = min([i for i in (nxt.find("."), nxt.find(";")) if i != -1]
                      or [len(nxt)])
            clause = nxt[:cut].split(",")[0].strip()
            if _is_new_assertion(clause):
                return s
        return end

    @staticmethod
    def _prev_break(stops, pos):
        prev = None
        for s in stops:
            if s < pos:
                prev = s
            else:
                break
        return prev

    # ----------------------------------------------------------------- assess
    # A complaint about a relative means different things depending on tense,
    # not on which relative it is:
    #
    #   "my mother HAD night sweats"      -> family history: FAMILY (not used)
    #   "my mother IS suddenly confused"  -> a carer seeking care now:
    #                                        DEPENDENT (ask who it is for,
    #                                        then use it)
    PRESENT_TENSE = (
        "is", "are", "has", "have", "keeps", "keep", "cannot", "can not",
        "will not", "is not", "has not", "seems", "looks", "feels", "gets",
        "started", "began", "woke", "wont", "does not",
        # Participles: "my dad GETTING short of breath" is a current report.
        "being", "getting", "seeming", "looking", "acting", "becoming",
    )
    # An explicit history marker outranks any verb that follows it.
    HISTORY_MARKERS = ("history of", "runs in", "in my family", "used to",
                       "when she was", "when he was", "years ago")

    def _is_carer_report(self, text, trigger_end, scope_end):
        """Present-tense complaint about a relative, rather than family history."""
        window = text[trigger_end:scope_end]
        if any(h in window for h in self.HISTORY_MARKERS):
            return False
        words = window.split()[:6]
        return any(w in self.PRESENT_TENSE for w in words)

    def scopes(self, text):
        """[(start, end, status)] - every region a modifier reaches."""
        stops = self._breaks(text)
        sentence_stops = [i for i in stops if text[i:i + 1] != ","]
        # Sentence enders only: no comma, no conjunction. Used by the phrases
        # in CROSSES_CONTRAST, which continue a past report rather than
        # contrasting with it.
        hard_stops_only = [i for i in stops if text[i:i + 1] in (".", ";")]
        out = []
        for literal, cat, direction, pattern in self.rules:
            for m in pattern.finditer(text):
                if cat == HISTORICAL and self._is_ongoing(text, m.start()):
                    continue
                day_word = literal in DAY_WORDS
                if direction in ("FORWARD", "BIDIRECTIONAL"):
                    if cat in (FAMILY, DEPENDENT):
                        end = self._list_end(text, m.end(), stops)
                    else:
                        end = self._next_break(stops, m.end())
                        end = len(text) if end is None else end
                    this = cat
                    if cat == FAMILY:
                        for fp in FIRST_PERSON:
                            i = text.find(fp, m.end())
                            if i != -1:
                                end = min(end, i)
                        # Only a named relative is ever a carer report.
                        # "runs in my family" and "family history of" name no
                        # one and stay FAMILY whatever follows them.
                        if literal.startswith("my ") and self._is_carer_report(
                                text, m.end(), end):
                            this = DEPENDENT
                    if not (day_word and _has_present_marker(
                            text[m.end():end])):
                        out.append((m.end(), end, this))
                if direction in ("BACKWARD", "BIDIRECTIONAL"):
                    if literal in CROSSES_CONTRAST:
                        bounds = hard_stops_only
                    elif literal in CROSSES_COMMA:
                        bounds = sentence_stops
                    else:
                        bounds = stops
                    start = self._prev_break(bounds, m.start())
                    lo = 0 if start is None else start + 1
                    if not (day_word and _has_present_marker(
                            text[lo:m.start()])):
                        out.append((lo, m.start(), cat))
        return out

    def assess(self, text, spans):
        denied, hedged = [], []
        for s, e, kind in scope_spans(text):
            (denied if kind == "negated" else hedged).append((s, e))
        denied, hedged = merge(denied), merge(hedged)
        mods = self.scopes(text)

        out = {}
        for i, (s, e) in enumerate(spans):
            mid = s + (e - s) // 2

            # `s` and `mid` are bound as defaults so the loop variables are
            # captured safely.
            def covered(a, b, _s=s, _mid=mid):
                return a <= _s < b or a <= _mid < b

            # Experiencer outranks denial: in "My sister had night sweats, but
            # I don't" the true label is FAMILY, not negated.
            if any(c == FAMILY and covered(a, b) for a, b, c in mods):
                out[i] = FAMILY
                continue
            # A denial must cover the START of the span. If it begins inside
            # the span, the negator is part of the phrase itself ("do not feel
            # like myself" is a complaint).
            if any(a <= s < b for a, b in denied):
                out[i] = NEGATED
                continue
            status = PRESENT
            for pref in (FAMILY, DEPENDENT, HISTORICAL, UNCERTAIN):
                if any(c == pref and covered(a, b) for a, b, c in mods):
                    status = pref
                    break
            if status == PRESENT and any(covered(a, b) for a, b in hedged):
                status = UNCERTAIN
            out[i] = status
        return out

