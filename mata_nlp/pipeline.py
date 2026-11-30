"""
The whole NLP component behind one class, so the server has one thing to
import.

    from mata_nlp.pipeline import Pipeline
    p = Pipeline()                          # loads everything once
    out = p.run("my chest feels tight when i walk fast")

run() passes one result dict through the layers in order:

    Layer 1  lexicon matching and context rules   (src/layer1_lexicon.py)
    Layer 2  embedding retrieval, OFF             (src/layer2_embed.py)
    Layer 3  Gemini fallback for unmatched text   (src/layer3_llm.py)

and, once a condition model and the follow-up table are present, adds
`next_step` (src/followup.py). The server builds it as
Pipeline(use_followup=False, use_layer2=False, use_layer3=True).

After the user answers the review-screen questions, the server calls
for_subject() (who the assessment is for) and for_age() (the age rules).

Owner: Aljoury.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from layer1_lexicon import Layer1
import layer2_embed
import layer3_llm
import subject


class Pipeline:
    @staticmethod
    def load_classifier(path=None):
        """
        The trained condition model bundle from data/classifier.joblib
        (saved by data/Mata_model.ipynb), or None if it is missing or cannot
        be loaded. Never raises, so extraction works without it.
        """
        path = Path(path or ROOT / "data/classifier.joblib")
        if not path.exists():
            return None
        try:
            from joblib import load
            return load(path)
        except Exception:
            return None

    def __init__(self, data_dir=None, model=None, use_followup=True,
                 use_layer2=False, use_layer3=False):
        self.layer1 = Layer1(data_dir or ROOT / "data")
        self.classifier_columns = None
        if model is None:
            bundle = self.load_classifier()
            if bundle is not None:
                model = bundle["model"]
                # The column order the model was trained on, so features are
                # always passed in that order.
                self.classifier_columns = bundle["columns"]
        # Layer 2 is off: it was measured and rejected (see layer2_embed.py).
        # When on, it shares Layer 1's column list and context assessor.
        self.layer2 = None
        if use_layer2:
            self.layer2 = layer2_embed.Layer2(self.layer1)
        # Layer 3 needs GEMINI_API_KEY; without one it reports itself
        # unavailable and the Layer 1 result is returned.
        self.layer3 = layer3_llm.Layer3(self.layer1) if use_layer3 else None
        self.model = model
        self.followup = None
        if use_followup:
            try:
                from followup import FollowUp
                self.followup = FollowUp()
            except Exception as exc:
                # The follow-up table is built once from the dataset (see
                # followup.py). Without it, extraction still works.
                self.followup_error = f"{type(exc).__name__}: {exc}"

    def feature_vector(self, result):
        """
        The 327-column feature vector, with three states per column:
            1   asserted            (result["symptoms"])
            0   explicitly denied   (result["negated"])
            -1  unknown             everything else
        """
        cols = list(self.layer1.vocab)
        state = dict.fromkeys(cols, -1)
        for s in result["symptoms"]:
            state[s["column"]] = 1
        for n in result["negated"]:
            state.setdefault(n["column"], 0)
            if state[n["column"]] != 1:
                state[n["column"]] = 0
        return cols, [state[c] for c in cols]

    def run(self, text, age=None, known=(), rounds_done=0, use_llm=True):
        """
        Extract symptoms from `text`. use_llm=False when the user has turned
        Gemini off in the app; then nothing leaves the server.
        """
        r = self.layer1.extract(text, age=age)
        if self.layer2 is not None:
            r = self.layer2.extend(r)
        else:
            r = layer2_embed.extend(r)
        if not use_llm:
            # The user declined Gemini: nothing leaves the server.
            r.setdefault("layers_run", []).append("llm:declined")
        elif self.layer3 is not None:
            r = self.layer3.extend(r)
        else:
            r = layer3_llm.extend(r)

        if self.model is not None and self.followup is not None:
            cols, state = self.feature_vector(r)
            by_col = dict(zip(cols, state))
            order = self.classifier_columns or cols
            # 1 for asserted, 0 for everything else, matching how the model
            # was trained (unmentioned and absent are the same there).
            x = [[1 if by_col.get(c) == 1 else 0 for c in order]]
            probs = self.model.predict_proba(x)[0]
            settled = set(known) | {s["column"] for s in r["symptoms"]} \
                | {n["column"] for n in r["negated"]}
            # An asserted EMERGENCY red flag stops the questioning outright
            # (Algorithm 1 in the report).
            emergency = any(f.get("level") == "EMERGENCY"
                            for f in r.get("red_flags", []))
            # `age` stops the suggestions offering a symptom the age rules out.
            r["next_step"] = self.followup.next_step(
                probs, known=settled, rounds_done=rounds_done,
                emergency=emergency, age=age)
        return r

    def for_subject(self, result, who):
        """
        `result` with only the findings of the person the assessment is for,
        once the user has answered "Are you completing this assessment for
        someone else?". `who` is "self" or "other". See src/subject.py.
        (Server: POST /assign-subject.)
        """
        return subject.for_subject(result, who, vocab=self.layer1.vocab)

    def for_age(self, result, age):
        """
        `result` with the age rules applied, once the app knows who the
        assessment is for and how old they are. (Server: POST /apply-age.)

        A symptom whose column only applies within an age range that `age`
        falls outside of (an adult with `irritable infant`) is moved from
        `symptoms` / `confirm` into `age_set_aside`, and recorded in
        `excluded` as `age_mismatch`. The app shows `age_set_aside` so the
        user can say the symptom applies after all.
        """
        result = dict(result)
        set_aside = list(result.get("age_set_aside", []))
        excluded = list(result.get("excluded", []))

        def ruled_out(column):
            meta = self.layer1.vocab.get(column, {})
            lo, hi = meta.get("age_min"), meta.get("age_max")
            return (lo is not None and age < lo) or (hi is not None and age > hi)

        for field in ("symptoms", "confirm"):
            kept = []
            for s in result.get(field, []):
                if ruled_out(s.get("column", "")):
                    set_aside.append(s)
                    excluded.append({**s, "status": "age_mismatch"})
                else:
                    kept.append(s)
            result[field] = kept

        result["age_set_aside"] = set_aside
        result["excluded"] = excluded
        return result

