"""
Text normalisation and negation scope (Layer 1).

normalize() lowercases the text, expands contractions, fixes common
misspellings, collapses stretched letters ("sooo" -> "so") and removes
punctuation except the clause separators , ; . which are kept as their own
tokens. It does not stem or lemmatise, because the vocabulary depends on
differences such as "burning" against "burn".

scope_spans() finds which parts of a sentence sit inside a denial ("no
fever") or a hedge ("not sure if I am dizzy"), so the matcher can mark a
symptom as denied or uncertain instead of present.

Owner: Aljoury.
"""

import re

# ----------------------------------------------------------- word tables

CONTRACTIONS = {
    "can't": "cannot", "cant": "cannot", "won't": "will not",
    "don't": "do not", "dont": "do not", "doesn't": "does not",
    "doesnt": "does not", "didn't": "did not", "didnt": "did not",
    "isn't": "is not", "isnt": "is not", "aren't": "are not",
    "arent": "are not", "wasn't": "was not", "wasnt": "was not",
    "weren't": "were not", "werent": "were not",
    "hasn't": "has not", "hasnt": "has not", "haven't": "have not",
    "havent": "have not", "hadn't": "had not", "hadnt": "had not",
    "wont": "will not",
    # "couldn't get the words out" must reach `difficulty speaking`, a red
    # flag, so the modal forms are expanded too.
    "couldn't": "could not", "couldnt": "could not",
    "shouldn't": "should not", "shouldnt": "should not",
    "wouldn't": "would not", "wouldnt": "would not",
    "mustn't": "must not", "mustnt": "must not",
    "needn't": "need not", "neednt": "need not",
    "ain't": "is not", "aint": "is not",
    "i'm": "i am", "im": "i am", "i've": "i have", "ive": "i have",
    "i'd": "i would", "i'll": "i will",
    "it's": "it is", "its'": "it is", "there's": "there is",
    "theres": "there is", "that's": "that is", "thats": "that is",
    "what's": "what is", "whats": "what is", "who's": "who is",
    "he's": "he is", "hes": "he is", "she's": "she is",
    "they're": "they are", "theyre": "they are", "we're": "we are",
    "were'": "we are", "you're": "you are", "youre": "you are",
    "they've": "they have", "theyve": "they have",
    "we've": "we have", "you've": "you have", "youve": "you have",
    "they'd": "they would", "we'd": "we would", "he'd": "he would",
    "she'd": "she would", "you'd": "you would", "it'd": "it would",
    "let's": "let us", "lets": "let us",
}

# Common misspellings seen in consumer health text.
SPELLING = {
    "diarrhoea": "diarrhea", "diarhea": "diarrhea", "diarrhea": "diarrhea",
    "nauseos": "nauseous", "nauseus": "nauseous", "nausious": "nauseous",
    "stomache": "stomach", "stomac": "stomach", "stomak": "stomach",
    "headach": "headache", "headeche": "headache",
    "feaver": "fever", "feever": "fever", "temprature": "temperature",
    "breathe": "breath", "breathless": "breathless",
    "vommiting": "vomiting", "vomitting": "vomiting",
    "tireness": "tiredness", "tiredness": "tired",
    "disy": "dizzy", "dizzyness": "dizziness",
    "coff": "cough", "coughf": "cough",
    "payne": "pain", "paine": "pain",
    "swolen": "swollen", "swollan": "swollen",
    "acheing": "aching", "akeing": "aching",
}

# ------------------------------------------------------------ negators

# Phrases that deny what follows them.
NEGATORS = [
    "no", "not", "never", "without", "denies", "denied", "free of",
    "do not have", "does not have", "did not have", "have not had",
    "has not had", "had not had", "cannot say i have", "nothing like",
    "have not noticed", "did not notice", "have not thrown up",
]

