"""
Follow-up questions: decide whether to ask the user for more, and which
symptoms to suggest when asking.

Not active yet: the server runs with use_followup=False. It is connected to
the trained condition model in Sprint 3.

Why ask. Measured on this project's dataset, the share of cases where the
right clinic is chosen grows with the number of symptoms given:

    1 symptom    30%        2 symptoms   64%
    3 symptoms   83%        4 symptoms   91%        all (mean 5.3)   95%

so a one-symptom complaint should lead to a question, not a decision.

How it asks. One open question ("What else are you feeling?") with a few
suggested symptoms beside it. The suggestions are the symptoms the likely
diseases DISAGREE about most, not the most likely ones, because a symptom
every candidate shares does not narrow anything down:

    probs -> top 20 candidate diseases, weighted by probability
          -> for each symptom, the weighted variance of P(symptom | disease)
          -> the four highest, skipping anything already settled

P(symptom | disease) is one table (diseases x 327 symptoms) counted from the
training set, so it does not depend on which model is used. It is built
by build_theta() into data/symptom_given_disease.npz (pass `train_index` so
test rows are not counted), or from the command line:

    python3 src/followup.py build <dataset.csv>

Owner: Aljoury.
"""

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

DATA = Path(__file__).resolve().parent.parent / "data"

N_CANDIDATES = 20        # how many diseases stay "in play"
N_HINTS = 4              # chips on the screen
ASK_BELOW = 0.50         # top-1 posterior under this -> ask instead of answer

# Red-flag symptoms may appear as suggestions. A suggestion is chosen only
# when the candidate diseases disagree about it, so a red flag appears when
# asking about it really separates them, never just because it is common.
# Each hint says whether it is a red flag so the app can show it neutrally.


