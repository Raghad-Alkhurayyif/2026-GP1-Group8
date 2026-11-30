"""
Layer 1: lexicon, compositional and loose matching.

Steps, in order:

  0. spelling   each word is corrected first (fuzzy_match.py), so a
                corrected word can take part in every pass below
  1. exact      the user typed the column name itself          score 1.00
  2. synonym    a phrase from lexicon.csv                      score 0.95
  3. composed   a body site + a sensation from compositional.csv,
                assembled into a column name ("knee" + "swollen")  0.85
  4. loose      every content word of a phrase present, in any order,
                inside one clause (loose_match.py)             score 0.78

Longer phrases are matched first, so "lower abdominal pain" beats
"abdominal pain", and matched text is consumed so it never produces two
symptoms.

Every match is then judged in context (context_assess.py): denied,
somebody else's, past, uncertain, about a dependent, or impossible at the
patient's age. Only a symptom that is asserted, about the user and current
goes into `symptoms`. Wording that names a region but not the exact symptom
("my tummy hurts") becomes a `clarify` question instead of a guess.

Text no pass could place is returned in `unmatched` for Layer 3.

    from layer1_lexicon import Layer1
    Layer1().extract("my tummy is killing me but no fever")

Owner: Aljoury.
"""

import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# The imports below come after the sys.path line above so the sibling
# modules are found from any working directory.
from normalize import normalize, normalize_with_map
from context_assess import ContextAssessor
from normalize import scope_spans
from local_context import (PRESENT, NEGATED, FAMILY, HISTORICAL,
                           UNCERTAIN, DEPENDENT)
from fuzzy_match import SpellCorrector, backend as fuzzy_backend
from loose_match import LooseMatcher
from vocab_utils import (split_compositional, anatomical_root,
                         FAMILY_GENERIC, FAMILY_GLUE, FAMILY_SYNONYMS)
import modifiers as mods_mod
import subject as subject_mod

# Not a context status: the match is real and the patient's age rules it out.
AGE_MISMATCH = "age_mismatch"

SCORE_EXACT = 1.00
SCORE_SYNONYM = 0.95
SCORE_COMPOSED = 0.85

# How a site and a sensation are assembled into a column name. Most are
# "<site> <sensation>", but the qualifier sensations sit before the site.
QUALIFIER_SENSATIONS = {"sharp", "burning"}

# ------------------------------------------- ambiguous single-word phrases
#
# A few lexicon phrases are everyday words whose usual meaning is not medical:
# "my ring barely FITS" is not a seizure, and "wind" and "gas" are usually
# weather and fuel. Such a phrase only counts when the word right before it
# marks a complaint: a having-verb ("i keep having fits"), a quantity word
# ("bad wind"), or, for fit/fits only, a determiner ("a fit"). See _licensed().

HAVING = {"have", "having", "had", "has", "get", "getting", "gets", "got",
          "suffer", "suffers", "suffered", "suffering", "experience",
          "experiences", "experienced"}
# "keep" is not a having-verb here: "i try to keep fit" is exercise.
QUANTITY = {"bad", "awful", "terrible", "painful", "trapped", "excess",
            "excessive", "lots", "loads", "constant", "frequent", "more"}
DETERMINER = {"a", "an", "the", "my", "his", "her", "their", "these",
              "those", "some", "any"}

LICENSED = {
    "fit": HAVING | QUANTITY | DETERMINER,
    "fits": HAVING | QUANTITY | DETERMINER,
    # No determiners: "the wind" and "the gas" are the non-medical senses.
    "wind": HAVING | QUANTITY,
    "gas": HAVING | QUANTITY,
}