# Denials that need a pattern because a belief verb can sit between the
# negator and its target: "I don't THINK I've had a fever".
REGEX_NEGATORS = [
    r"do not (?:think|believe|feel like|reckon) (?:i )?(?:have|had|have had)",
    r"have not (?:really )?(?:noticed|had|felt|seen)",
    r"(?:there|that) (?:is|has been|was) (?:really )?no",
]

# Negators that only soften: "not exactly dizzy but close" means nearly
# dizzy. They mark the span UNCERTAIN, so the symptom is asked about rather
# than denied. They are handled here, before plain negators, because most of
# them contain "not" and would otherwise be read as a flat denial.
HEDGED_NEGATORS = ["not exactly", "not really", "not sure if i have",
                   "i would not say",
                   "not sure if", "cannot tell if", "cannot tell whether",
                   "do not know if", "do not know whether", "idk if",
                   "idk whether", "no idea if", "cannot work out if",
                   "hard to tell if", "cannot decide if"]

# A denial stops at these: they introduce what the person DOES have.
HARD_STOPS = [
    "but", "however", "although", "though", "except", "apart from",
    "and i do have", "yet", "just", "only", "instead", "rather",
    "mainly", "mostly",
]

# A new subject usually starts a new complaint ("no fever and MY head
# hurts"), but only when a verb follows it. In "no swelling of my lips or
# trouble breathing" the "my" is inside one noun phrase and both are denied.
SUBJECT_STOPS = [" my ", " i ", " he ", " she ", " it ", " we ", " they "]

# "not" after a modal denies an ability, not a symptom:
#   "couldn't get the words out"  -> HAS difficulty speaking
#   "haven't vomited"             -> does NOT have vomiting
MODALS = {"could", "would", "will", "shall", "should", "must", "can",
          "might", "may", "cannot"}

# A negator followed by one of these denies that a treatment helped, not the
# symptom: "it doesn't seem to relieve that pain" still has the pain. A false
# denial is worse than a miss, because it becomes an explicit 0 in the
# feature vector.
EFFICACY_AFTER = re.compile(
    r"^\W*(?:seem(?:s|ed)?\s+to\s+|appear(?:s|ed)?\s+to\s+|really\s+)?"
    r"(?:relieve|reliev\w+|help|help\w+|ease|eas\w+|touch|touch\w+|"
    r"work|work\w+|reduce|reduc\w+|improve|improv\w+|fix|fix\w+|"
    r"cure|cur\w+|settle|settl\w+|stop|stop\w+|"
    r"do\s+anything|do\s+a\s+thing|make\s+any\s+difference)\b",
    re.I)

# Words that mark a clause as a new statement rather than one more item in a
# denied list. See _is_new_assertion().
NEW_SUBJECTS = {"my", "i", "he", "she", "it", "we", "they", "the", "this",
                "that", "there", "his", "her", "their", "mom", "mother",
                "dad", "father", "sister", "brother", "son", "daughter"}
CLAUSE_VERBS = {"is", "are", "was", "were", "have", "has", "had", "do",
                "does", "did", "am", "feel", "feels", "felt", "hurts",
                "hurt", "keeps", "keep", "started", "get", "gets", "got",
                "been", "being", "will", "would", "can", "cannot", "could"}

# A retraction takes back what was just said and sits AFTER the symptom:
# "I thought I had nausea after meals, but actually I don't." Its scope runs
# backwards to the start of the sentence.
RETRACTIONS = [
    "that has not happened", "that did not happen", "it never happened",
    "that has not been happening", "but that has not happened",
    "but that did not happen",
    "but actually i do not", "actually i do not", "but i do not",
    "but actually i am not", "actually i am not",
    "but actually i have not", "actually i have not",
    "but actually no", "but i was wrong", "turns out i do not",
    "but that was wrong",
]

# Words, plus , ; . as separate tokens. The separators are kept because they
# mark clause ends: "no fever, my head hurts" must not deny the headache.
_TOKEN = re.compile(r"[\w'-]+|[,;.]")