# --------------------------------------------------------------- build the table
def build_theta(dataset_csv, out=None, train_index=None):
    """
    Count P(symptom | disease) off the dataset and save it.

    `train_index` is an optional boolean mask or index array selecting the
    TRAINING rows. Pass it. Building from every row leaks the test set into the
    questions the app asks.
    """
    import numpy as np
    import pandas as pd

    keep = []
    with open(DATA / "vocabulary.csv", newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["keep"] == "1" and r["alive"] == "1":
                keep.append(r["column"])

    head = pd.read_csv(dataset_csv, nrows=0)
    use = [c for c in head.columns if c in set(keep)]
    df = pd.read_csv(dataset_csv, usecols=["diseases", *use],
                     dtype=dict.fromkeys(use, "int8"))
    if train_index is not None:
        df = df.iloc[train_index]

    dis = df["diseases"].astype("category")
    codes = dis.cat.codes.to_numpy()
    names = list(dis.cat.categories)
    X = df[use].to_numpy(dtype=np.float32)

    theta = np.zeros((len(names), len(use)), dtype=np.float32)
    for c in range(len(names)):
        rows = X[codes == c]
        if len(rows):
            theta[c] = rows.mean(0)

    out = Path(out or DATA / "symptom_given_disease.npz")
    np.savez_compressed(out, theta=theta.astype(np.float16),
                        diseases=np.array(names), columns=np.array(use))
    print(f"wrote {out}  ({theta.shape[0]} diseases x {theta.shape[1]} symptoms, "
          f"{out.stat().st_size / 1024:.0f} KB)")
    if train_index is None:
        print("  NOTE: built from EVERY row. Rebuild with train_index= before "
              "reporting any number from it.")
    return out


# ------------------------------------------------------------------- use it
class FollowUp:
    """
    ask, hints = FollowUp().next_step(probs, known_columns)

    `probs` is the model's probability over diseases, in the same disease order
    as the table. `known_columns` is every column already settled - mentioned,
    confirmed, denied - so none of them is offered again.
    """

    def __init__(self, table=None, labels=None):
        import numpy as np
        self.np = np
        path = Path(table or DATA / "symptom_given_disease.npz")
        if not path.exists():
            raise FileNotFoundError(
                f"{path} not found. Build it once:\n"
                f"    python3 src/followup.py build <dataset.csv>")
        z = np.load(path, allow_pickle=False)
        self.theta = z["theta"].astype(np.float32)
        self.diseases = [str(d) for d in z["diseases"]]
        self.columns = [str(c) for c in z["columns"]]
        self.index = {c: i for i, c in enumerate(self.columns)}

        # Red flags and age ranges, read from the vocabulary. The age ranges
        # stop a symptom that cannot apply at the patient's age (`irritable
        # infant` for an 11-year-old) from being suggested.
        self.red_flags = {}
        self.age_range = {}
        try:
            with open(DATA / "vocabulary.csv", newline="",
                      encoding="utf-8-sig") as f:
                for r in csv.DictReader(f):
                    if r.get("red_flag"):
                        self.red_flags[r["column"]] = r["red_flag"]
                    lo = r.get("age_min") or ""
                    hi = r.get("age_max") or ""
                    if lo.strip() or hi.strip():
                        self.age_range[r["column"]] = (
                            int(lo) if lo.strip() else None,
                            int(hi) if hi.strip() else None)
        except Exception:
            pass

        if labels is None:
            try:
                from vocab_utils import load_display_labels
                labels = load_display_labels()
            except Exception:
                labels = {}
        self.labels = labels

    def label(self, column):
        return self.labels.get(column, column)

    def applies_at(self, column, age):
        """
        Can this column apply at this age? True when the age is unknown.

        An unknown age must not silently suppress candidates: the rules are
        there to stop an impossible symptom being offered, not to narrow the
        question whenever the age has not been asked for yet.
        """
        if age is None:
            return True
        lo, hi = self.age_range.get(column, (None, None))
        if lo is not None and age < lo:
            return False
        if hi is not None and age > hi:
            return False
        return True

    def hints(self, probs, known=(), n=N_HINTS, age=None):
        """The n symptoms the surviving candidates disagree about most."""
        np = self.np
        p = np.asarray(probs, dtype=np.float64).ravel()
        if p.sum() <= 0:
            return []
        p = p / p.sum()

        k = min(N_CANDIDATES, len(p))
        cand = np.argpartition(-p, k - 1)[:k]
        w = p[cand]
        w = w / w.sum()
        th = self.theta[cand]                       # (k, n_symptoms)

        mean = w @ th
        score = w @ (th ** 2) - mean ** 2           # weighted variance

        for c in known:
            if c in self.index:
                score[self.index[c]] = -1.0

        # Age-impossible columns are removed BEFORE the top n is taken, so
        # that dropping one promotes the next real candidate rather than
        # leaving a short list.
        for i, c in enumerate(self.columns):
            if not self.applies_at(c, age):
                score[i] = -1.0

        order = np.argsort(-score)[: max(n, 0)]
        return [{"column": self.columns[i],
                 "display": self.label(self.columns[i]),
                 "expected": round(float(mean[i]), 3),
                 "score": round(float(score[i]), 4),
                 "red_flag": self.red_flags.get(self.columns[i], "")}
                for i in order if score[i] > 0]

    def should_ask(self, probs, threshold=ASK_BELOW):
        """True when the model is not confident enough to answer yet."""
        np = self.np          # numpy is loaded lazily and held on self
        p = np.asarray(probs, dtype=np.float64).ravel()
        return bool(p.size == 0 or p.max() < threshold)

    def next_step(self, probs, known=(), threshold=ASK_BELOW, rounds_done=0,
                  emergency=False, age=None):
        """
        What the app should do next.

        "action" is one of:
            escalate   an EMERGENCY red flag matched: stop asking, because
                       nothing the user adds can lower the urgency
            decide     the model is confident enough to answer
            fall_back  two rounds were asked already; answer anyway
            ask        show `prompt` with the suggested `hints`

        Two rounds at most, because extra questions stopped helping after
        about three.
        """
        np = self.np          # numpy is loaded lazily and held on self
        p = np.asarray(probs, dtype=np.float64).ravel()
        top = int(p.argmax()) if p.size else -1
        if emergency:
            return {
                "action": "escalate",
                "disease": self.diseases[top] if top >= 0 else None,
                "confidence": round(float(p.max()), 3) if p.size else 0.0,
                "hints": [],
                "prompt": None,
                "reason": "an EMERGENCY red flag matched; do not ask further",
            }
        confident = not self.should_ask(p, threshold)
        if confident or rounds_done >= 2:
            return {
                "action": "decide" if confident else "fall_back",
                "disease": self.diseases[top] if top >= 0 else None,
                "confidence": round(float(p.max()), 3) if p.size else 0.0,
                "hints": [],
                "prompt": None,
            }
        return {
            "action": "ask",
            "disease": self.diseases[top] if top >= 0 else None,
            "confidence": round(float(p.max()), 3) if p.size else 0.0,
            "hints": self.hints(p, known, age=age),
            # An open question, worded as a reminder rather than a claim
            # about what the person has.
            "prompt": "What else are you feeling?",
        }


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "build":
        if len(sys.argv) < 3:
            print("usage: python3 src/followup.py build <dataset.csv>")
            raise SystemExit(1)
        build_theta(sys.argv[2])
        raise SystemExit(0)
