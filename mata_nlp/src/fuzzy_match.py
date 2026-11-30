"""
Spelling correction, word by word, against this project's own vocabulary.

A typo is a word-level event, so each word is corrected on its own before
matching (correcting whole phrases turned "my leg is red" into `redness in
ear`). The targets are the words of the vocabulary and lexicon; a general
English spellchecker is not used, because it would turn `melena` into
"melon".

Rules:
  * one edit for words up to 11 characters, two for longer words;
  * a transposition ("headcahe" -> "headache") counts as one edit;
  * a word that is already correct English is never changed;
  * a word one edit from two vocabulary words is left alone.

Uses rapidfuzz when installed, otherwise a bounded Damerau-Levenshtein
written here.

Owner: Aljoury.
"""

import gzip
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# Shorter words are left alone: at 4 letters nearly everything is one edit
# from something else ("pain" / "rain" / "pail").
MIN_LEN = 5

# Never corrected: the words the context rules depend on ("mother" must not
# become "other"), plus common words a complaint is built from. The English
# word list below covers most other words.
PROTECTED = {
    # family - ConText reads these
    "mother", "father", "brother", "sister", "daughter", "son", "wife",
    "husband", "child", "children", "baby", "friend", "mum", "mom", "dad",
    "grandmother", "grandfather", "parents", "family", "partner", "aunt",
    "uncle", "cousin", "nephew", "niece",
    # time - ConText reads these
    "today", "tonight", "yesterday", "week", "weeks", "month", "months",
    "year", "years", "night", "nights", "morning", "evening", "day", "days",
    "hour", "minute", "minutes", "ago", "since", "before", "after",
    "recently", "lately", "always", "never", "often", "sometimes", "usually",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "january", "february", "march", "april", "june", "july",
    "august", "september", "october", "november", "december",
    # certainty - ConText reads these
    "worried", "worry", "think", "thought", "wonder", "wondering", "maybe",
    "could", "might", "sure", "unsure", "possibly", "probably", "seems",
    # ordinary words a complaint is built from
    "about", "other", "another", "around", "because", "been", "being",
    "better", "worse", "every", "going", "happens", "having", "hours",
    "little", "makes", "making", "much", "myself", "really", "right",
    "should", "something", "still", "their", "there", "these",
    "thing", "things", "those", "through", "until", "very", "want", "went",
    "were", "what", "when", "where", "which", "while", "would", "please",
    "doctor", "hospital", "clinic", "nurse", "appointment", "medicine",
    "tablet", "tablets", "work", "working", "school", "sleep", "eating",
    "drinking", "walking", "sitting", "standing", "moving", "started",
    "starts", "stopped", "getting", "gotten", "comes", "coming", "goes",
}

try:
    from rapidfuzz.distance import DamerauLevenshtein as _RF
    _BACKEND = "rapidfuzz"
except ImportError:
    _RF = None
    _BACKEND = "stdlib"


def backend():
    return _BACKEND


def _transposed(a, b):
    """
    True when `a` becomes `b` by swapping one pair of adjacent letters.

    "headcahe" -> "headache". Distinguished from a substitution because a
    transposition uses the same letters, so reversing the swap is forced
    rather than guessed - there is nothing to get wrong.
    """
    if len(a) != len(b) or a == b:
        return False
    d = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    return (len(d) == 2 and d[1] == d[0] + 1
            and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]])


def edit_budget(n):
    """One edit, except for long words where two is still safe."""
    if n < MIN_LEN:
        return 0
    return 1 if n <= 11 else 2


def _distance(a, b, cutoff):
    """Damerau-Levenshtein, abandoning the comparison once it passes cutoff."""
    if _RF is not None:
        d = _RF.distance(a, b, score_cutoff=cutoff)
        return d if d <= cutoff else cutoff + 1

    if abs(len(a) - len(b)) > cutoff:
        return cutoff + 1
    prev2 = None
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        best = i
        for j, cb in enumerate(b, 1):
            d = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            # transposition: "ab" -> "ba" is one edit, not two
            if (i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb):
                d = min(d, prev2[j - 2] + 1)
            cur.append(d)
            best = min(best, d)
        if best > cutoff:
            return cutoff + 1
        prev2, prev = prev, cur
    return prev[-1]


def load_english(path=None):
    """
    The English word list (about 74,000 base words from SCOWL, gzipped).

    Used only to leave correct words alone: a word that is already English
    is never "corrected" to a nearby vocabulary word ("climb" -> "limb").
    """
    if path is None:
        path = Path(__file__).resolve().parent.parent / "data" / "english_words.txt.gz"
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return {w.strip() for w in f if w.strip()}
    except Exception:
        return set()