# Three or more of the same letter is emphasis, not spelling ("sooo").
_STRETCH = re.compile(r"(.)\1{2,}")


# -------------------------------------------------------- normalisation

def destretch(word: str) -> str:
    """'sooo' -> 'so', 'ahhhh' -> 'ah', 'paiiin' -> 'pain'."""
    return _STRETCH.sub(r"\1", word)


def normalize(text: str) -> str:
    """
    The normalised form of `text` (see the module docstring).

    Applied to the user's text and to every lexicon phrase and column name,
    so both sides of a match are always written the same way.
    """
    return normalize_with_map(text)[0]


def normalize_with_map(text: str):
    """
    Return (normalised_text, index_map), where index_map[i] is the position
    in the ORIGINAL text that normalised character i came from. The map lets
    a match found in normalised text be traced back to the user's words.
    """
    if not text:
        return "", []

    out, idx = [], []
    for m in _TOKEN.finditer(text):
        raw = m.group().lower()
        tok = CONTRACTIONS.get(raw, raw)
        if tok == raw:
            squashed = destretch(raw)
            if squashed != raw:
                tok = CONTRACTIONS.get(squashed, squashed)
        tok = " ".join(SPELLING.get(w, w) for w in tok.split())
        if not tok:
            continue
        if out:
            out.append(" ")
            idx.append(m.start())
        out.append(tok)
        idx.extend([m.start()] * len(tok))
    return "".join(out), idx


_WORDCHAR = re.compile(r"[\w'-]")


def to_original_span(idx_map, start, end, original):
    """
    Translate a span in normalised coordinates back into the original text.

    The map points at the start of each source token, so the end is extended
    to the end of the last word instead of stopping mid-word.
    """
    if not idx_map or not original:
        return 0, 0
    last = len(idx_map) - 1
    s = idx_map[min(max(start, 0), last)]
    e = idx_map[min(max(end - 1, 0), last)]
    while e < len(original) and _WORDCHAR.match(original[e]):
        e += 1
    return s, max(e, s + 1)


# --------------------------------------------------------- denial scope

WORD_CAP = 12          # longest a denial may reach, as a backstop


def _clauses(text, start):
    """
    Split text[start:] into (clause_text, abs_start, abs_end, separator) at
    the , ; . tokens that normalisation kept.
    """
    out = []
    buf_start = start
    toks = list(re.finditer(r"[,;.]", text))
    seps = [m for m in toks if m.start() >= start]
    for m in seps:
        out.append((text[buf_start:m.start()].strip(), buf_start, m.start(),
                    m.group()))
        buf_start = m.end()
    if buf_start < len(text):
        out.append((text[buf_start:].strip(), buf_start, len(text), ""))
    return out


def _is_new_assertion(clause: str) -> bool:
    """
    After a comma, is this a new statement or one more item in a list?

    "not dizziness, nausea, or sensitivity to light"  -> list, keep denying
    "no fever, my head hurts"                         -> new statement, stop

    A clause with its own subject or verb is a new statement; a bare noun
    phrase is a list item.
    """
    toks = clause.split()
    if not toks:
        return True
    if toks[0] in NEW_SUBJECTS:
        return True
    if any(t in CLAUSE_VERBS for t in toks[:4]):
        return True
    if any(t in NEW_SUBJECTS for t in toks[:3]):
        return True
    return False


def _starts_new_clause(after_subject: str) -> bool:
    """
    A subject word begins a new clause only if a verb follows it closely.

    "my head HURTS"                -> yes, a new claim
    "my lips or trouble breathing" -> no, still the same noun phrase
    """
    return any(t in CLAUSE_VERBS for t in after_subject.split()[:4])


