"""
Context assessment: is a matched symptom asserted, about the user, and
happening now?

The four ConText axes:

    negation     "no fever"                    -> not present
    experiencer  "my mother has asthma"        -> not the user
    temporality  "I had a fever last week"     -> not now
    certainty    "I was worried it was a flu"  -> not asserted

All four are decided by local_context.py over this project's patient rule
table. That is the only engine the app uses.

medspaCy's ConText can be switched on for comparison (prefer_medspacy=True).
It was compared and not adopted: its negation carries across commas, as
clinical notes need, so "no fever, my head hurts" denied the headache, and
it marked an emergency red flag as historical because of a time expression
three clauses away. When it is switched on it may only make a verdict
stricter, never clear one.

Only a symptom that is asserted, about the user and current becomes a
positive feature.

Owner: Aljoury.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from local_context import (LocalContext, PRESENT, NEGATED, FAMILY,
                           HISTORICAL, UNCERTAIN)


class ContextAssessor:
    """
    assess(normalised_text, spans) -> {span_index: status}

    `spans` is a list of (start, end) character offsets into the SAME string
    that was passed as `normalised_text`.
    """

    # The local rules are the default and the only engine the app uses, so
    # the result never depends on whether an optional package is installed.
    # Every reported figure was measured on them.
    def __init__(self, prefer_medspacy=False):
        self.engine = "rules"
        self._nlp = None
        self.local = LocalContext()
        if prefer_medspacy:
            self._try_medspacy()

    # ------------------------------------------------------------------ setup
    def _try_medspacy(self):
        """
        Load a minimal medspaCy pipeline (tokenizer, sentence splitter and
        ConText) for comparison. Matching stays in Layer 1.
        """
        try:
            import spacy
            # The import registers medspaCy's spaCy components, so it is
            # needed even though nothing calls it directly.
            import medspacy  # noqa: F401
            from medspacy.context import ConText
        except Exception as exc:          # not installed, or a version mismatch
            self._why = f"{type(exc).__name__}: {exc}"
            return

        try:
            try:
                nlp = spacy.load("en_core_web_sm", disable=["ner", "lemmatizer"])
            except OSError:
                # No model downloaded; a blank pipeline still tokenises.
                nlp = spacy.blank("en")
            if "sentencizer" not in nlp.pipe_names and not nlp.has_pipe("parser"):
                nlp.add_pipe("sentencizer")
            self._context = ConText(nlp)
            self.custom_rules = 0
            try:
                from medspacy.context import ConTextRule
                from patient_context_rules import build
                rules = build(ConTextRule)
                self._context.add(rules)
                self.custom_rules = len(rules)
            except Exception as exc:
                # The default clinical rules still load; they just will not
                # fire on patient wording.
                self._rules_error = f"{type(exc).__name__}: {exc}"
            self._nlp = nlp
            self.engine = "medspacy"
        except Exception as exc:
            self._why = f"{type(exc).__name__}: {exc}"
            self._nlp = None

    @property
    def unavailable_reason(self):
        return getattr(self, "_why", None)

    @property
    def rules_note(self):
        """How many patient-language rules were added, or why none were."""
        local = (f"{self.local.n_rules} local modifier rules, "
                 f"{len(self.local.terminators)} terminators")
        if self.engine != "medspacy":
            return local + " (medspaCy not installed - same four axes)"
        err = getattr(self, "_rules_error", None)
        if err:
            return f"patient rules NOT loaded ({err}) - clinical defaults only"
        return f"{getattr(self, 'custom_rules', 0)} patient-language rules added"

    # ----------------------------------------------------------------- assess
    def assess(self, text, spans, original=None, idx_map=None):
        """
        `text`/`spans` are in normalised coordinates. `original`/`idx_map` give
        the user's untouched sentence, which ConText needs - it reads real
        punctuation and capitalisation.

        All four axes come from the local rules. With medspaCy switched on,
        it may only turn a `present` into family, historical or uncertain,
        never the reverse (see the module docstring).
        """
        status = self._assess_rules(text, spans)
        if self._nlp is None:
            return status

        try:
            if original and idx_map:
                from normalize import to_original_span
                mapped = [to_original_span(idx_map, s, e, original)
                          for s, e in spans]
                extra = self._assess_medspacy(original, mapped)
            else:
                extra = self._assess_medspacy(text, spans)
        except Exception as exc:
            # A library error must never lose a symptom; it is recorded instead.
            self.last_error = f"{type(exc).__name__}: {exc}"
            return status

        for i, s in extra.items():
            # Escalate only: medspaCy's negation verdict is ignored, and it
            # can never move a symptom back to `present`.
            if s in (FAMILY, HISTORICAL, UNCERTAIN) and status.get(i) == PRESENT:
                status[i] = s
        return status

    def _assess_medspacy(self, text, spans):
        from spacy.util import filter_spans

        doc = self._nlp(text)
        ents, order = [], []
        for i, (s, e) in enumerate(spans):
            sp = doc.char_span(s, e, label="SYMPTOM", alignment_mode="expand")
            if sp is not None:
                ents.append(sp)
                order.append((sp.start_char, sp.end_char, i))
        doc.ents = filter_spans(ents)
        doc = self._context(doc)

        out = dict.fromkeys(range(len(spans)), PRESENT)
        for ent in doc.ents:
            idx = None
            for s_char, e_char, i in order:
                if s_char == ent.start_char and e_char == ent.end_char:
                    idx = i
                    break
            if idx is None:
                continue
            u = ent._
            if getattr(u, "is_negated", False):
                out[idx] = NEGATED
            elif getattr(u, "is_family", False):
                out[idx] = FAMILY
            elif getattr(u, "is_historical", False):
                out[idx] = HISTORICAL
            elif getattr(u, "is_uncertain", False) or getattr(u, "is_hypothetical", False):
                out[idx] = UNCERTAIN
        return out

    def _assess_rules(self, text, spans):
        return self.local.assess(text, spans)