class SpellCorrector:
    """
    correct(word) -> corrected word, or None if it is already known / too far.

    The dictionary of TARGETS is every word in the vocabulary. The list of
    words to LEAVE ALONE is ordinary English.
    """

    def __init__(self, phrases, min_len=MIN_LEN, english=None):
        self.min_len = min_len
        self.english = load_english() if english is None else english
        words = set()
        for p in phrases:
            for w in p.split():
                if len(w) >= 3:
                    words.add(w)
        self.words = words
        self.by_len = {}
        for w in words:
            self.by_len.setdefault(len(w), []).append(w)

    def is_english(self, w):
        """Real word, or a real word with a common ending on it."""
        if w in self.english:
            return True
        for suf in ("s", "es", "ed", "ing", "ly", "er", "est"):
            if w.endswith(suf) and len(w) - len(suf) >= 3:
                if w[: -len(suf)] in self.english:
                    return True
        # Doubled consonant before -ing/-ed. English doubles for a one-syllable
        # stem ("stop" -> "stopping") but not for a longer one ("vomit" ->
        # "vomiting"), so "vomitting" is a typo while "stopping" is correct.
        # Counting vowels is a rough syllable count, and good enough here.
        for suf in ("ing", "ed"):
            if w.endswith(suf) and len(w) - len(suf) >= 4:
                base = w[: -len(suf)]
                if len(base) >= 3 and base[-1] == base[-2] and base[:-1] in self.english:
                    stem = base[:-1]
                    if sum(1 for ch in stem if ch in "aeiou") <= 1:
                        return True      # "stop" -> "stopping", correct

        # Silent e. The word list holds base forms (`give`, not `giving`), and
        # English drops the final e before -ing/-ed, so the e is put back
        # before looking the stem up.
        for suf in ("ing", "ed", "es", "er", "est"):
            if w.endswith(suf) and len(w) - len(suf) >= 2:
                if (w[: -len(suf)] + "e") in self.english:
                    return True

        # y -> ies, the other regular ending the base-form list cannot cover:
        # `grocery` is in the list, `groceries` is not.
        if w.endswith("ies") and len(w) >= 5:
            if (w[:-3] + "y") in self.english:
                return True

        return False

    def correct(self, word):
        w = (word or "").strip()
        if len(w) < self.min_len or w in self.words or w in PROTECTED:
            return None                      # too short, already known, or protected
        if self.is_english(w):
            return None                      # a real word - the user meant it
        budget = edit_budget(len(w))
        if budget == 0:
            return None
        best, best_d = None, budget + 1
        ties = 0
        for length in range(len(w) - budget, len(w) + budget + 1):
            for cand in self.by_len.get(length, ()):
                d = _distance(w, cand, budget)
                if d < best_d:
                    best, best_d, ties = cand, d, 1
                elif d == best_d and cand != best:
                    ties += 1
        if best is None or best_d > budget:
            return None
        if ties > 1:
            return None                      # ambiguous - do not guess

        # The word list has gaps (`box`, `refuse`), so a correct word can
        # still reach this point. Three guards refuse the corrections that
        # would damage one.
        #
        # Guard 1: an inflection is not a typo. Turning a word into another
        # form of itself (`refuse` -> `refuses`) never fixes a spelling.
        for suf in ("s", "es", "d", "ed", "ing", "ies"):
            # A doubled final letter is a typo, not an inflection:
            # "shortnes" -> "shortness" and "hurtss" -> "hurts" are allowed.
            doubling = len(suf) == 1 and w[-1:] == suf
            undoubling = len(suf) == 1 and best[-1:] == suf
            if ((best == w + suf and not doubling)
                    or (w == best + suf and not undoubling)):
                return None
            # The same across a silent e (`giving` / `give`). Each side
            # applies only when there was an e to drop.
            w_e, b_e = w.rstrip("e"), best.rstrip("e")
            if w_e != w and best == w_e + suf:
                return None
            if b_e != best and w == b_e + suf:
                return None

        # Guard 2: never change the first letter. People mistype middles and
        # endings; changing the first letter (`giving` -> `hiving`) can
        # invent a symptom from a correctly spelled word.
        if best[:1] != w[:1]:
            return None

        # Guard 3: no same-length single-letter substitution (`boxes` ->
        # `bones`). Real typos here are dropped or doubled letters, which
        # change the length; a substitution usually turns one real word into
        # another. Transpositions ("headcahe") are still allowed.
        if len(best) == len(w) and best_d == 1 and not _transposed(w, best):
            return None

        return best

    def correct_text(self, text):
        """Return (corrected_text, [(original, correction), ...])."""
        out, changes = [], []
        for w in (text or "").split():
            c = self.correct(w)
            if c:
                out.append(c)
                changes.append((w, c))
            else:
                out.append(w)
        return " ".join(out), changes