def _scope_end(text: str, start: int, subject_stops: bool = True) -> int:
    """
    Where the denial that begins at `start` stops.

    subject_stops=False is used for hedges. A hedge is normally followed by
    its own subject ("not sure if I am dizzy"), so stopping at that subject
    would leave nothing in scope.
    """
    rest = text[start:]

    # A hard stop or a new subject ends it immediately, wherever it falls.
    end_rel = len(rest)
    for stop in HARD_STOPS:
        m = re.search(rf"\b{re.escape(stop)}\b", rest)
        if m:
            end_rel = min(end_rel, m.start())
    for stop in (SUBJECT_STOPS if subject_stops else []):
        i = 0
        while True:
            i = rest.find(stop, i)
            if i == -1:
                break
            if _starts_new_clause(rest[i + len(stop):]):
                end_rel = min(end_rel, i)
                break
            i += len(stop)
    hard_end = start + end_rel

    # Walk clause by clause, continuing through a comma-separated list.
    # `reach` grows from `start`, so a full stop always ends the denial.
    reach = start
    for clause, c_start, c_end, sep in _clauses(text, start):
        if c_start >= hard_end:
            break
        if c_start > start and _is_new_assertion(clause):
            break
        reach = min(max(reach, c_end), hard_end)
        # A denial never carries across a semicolon or a full stop.
        if sep in (".", ";"):
            break
    reach = max(reach, start)

    # Backstop, so a sentence with no punctuation cannot run away.
    words = text[start:reach].split()
    if len(words) > WORD_CAP:
        capped = " ".join(words[:WORD_CAP])
        reach = start + text[start:reach].find(capped) + len(capped)
    return reach


def _retraction_spans(text):
    """
    Spans denied by a retraction ("..., but actually I don't.").

    The scope runs back to the previous full stop or semicolon, not the
    previous comma, because the comma is what separates the retraction from
    the claim. A retraction only counts when nothing follows it: "but I
    don't have a fever" names what is denied and is an ordinary forward
    negation.
    """
    spans = []
    for pat in RETRACTIONS:
        for m in re.finditer(rf"\b{re.escape(pat)}\b", text):
            tail = text[m.end():].strip(" .;,")
            if tail:
                continue              # something follows: a normal negation
            back = max(text.rfind(".", 0, m.start()),
                       text.rfind(";", 0, m.start()))
            spans.append((back + 1 if back != -1 else 0, m.start()))
    return spans


def scope_spans(text: str):
    """
    Return [(start, end, kind)] where kind is "negated" or "uncertain".

    Hedges produce "uncertain" so that "not exactly dizzy" softens the
    symptom instead of deleting it.
    """
    out, triggers = [], []
    for neg in HEDGED_NEGATORS:
        for m in re.finditer(rf"\b{re.escape(neg)}\b", text):
            triggers.append((m.start(), m.end()))
            out.append((m.end(),
                        _scope_end(text, m.end(), subject_stops=False),
                        "uncertain"))

    for pat in REGEX_NEGATORS:
        for m in re.finditer(pat, text):
            if EFFICACY_AFTER.match(text[m.end():m.end() + 40]):
                continue          # denying that it HELPED, not the symptom
            out.append((m.end(), _scope_end(text, m.end()), "negated"))

    for neg in NEGATORS:
        for m in re.finditer(rf"\b{re.escape(neg)}\b", text):
            # The "not" inside a hedge such as "not exactly" was handled above.
            if any(ts <= m.start() < te for ts, te in triggers):
                continue
            before = text[:m.start()].split()
            if before and before[-1] in MODALS:
                continue              # "could not get the words out" - ability
            if EFFICACY_AFTER.match(text[m.end():m.end() + 40]):
                continue          # denying that it HELPED, not the symptom
            out.append((m.end(), _scope_end(text, m.end()), "negated"))

    for s, e in _retraction_spans(text):
        out.append((s, e, "negated"))
    return out


def merge(spans):
    """Merge overlapping (start, end) spans into one sorted list."""
    if not spans:
        return []
    spans = sorted(spans)
    out = [list(spans[0])]
    for s, e in spans[1:]:
        if s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [tuple(x) for x in out]