class Layer1:
    # use_medspacy stays False in the app; see context_assess.py.
    def __init__(self, data_dir="data", use_fuzzy=True, use_medspacy=False):
        d = Path(data_dir)
        self.data_dir = d
        # Display labels are loaded on first use (see display_label()).
        self._labels = None
        self.vocab = self._load_vocab(d / "vocabulary.csv")
        self.phrases = self._load_lexicon(d / "lexicon.csv")
        self.sites, self.sensations = self._load_compositional(d / "compositional.csv")

        # Every live column name is also an exact phrase, and it always beats
        # a synonym with the same wording ("rectal bleeding" is its own
        # column, not a synonym for `blood in stool`). Column names are
        # normalised like the user's text, so names with commas still match.
        self.shadowed = []
        for col in self.vocab:
            key = normalize(col)
            prior = self.phrases.get(key)
            if prior and prior[0] != col:
                self.shadowed.append((col, prior[0]))
            self.phrases[key] = (col, "exact")

        # Longest first so specific phrases beat the general ones they contain.
        self._ordered = sorted(self.phrases, key=len, reverse=True)
        self._site_ordered = sorted(self.sites, key=len, reverse=True)
        self._sens_ordered = sorted(self.sensations, key=len, reverse=True)

        # Some families have no plain column: there is no `abdominal pain` or
        # `chest pain`, only qualified members. This map lets "chest pain"
        # reach the chest-pain family question. Derived from the vocabulary.
        self.family_roots = self._derive_family_roots()

        # Both fall back to standard-library code if an optional library is
        # missing.
        self.context = ContextAssessor(prefer_medspacy=use_medspacy)
        self.speller = SpellCorrector(self.phrases) if use_fuzzy else None
        self.loose = LooseMatcher(self.phrases)

    def engines(self):
        """Which engines are running (context rules, spelling backend, ...)."""
        return {
            "context": self.context.engine,
            "context_note": self.context.unavailable_reason,
            "context_rules": self.context.rules_note,
            "fuzzy": fuzzy_backend() if self.speller else "off",
            "loose_phrases": len(self.loose.index),
        }

    # ---------------------------------------------------------------- loading
    @staticmethod
    def _rows(path):
        with open(path, newline="", encoding="utf-8-sig") as f:
            yield from csv.DictReader(f)

    def _load_vocab(self, path):
        v = {}
        for r in self._rows(path):
            if r["keep"] != "1" or r["alive"] != "1":
                continue
            v[r["column"]] = {
                "kind": r["kind"],
                "family": r["family"],
                "clarify": r["clarify"],
                "question": r["clarify_question"],
                "rows": int(r["positive_rows"] or 0),
                # Red flags live in the vocabulary, the one list every
                # component reads.
                "red_flag": r.get("red_flag", ""),
                "red_flag_reason": r.get("red_flag_reason", ""),
                "age_min": int(r["age_min"]) if r.get("age_min") else None,
                "age_max": int(r["age_max"]) if r.get("age_max") else None,
            }
        return v

    def _load_lexicon(self, path):
        out = {}
        for r in self._rows(path):
            if r["status"] != "active":
                continue
            out[normalize(r["phrase"])] = (r["column"], r["type"])
        return out

    def _load_compositional(self, path):
        sites, sens = {}, {}
        for r in self._rows(path):
            if r["status"] != "active":
                continue
            p = normalize(r["phrase"])
            (sites if r["part"] == "site" else sens)[p] = r["canonical"]
        return sites, sens

    def _derive_family_roots(self):
        """
        Map (anatomical root, sensation) -> family, for families whose members
        all share one root. Only those families need it: `leg pain` already
        exists as a column, so "my leg hurts" resolves directly.
        """
        by_family = {}
        for col, meta in self.vocab.items():
            fam = meta["family"]
            if not fam:
                continue
            site, sensation = split_compositional(col)
            if site is None:
                continue
            by_family.setdefault(fam, set()).add((anatomical_root(site), sensation))

        roots = {}
        for fam, pairs in by_family.items():
            if len(pairs) == 1:          # every member shares one root
                roots[next(iter(pairs))] = fam
        return roots

    # --------------------------------------------------------------- matching
    def _family_of(self, column):
        return self.vocab.get(column, {}).get("family", "")

    def display_label(self, column):
        """
        The words to show a person for this column, or the column itself.

        A missing or unreadable display_labels.csv falls back to the column
        name, so extraction never depends on the label file.
        """
        if self._labels is None:
            try:
                from vocab_utils import load_display_labels
                self._labels = load_display_labels(self.data_dir / "display_labels.csv")
            except Exception:
                self._labels = {}
        return self._labels.get(column, column)

    def _members(self, family):
        return [c for c, m in self.vocab.items() if m["family"] == family]

    def _compose(self, site, sensation):
        """
        Resolve a site + sensation to ('column', name) or ('family', name).

        A family result means the wording was too vague to pick a member -
        "my tummy hurts" cannot choose between four abdominal pain columns.
        That becomes a clarify, never a guess.
        """
        if sensation in QUALIFIER_SENSATIONS:
            for cand in (f"{sensation} {site} pain", f"{site} {sensation}"):
                if cand in self.vocab:
                    return ("column", cand)
            return None

        cand = f"{site} {sensation}"
        if cand in self.vocab:
            return ("column", cand)

        fam = self.family_roots.get((site, sensation))
        if fam:
            return ("family", fam)
        return None

    def _distinguishing(self, column, family):
        """
        The words that make this member different from its siblings.

        `knee pain` in lower-limb-pain -> {"knee"}: every member ends in
        "pain", so "pain" says nothing. Glue words ("or") are dropped too.
        """
        members = self._members(family)
        if not members:
            return set()
        shared = set.intersection(*(set(m.split()) for m in members))
        return {w for w in set(column.split()) - shared if w not in FAMILY_GLUE}

    @staticmethod
    def _says(words, text):
        low = set(re.findall(r"[a-z]+", text.lower()))
        return any(w in low or w.rstrip("s") in low or w + "s" in low
                   for w in words)

    # Where a qualifier stops counting as part of the same complaint. A comma
    # or a conjunction starts a new one: in "sharp pain in my knee and pain in
    # my belly", the "sharp" belongs to the knee and must not resolve the
    # abdominal family.
    _CLAUSE_BREAK = re.compile(
        r"[,;.!?]|\b(?:and|but|however|although|though|except|yet|instead|"
        r"rather|also|plus|then|while)\b")

    def _qualifier_window(self, text, span):
        """
        The words around a match that could say which family member it is.

        The clause the match sits in, not just the match: in `upper right
        belly pain` only "belly pain" matches, and "upper" sits just outside
        it. The window stops at the nearest clause break on each side, so a
        word from another complaint does not leak in.
        """
        start, end = span
        left = text[:start]
        breaks = [m.end() for m in self._CLAUSE_BREAK.finditer(left)]
        lo = breaks[-1] if breaks else 0
        m = self._CLAUSE_BREAK.search(text, end)
        hi = m.start() if m else len(text)
        return text[lo:hi]

    def _selected_members(self, family, window):
        """
        Members the text has already picked out.

        "my knee is really sore" names the knee, so the app must not ask
        "which part: hip, knee, ankle, foot, or the leg generally?".

        Only members marked `ask` can be picked this way. A family marked
        `always` (chest pain: burning is 61.5% heart attack against 1.8% for
        sharp) is asked about even when the person said which.

        The generic member (`leg pain`) is picked only by a part name from
        FAMILY_SYNONYMS ("calf"), never by its own word: "my leg hurts" is
        the vague case the question is for.
        """
        generic = FAMILY_GENERIC.get(family)
        picked = set()
        for m in self._members(family):
            if self.vocab[m]["clarify"] != "ask":
                continue
            words = set(FAMILY_SYNONYMS.get((family, m), ()))
            if m != generic:
                words |= self._distinguishing(m, family)
            if words and self._says(words, window):
                picked.add(m)
        return picked

    def _already_answered(self, column, family, window):
        return column in self._selected_members(family, window)

    def _denied_members(self, family, denied_text):
        """
        Members the person has already ruled out, so the question does not
        offer them: "my leg hurts, not my knee" is not asked about the knee.
        """
        if not denied_text:
            return set()
        return {m for m in self._members(family)
                if self._says(self._distinguishing(m, family), denied_text)}

    def _licensed(self, phrase, norm, start):
        """
        True unless `phrase` is one of the ambiguous everyday words in
        LICENSED and the word before it does not mark a complaint (see the
        note above LICENSED). Every other phrase passes straight through.
        """
        allowed = LICENSED.get(phrase)
        if allowed is None:
            return True
        before = norm[:start].split()
        # Only the word right before counts; two words would let "my RING
        # barely fits" through.
        if not before:
            return False
        if before[-1] in allowed:
            return True
        # One exception: a quantity phrase ending in "of" ("a LOT OF gas"),
        # but not "the SMELL of gas".
        if (before[-1] == "of" and len(before) >= 2
                and before[-2] in {"lot", "lots", "loads", "plenty", "bit"}):
            return True
        return False

    def extract(self, text, age=None):
        """
        Extract the symptoms in `text` and return the result dict that the
        server sends to the app (keys listed at the end of this method).

        `age` applies the age rules during extraction. The app does not know
        the age yet at this point, so it leaves it out and the server applies
        the rules later through Pipeline.for_age().
        """
        norm, idx_map = normalize_with_map(text)

        # Correct typos before matching, so a corrected word can take part in
        # every pass.
        corrections = []
        if self.speller:
            fixed, corrections = self.speller.correct_text(norm)
            if corrections and len(fixed) == len(norm):
                norm = fixed          # same length: the index map still holds
            elif corrections:
                norm, idx_map = fixed, self._rebuild_map(norm, fixed, idx_map)
        consumed = [False] * len(norm)

        # Matches are collected first and judged in context afterwards, all
        # at once.
        cands = []
        about_dependent = False
        seen_columns = set()

        def free(s, e):
            return not any(consumed[s:e])

        def take(s, e):
            for i in range(s, e):
                consumed[i] = True

        def add(kind, name, span, matched, score, how, assess_span=None):
            # Keyed by (kind, name, span), not by name alone: one column can
            # appear twice in different contexts ("my sister had a headache
            # ... I'm the one with a pounding headache"). The best status per
            # column is chosen after assessment, below.
            key = (kind, name, span)
            if key in seen_columns:
                return
            seen_columns.add(key)
            cands.append({"kind": kind, "name": name, "span": span,
                          "matched": matched, "score": score, "method": how,
                          # Where the context engine judges this match.
                          # Normally the match itself; see pass 3.
                          "assess_span": assess_span or span})

        # --- pass 1 and 2: exact column names and lexicon synonyms ----------
        for phrase in self._ordered:
            if not phrase:
                continue
            for m in re.finditer(rf"(?<!\w){re.escape(phrase)}(?!\w)", norm):
                if not free(m.start(), m.end()):
                    continue
                column, how = self.phrases[phrase]
                if column not in self.vocab:
                    continue
                if not self._licensed(phrase, norm, m.start()):
                    continue
                take(m.start(), m.end())
                add("column", column, (m.start(), m.end()), m.group(),
                    SCORE_EXACT if how == "exact" else SCORE_SYNONYM,
                    "exact" if how == "exact" else "synonym")

        # --- pass 3: compositional, site + sensation within a short window --
        site_hits, sens_hits = [], []
        # A trailing plural is allowed on a body part ("my knuckles hurt").
        # A site only becomes a finding once a sensation pairs with it within
        # 40 characters.
        for p_ in self._site_ordered:
            for m in re.finditer(rf"(?<!\w){re.escape(p_)}s?(?!\w)", norm):
                site_hits.append((m.start(), m.end(), self.sites[p_]))
        for p_ in self._sens_ordered:
            for m in re.finditer(rf"(?<!\w){re.escape(p_)}(?!\w)", norm):
                sens_hits.append((m.start(), m.end(), self.sensations[p_]))

        # Pairing rules:
        #   * each sensation pairs with its nearest site that composes into a
        #     column, so one "pain" does not become six symptoms;
        #   * a site is claimed by one sensation only, so in "pain in my knee
        #     and pain in my belly" the second "pain" moves on to the belly;
        #   * a qualifier ("sharp", "burning") does not cross a clause break,
        #     but a plain sensation does, because people list body parts:
        #     "pain in my legs, arms and hips".
        pairs = []
        claimed = set()
        for ns, ne, sensation in sorted(sens_hits):
            options = sorted(
                (min(abs(ns - se), abs(ss - ne)), ss, se, site)
                for ss, se, site in site_hits
                if min(abs(ns - se), abs(ss - ne)) <= 40)
            for _gap, ss, se, site in options:
                if (ss, se) in claimed:
                    continue
                if (sensation in QUALIFIER_SENSATIONS
                        and self._CLAUSE_BREAK.search(
                            norm, min(ne, se), max(ns, ss))):
                    continue
                # Only claim a site this sensation can compose with ("sharp"
                # + knee is not a column), leaving it free for another.
                if not self._compose(site, sensation):
                    continue
                claimed.add((ss, se))
                pairs.append((ss, se, site, ns, ne, sensation))
                break

        for ss, se, site, ns, ne, sensation in pairs:
            resolved = self._compose(site, sensation)
            if not resolved:
                continue
            kind, name = resolved
            # Skip a column or family an earlier pass already found.
            if any(c["kind"] == kind and c["name"] == name for c in cands):
                continue
            lo, hi = min(ss, ns), max(se, ne)
            if not free(lo, hi) and not (free(ss, se) or free(ns, ne)):
                continue
            take(lo, hi)
            # Judged at the sensation, not the whole site-to-sensation span:
            # in "my knee isnt sore" the negator sits inside that span, and it
            # is the soreness being denied.
            add(kind, name, (lo, hi), norm[lo:hi], SCORE_COMPOSED, "composed",
                assess_span=(ns, ne))

        # --- pass 4: loose, same words in another order ---------------------
        taken = []
        run_s = None
        for i, c in enumerate(consumed):
            if c and run_s is None:
                run_s = i
            elif not c and run_s is not None:
                taken.append((run_s, i))
                run_s = None
        if run_s is not None:
            taken.append((run_s, len(consumed)))

        for lo, hi, column, _phrase, score in self.loose.match(norm, taken):
            if column not in self.vocab:
                continue
            if any(c["name"] == column for c in cands):
                continue              # a tighter pass already found this one
            if not free(lo, hi):
                continue
            take(lo, hi)
            add("column", column, (lo, hi), norm[lo:hi], score, "loose")

        # --- judge every match in context, all at once ----------------------
        statuses = self.context.assess(
            norm, [c["assess_span"] for c in cands],
            original=text, idx_map=idx_map)

        # --- whose finding each match is (see subject.py) -------------------
        # Done before duplicates collapse and before DEPENDENT becomes
        # PRESENT, because "my sister has a fever and I have a fever too"
        # matches one column twice, once per person.
        whose = {}
        for i, c in enumerate(cands):
            st = statuses.get(i, PRESENT)
            who = subject_mod.subject_of(norm, c["span"], st)
            reply = subject_mod.follow_up(norm, c["span"])
            info = whose.setdefault((c["kind"], c["name"]), {
                "subject": None, "reply": None, "denied_subject": None,
                "denied_reply": None, "present_for_other": False})
            if st == NEGATED:
                # A denial says who does NOT have it: in "I don't have a
                # fever but my son does" the fever is the son's.
                info["denied_subject"] = subject_mod.combine(
                    info["denied_subject"], who)
                info["denied_reply"] = info["denied_reply"] or reply
                continue
            asserted = st in (PRESENT, DEPENDENT)
            if asserted and (
                    (who == subject_mod.OTHER and reply == "self_has")
                    or (who == subject_mod.SELF and reply == "other_has")):
                # "my sister has a fever and i have one too"
                who = subject_mod.BOTH
            elif reply:
                info["reply"] = reply
            if st == FAMILY and who == subject_mod.OTHER:
                info["present_for_other"] |= subject_mod.present_for_other(
                    norm, c["span"])
            info["subject"] = subject_mod.combine(info["subject"], who)
        for info in whose.values():
            if info["subject"] is None:
                info["subject"] = info["denied_subject"]
                info["reply"] = info["denied_reply"]
            elif (info["subject"] == subject_mod.OTHER
                  and info["denied_subject"] == subject_mod.SELF):
                info["reply"] = "denied"
            if info["subject"] in (subject_mod.OTHER, subject_mod.BOTH,
                                   subject_mod.UNKNOWN) \
                    or info["reply"] == "other_has":
                # Somebody else has, or may have, one of these findings, so
                # the app should ask who the assessment is for.
                if age is None:
                    about_dependent = True

        # --- one status per column ------------------------------------------
        # If a column matched more than once, keep the strongest claim: the
        # user's own current symptom beats a relative's, a past one or a maybe.
        rank = {PRESENT: 0, DEPENDENT: 1, UNCERTAIN: 2, HISTORICAL: 3,
                FAMILY: 4, AGE_MISMATCH: 5, NEGATED: 6}
        best = {}
        for i, c in enumerate(cands):
            key = (c["kind"], c["name"])
            r = rank.get(statuses.get(i, PRESENT), 9)
            if key not in best or r < best[key][0]:
                best[key] = (r, i)
        keep = {i for _, i in best.values()}
        cands = [c for i, c in enumerate(cands) if i in keep]
        statuses = {n: statuses.get(i, PRESENT)
                    for n, i in enumerate(sorted(keep))}

        # --- sort every match into the output lists -------------------------
        symptoms, negated, clarify, excluded, confirm = [], [], [], [], []
        found_spans = []
        # Everything the person denied, as text, so a family question does not
        # offer an option they already ruled out.
        denied_text = " ".join(
            norm[s:e] for s, e, kind in scope_spans(norm) if kind == "negated")
        for i, c in enumerate(cands):
            status = statuses.get(i, PRESENT)
            # Written about somebody else: keep it and let the app ask who the
            # assessment is for, instead of guessing. A known `age` means the
            # app already knows.
            if status in (DEPENDENT, FAMILY) and age is None:
                about_dependent = True
            if status == DEPENDENT:
                status = PRESENT

            # An age the column cannot apply to (`irritable infant` at 34).
            # Reported in `excluded`, never silently dropped.
            if age is not None and c["kind"] == "column" and status == PRESENT:
                meta = self.vocab.get(c["name"], {})
                lo, hi = meta.get("age_min"), meta.get("age_max")
                if (lo is not None and age < lo) or (hi is not None and age > hi):
                    status = AGE_MISMATCH
            if c["kind"] == "family":
                members = sorted(self._members(c["name"]))
                if status == NEGATED:
                    # Denying the family denies every member of it.
                    for m in members:
                        negated.append({"column": m, "matched_text": c["matched"],
                                        "layer": "lexicon"})
                elif status != PRESENT:
                    # `family` lets subject.py turn these back into one
                    # question if they turn out to be the assessed person's.
                    for m in members:
                        excluded.append({"column": m, "matched_text": c["matched"],
                                         "layer": "lexicon", "status": status,
                                         "family": c["name"]})
                else:
                    left = [m for m in members
                            if m not in self._denied_members(c["name"], denied_text)]
                    if len(left) == 1:
                        # The denial answered the question outright.
                        symptoms.append({"column": left[0],
                                         "matched_text": c["matched"],
                                         "layer": "lexicon", "method": "family",
                                         "score": 0.90})
                        found_spans.append((left[0], c["span"]))
                        continue
                    # The clause may already answer the question ("upper right
                    # belly pain"). Exactly one picked member resolves it; two
                    # only narrow the question.
                    picked = [m for m in self._selected_members(
                        c["name"], self._qualifier_window(norm, c["span"]))
                        if m in left]
                    if len(picked) == 1:
                        symptoms.append({"column": picked[0],
                                         "matched_text": c["matched"],
                                         "layer": "lexicon",
                                         "method": "family-qualified",
                                         "score": 0.90})
                        found_spans.append((picked[0], c["span"]))
                        continue
                    clarify.append({
                        "matched_text": c["matched"],
                        "candidates": picked or left or members,
                        "question": self.vocab[members[0]]["question"],
                        "family": c["name"],
                    })
                    # Modifiers can attach to a family too ("severe" + belly
                    # pain).
                    found_spans.append((c["name"], c["span"]))
                continue

            base = {"column": c["name"], "matched_text": c["matched"],
                    "layer": "lexicon"}
            if status == NEGATED:
                negated.append(base)
            elif status == UNCERTAIN:
                # "I might be getting a cough, or maybe it's just
                # constipation?": not asserted, but worth one yes/no question.
                confirm.append({**base, "status": status,
                                "question": f"Do you have {c['name']}?"})
                excluded.append({**base, "status": status})
            elif status != PRESENT:
                excluded.append({**base, "status": status})
            else:
                fam = self._family_of(c["name"])
                if (fam and self.vocab[c["name"]]["clarify"] in ("always", "ask")
                        and not self._already_answered(
                            c["name"], fam,
                            self._qualifier_window(norm, c["span"]))):
                    cands_ = [m for m in sorted(self._members(fam))
                              if m not in self._denied_members(fam, denied_text)]
                    if len(cands_) == 1:
                        symptoms.append({**base, "method": "family", "score": 0.90})
                        found_spans.append((cands_[0], c["span"]))
                        continue
                    clarify.append({
                        "matched_text": c["matched"],
                        "candidates": cands_ or sorted(self._members(fam)),
                        "question": self.vocab[c["name"]]["question"],
                        "family": fam,
                    })
                    found_spans.append((fam, c["span"]))
                else:
                    symptoms.append({**base, "method": c["method"],
                                     "score": c["score"]})
                    # Where the symptom was found, so a severity or onset
                    # word can attach to the nearest one.
                    found_spans.append((c["name"], c["span"]))

        # Never record a family member and also ask which member it is: a
        # question about a family that is already resolved is dropped.
        resolved_families = {self._family_of(s["column"]) for s in symptoms}
        resolved_families.discard("")
        clarify = [c for c in clarify if c["family"] not in resolved_families]
        # One question per family.
        _asked = set()
        clarify = [c for c in clarify
                   if not (c["family"] in _asked or _asked.add(c["family"]))]

        # Leftover text (two words or more) and its offsets. The offsets let
        # a later layer ask the same context assessor about a fragment.
        _frags = [(f, a, b) for f, a, b in self._fragments(norm, consumed)
                  if len(f.split()) >= 2]
        unmatched = [f for f, _, _ in _frags]
        unmatched_spans = [(a, b) for _, a, b in _frags]
        covered = len(norm) - consumed.count(False)

        # Put the subject label on every finding. A family match lends its
        # label to the members it was expanded into.
        by_column, by_family = {}, {}
        for (kind, name), info in whose.items():
            tag = {"subject": info["subject"]}
            if info["reply"]:
                tag["reply"] = info["reply"]
            if info["present_for_other"]:
                tag["present_for_other"] = True
            if kind == "family":
                by_family[name] = tag
                for m in self._members(name):
                    by_column.setdefault(m, tag)
            else:
                by_column[name] = tag
                fam = self._family_of(name)
                if fam:
                    by_family.setdefault(fam, tag)
        unknown = {"subject": subject_mod.UNKNOWN}
        for group in (symptoms, negated, excluded, confirm):
            for f in group:
                f.update(by_column.get(f["column"], unknown))
        for c in clarify:
            c.update(by_family.get(c["family"], unknown))

        # Plain words for every finding ("head cold" for `coryza`), added as
        # `display`. `column` is kept unchanged, because the model and the
        # measurements key on it.
        for group in (symptoms, negated, excluded, confirm):
            for f in group:
                f["display"] = self.display_label(f["column"])
        for c in clarify:
            c["candidate_displays"] = [self.display_label(m)
                                       for m in c["candidates"]]
        return {
            "text": text,
            "normalized": norm,
            "symptoms": symptoms,
            "negated": negated,
            "excluded": excluded,
            "clarify": clarify,
            # Matched but not asserted: ask the user before using it.
            "confirm": confirm,
            # Severity, onset, duration and progression (modifiers.py).
            "modifiers": mods_mod.attach(mods_mod.find(norm), found_spans),
            # Red flags from the vocabulary. Only asserted symptoms count: a
            # denied or past red flag must not escalate anyone.
            "red_flags": [
                {"column": s["column"], "level": self.vocab[s["column"]]["red_flag"],
                 "reason": self.vocab[s["column"]]["red_flag_reason"],
                 "matched_text": s["matched_text"],
                 "display": self.display_label(s["column"]),
                 "subject": s["subject"]}
                for s in symptoms if self.vocab[s["column"]]["red_flag"]
            ],
            "unmatched": unmatched,
            "unmatched_spans": unmatched_spans,
            # (column, (start, end)) in normalised text for every asserted
            # symptom. Layer 3 uses it to spot two columns over the same words.
            "found_spans": [[c, [s[0], s[1]]] for c, s in found_spans],
            "coverage": round(covered / len(norm), 3) if norm else 0.0,
            "n_found": len(symptoms) + len(negated) + len(clarify) + len(excluded),
            "n_actionable": len(symptoms) + len(clarify) + len(confirm),
            "layers_run": ["lexicon"],
            "context_engine": self.context.engine,
            "corrections": corrections,
            # True when the text is (partly) about someone else: the app asks
            # who the assessment is for.
            "confirm_subject": about_dependent,
        }

    @staticmethod
    def _rebuild_map(old, new, idx_map):
        """
        Re-align the index map after spelling correction changed word
        lengths: each corrected word maps back to where its misspelling
        started in the user's text.
        """
        out, oi = [], 0
        for ow, nw in zip(old.split(), new.split()):
            start = idx_map[min(oi, len(idx_map) - 1)] if idx_map else 0
            if out:
                out.append(start)
            out.extend([start] * len(nw))
            oi += len(ow) + 1
        return out

    @staticmethod
    def _fragments(norm, consumed):
        """Unconsumed runs of text, as (fragment, start, end)."""
        out, buf, start = [], [], None
        for i, ch in enumerate(norm):
            if consumed[i]:
                if buf:
                    out.append(("".join(buf).strip(), start, i))
                    buf, start = [], None
            else:
                if start is None:
                    start = i
                buf.append(ch)
        if buf:
            out.append(("".join(buf).strip(), start, len(norm)))
        return [(f, s, e) for f, s, e in out if f]

