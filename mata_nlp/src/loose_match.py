"""
Loose matching (Layer 1, pass 4): the words of a lexicon phrase in a
different order, or with other words between them.

    phrase "swollen tonsils"   text "my tonsils look swollen and red"
    phrase "heart racing"      text "my heart keeps racing for no reason"
    phrase "heavy periods"     text "my periods are really heavy now"

Writing a lexicon entry for every word order is endless, so this pass
matches the SET of content words inside a short window instead. Guards that
keep it from over-matching:

  * every content word of the phrase must be present;
  * they must fall inside a window scaled to the phrase length;
  * one-word phrases are skipped (the exact pass already covers them);
  * the window may not cross a clause break (, ; .);
  * the window may not contain a denial word the phrase itself lacks;
  * a phrase made only of everyday words is never matched loosely
    (see GENERIC_WORDS).

Light suffix stripping is applied here only, so "itchy" meets "itches",
while the exact pass stays strict.

Owner: Aljoury.
"""

# Kept short on purpose: dropping too much turns a two-word phrase into a
# one-word one, which is then skipped.
STOPWORDS = {
    "my", "the", "a", "an", "is", "are", "am", "was", "were", "i", "in", "of",
    "and", "to", "it", "its", "has", "have", "had", "been", "be", "that",
    "this", "for", "with", "on", "at", "when", "so", "very", "really", "me",
    "or", "any", "some", "there", "here", "ive", "im",
    # Possessives, so "tugging at HIS ear" meets "tugging at HER ear".
    "his", "her", "their", "your", "our", "hers", "theirs",
    # Filler, so "spotting while pregnant" meets "spotting and im 10 weeks
    # pregnant".
    "while", "during", "lately", "constantly", "quite",
    "about", "every", "all",
    # "lot" and "bit" are NOT here: they carry quantity, and dropping "lot"
    # made "drinking a lot of water" match "I can still drink water".
}

# A loose match may not reach across these, because words from two clauses
# belong to two different complaints.
CLAUSE_BREAKS = {",", ";", "."}

# Nor may it swallow a denial word that its own phrase does not contain.
NEGATORS_IN_TEXT = {"no", "not", "cannot", "never", "without", "nothing"}

SCORE_LOOSE = 0.78

# Everyday words with no clinical meaning on their own. A phrase whose
# content words are ALL in this set is not matched loosely, because its
# meaning depends on the words being next to each other: `seeing things`
# would match "can you see the last thing i typed". A phrase with at least
# one body or symptom word (`heavy periods`, `hearing voices`) is kept.
# Exact matching is unaffected: "i am seeing things" still matches exactly.
GENERIC_WORDS = {
    # Perception and cognition verbs.
    "see", "saw", "look", "watch", "hear", "listen", "feel", "think", "know",
    "notice", "seem", "sound", "tell", "say", "ask", "wonder",
    # Action verbs.
    "go", "goe", "come", "get", "got", "make", "take", "put", "give", "keep",
    "let", "turn", "do", "doe", "did", "use", "want", "need", "try", "start",
    "stop", "happen", "bother", "last", "stay",
    # Nouns and adverbs with no clinical content.
    "thing", "stuff", "bit", "time", "day", "way", "kind", "sort", "lot",
    "down", "up", "out", "off", "over", "back", "away", "around", "again",
    "much", "many", "more", "most", "less", "well", "better", "worse",
    "good", "bad", "fine", "okay", "ok", "normal", "weird", "funn", "odd",
    "strange", "right", "left", "little", "big", "small", "long", "short",
    "new", "old", "same", "other", "next", "first", "today", "now",
}


def loose_unsafe(phrase):
    """True when every content word of `phrase` is generic (see above)."""
    cw = [stem(w) for w in content_words(phrase)]
    return bool(cw) and all(w in GENERIC_WORDS for w in cw)


def stem(word):
    """Strip one common suffix, if what is left is still a real-looking word."""
    w = word
    for suf in ("ing", "es", "ed", "s", "y"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)]
    return w


def content_words(phrase):
    """The words of `phrase` that are not STOPWORDS."""
    return [w for w in phrase.split() if w not in STOPWORDS]


class LooseMatcher:
    def __init__(self, phrases):
        """`phrases` maps a normalised phrase -> (column, kind)."""
        self.index = []           # (stem set, phrase, column, n content words, own negator)
        self.refused = []         # phrases refused by the generic-words rule
        for p, (col, _kind) in phrases.items():
            cw = content_words(p)
            if len(cw) < 2:
                continue
            # Kept as a list so the refused phrases can be inspected.
            if loose_unsafe(p):
                self.refused.append((p, col))
                continue
            stems = frozenset(stem(w) for w in cw)
            if len(stems) < 2:    # e.g. "aches and aching" collapses to one
                continue
            own_neg = bool(set(p.split()) & NEGATORS_IN_TEXT)
            self.index.append((stems, p, col, len(cw), own_neg))
        # Longest first: a 3-word phrase is more specific than a 2-word one.
        self.index.sort(key=lambda r: -r[3])

    def match(self, text, taken=None):
        """
        Find loose matches in `text`, skipping character ranges in `taken`.

        Returns [(start, end, column, phrase, score)] with no two results
        overlapping, longest phrase first.
        """
        words, pos = [], []
        i = 0
        for w in text.split():
            i = text.index(w, i)
            words.append(w)
            pos.append((i, i + len(w)))
            i += len(w)
        stems = [stem(w) for w in words]
        where = {}
        for idx, s in enumerate(stems):
            where.setdefault(s, []).append(idx)

        used = [False] * len(words)
        if taken:
            for idx, (s, e) in enumerate(pos):
                if any(not (e <= ts or s >= te) for ts, te in taken):
                    used[idx] = True

        out = []
        for want, phrase, column, n, own_neg in self.index:
            if not all(s in where for s in want):
                continue
            hit = self._tight_window(want, where, n, used, words, own_neg)
            if hit is None:
                continue
            lo_i, hi_i = hit
            for k in range(lo_i, hi_i + 1):
                used[k] = True
            out.append((pos[lo_i][0], pos[hi_i][1], column, phrase, SCORE_LOOSE))
        return out

    @staticmethod
    def _tight_window(want, where, n, used, words=None, own_neg=False):
        """
        Pick one position per wanted stem so the span is as short as possible,
        and reject it if the words are too far apart to be one complaint.
        """
        limit = max(6, 2 * n + 3)
        options = [sorted(p for p in where[s] if not used[p]) for s in want]
        if any(not o for o in options):
            return None

        # Anchor on the rarest stem, then take the nearest occurrence of each
        # other stem. Good enough for phrases of two to five words.
        anchor_i = min(range(len(options)), key=lambda k: len(options[k]))
        best = None
        for a in options[anchor_i]:
            picked = [a]
            for k, opt in enumerate(options):
                if k == anchor_i:
                    continue
                picked.append(min(opt, key=lambda p: abs(p - a)))
            lo, hi = min(picked), max(picked)
            if hi - lo + 1 > limit:
                continue
            if words is not None:
                span = words[lo:hi + 1]
                if any(w in CLAUSE_BREAKS for w in span):
                    continue          # the words sit in two different clauses
                if not own_neg and any(w in NEGATORS_IN_TEXT for w in span):
                    continue          # a denial got swallowed into the match
            if best is None or (hi - lo) < (best[1] - best[0]):
                best = (lo, hi)
        return best
