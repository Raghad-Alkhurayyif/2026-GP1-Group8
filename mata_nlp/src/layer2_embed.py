"""
Layer 2: embedding retrieval for the text Layer 1 could not place.

NOT USED BY THE APP. This stage was built, calibrated and rejected on its
measurements (see the report's System Evaluation chapter), so the server
runs with use_layer2=False. It is kept because the report describes it.

What it does when switched on: each leftover fragment in
result["unmatched"] is widened to its clause, encoded with SapBERT, and
linked to the most similar of the 327 column names if the similarity passes
MIN_SIMILARITY. Status (denied, somebody else's, ...) is decided by the SAME
context assessor Layer 1 uses, so there is one context engine, not two.

    r = layer1.extract(text)
    r = layer2.extend(r)          # only touches r["unmatched"]

Needs torch and transformers, and downloads the model (about 440 MB) on
first use.

Owner: Khadija (model choice, query rewriting, margin gate);
Aljoury (integration with Layer 1).
"""

import hashlib
import re
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE = DATA / "column_embeddings.npz"

DEFAULT_MODEL = "cambridgeltl/SapBERT-from-PubMedBERT-fulltext"

# Lowest cosine similarity accepted. Calibrated on 806 leftover fragments:
# even at 0.70 only 4 of the 20 highest-scoring additions were correct, which
# is why the stage is off. 0.75 is a cautious floor for anyone who enables it.
MIN_SIMILARITY = 0.75

# Top-1 must beat top-2 by this much, or the match is asked about instead of
# asserted.
MIN_MARGIN = 0.05
TOP_K = 5
# Widest a leftover is allowed to grow when it is widened to its clause.
WORD_WINDOW = 10

# Query rewriting: moves how a person talks ("my belly really hurts") toward
# how column names are written ("abdominal pain") before comparing.
QUERY_DROP = {
    "my", "the", "a", "an", "his", "her", "your", "their", "our", "some",
    "really", "rlly", "very", "so", "kinda", "bit", "little", "is", "are",
    "been", "has", "have", "keeps", "somewhere", "feels", "feel", "felt",
}
QUERY_VERBS = {
    "hurts": "pain", "hurt": "pain", "hurting": "pain", "aches": "pain",
    "aching": "pain", "ache": "pain", "burns": "burning", "itches": "itching",
    "throbs": "throbbing",
}
QUERY_SITES = {
    "belly": "abdominal", "tummy": "abdominal", "stomach": "abdominal",
    "abdomen": "abdominal", "gut": "abdominal",
}
PREPOSITIONS = (r"in|on|under|behind|around|near|at|of|across|over|above|"
                r"below|between|inside")
_TOKEN = re.compile(r"[a-z'-]+")


def rewrite_query(phrase):
    """
    ("abdominal pain", "pain") for "pain in my belly".

    The second value is the bare sensation, used to blend two similarities:
    the rewritten phrase, and the sensation alone. Blending stops a long
    fragment from drifting away from the sensation that actually matters.
    """
    tokens = [QUERY_SITES.get(t, QUERY_VERBS.get(t, t))
              for t in _TOKEN.findall(phrase.lower()) if t not in QUERY_DROP]
    text = " ".join(tokens) or phrase.lower()
    m = re.fullmatch(rf"(.+?) (?:{PREPOSITIONS}) (.+)", text)
    if m and len(m.group(2).split()) <= 3:
        return f"{m.group(2)} {m.group(1)}", m.group(1)
    return text, None


class Layer2:
    """
    Embedding fallback. Holds the Layer 1 instance, so both layers share one
    column list and one context assessor.
    """

    def __init__(self, layer1, model_name=DEFAULT_MODEL, device=None,
                 encoder=None, min_similarity=MIN_SIMILARITY,
                 min_margin=MIN_MARGIN):
        # An injected encoder never reads or writes the on-disk cache, so
        # vectors from a stand-in encoder can never be mistaken for real ones.
        self._may_cache = encoder is None
        self.layer1 = layer1
        self.model_name = model_name
        self.min_similarity = min_similarity
        self.min_margin = min_margin
        self.reason = None
        # layer1.vocab already holds only the 327 live columns.
        self.columns = list(layer1.vocab)
        # `encoder` can be injected; the real one is built on first use.
        self._encoder = encoder
        self._device = device
        self._matrix = None

    # -- the model ------------------------------------------------------
    def _build_encoder(self):
        import torch
        from transformers import AutoModel, AutoTokenizer

        device = self._device or ("cuda" if torch.cuda.is_available() else "cpu")
        tok = AutoTokenizer.from_pretrained(self.model_name)
        mod = AutoModel.from_pretrained(self.model_name).to(device).eval()

        def encode(texts):
            out = []
            for i in range(0, len(texts), 64):
                batch = tok(texts[i:i + 64], padding=True, truncation=True,
                            max_length=64, return_tensors="pt").to(device)
                with torch.no_grad():
                    # The [CLS] vector, which SapBERT is trained to use.
                    h = mod(**batch).last_hidden_state[:, 0, :]
                out.append(h.cpu().numpy())
            return np.vstack(out)

        return encode

    def available(self):
        """Can this actually run? Cheap check, no download."""
        if self._encoder is not None:
            return True
        import importlib.util
        return all(importlib.util.find_spec(m)
                   for m in ("torch", "transformers"))

    @property
    def encoder(self):
        if self._encoder is None:
            self._encoder = self._build_encoder()
        return self._encoder

    @staticmethod
    def _unit(v):
        n = np.linalg.norm(v, axis=1, keepdims=True)
        return v / np.maximum(n, 1e-12)

    def _fingerprint(self):
        h = hashlib.sha256("\n".join(self.columns).encode()).hexdigest()[:16]
        return f"{self.model_name}|{h}"

    def column_matrix(self):
        """
        The 327 column names, encoded once and cached on disk
        (data/column_embeddings.npz) until the vocabulary changes.
        """
        if self._matrix is not None:
            return self._matrix
        if CACHE.exists() and self._may_cache:
            try:
                z = np.load(CACHE, allow_pickle=False)
                if str(z["fingerprint"]) == self._fingerprint():
                    self._matrix = z["vectors"]
                    return self._matrix
            except Exception:
                pass            # a stale or corrupt cache is rebuilt, not fatal
        vecs = self._unit(np.asarray(self.encoder(self.columns), dtype=np.float32))
        self._matrix = vecs
        if not self._may_cache:
            return self._matrix
        try:
            np.savez_compressed(CACHE, vectors=vecs,
                                fingerprint=np.array(self._fingerprint()))
        except Exception:
            pass                # read-only disk must not break extraction
        return self._matrix

    # -- matching -------------------------------------------------------
    def score(self, phrases):
        """(n_phrases, n_columns) cosine similarity, one batched forward pass."""
        rewritten, sensations = [], []
        for p in phrases:
            r, s = rewrite_query(p)
            rewritten.append(r)
            sensations.append(s)
        # The bare sensations are encoded in the same batch, after the
        # rewritten phrases; blend_rows records which phrase each belongs to.
        blend_rows, blend_queries = [], []
        for i, s in enumerate(sensations):
            if s:
                blend_rows.append(i)
                blend_queries.append(s)

        queries = rewritten + blend_queries
        vecs = self._unit(np.asarray(self.encoder(queries), dtype=np.float32))
        cols = self.column_matrix()
        sims = vecs[:len(rewritten)] @ cols.T
        for k, row in enumerate(blend_rows):
            sims[row] = (sims[row] + vecs[len(rewritten) + k] @ cols.T) / 2
        return sims

    def candidates(self, phrase, sims_row):
        order = np.argsort(-sims_row)[:TOP_K]
        return [{"column": self.columns[i], "score": round(float(sims_row[i]), 4)}
                for i in order]

    # -- the contract ---------------------------------------------------
    @staticmethod
    def clause(norm, span):
        """
        A leftover fragment widened to its clause.

        A two-word fragment such as "and heavy" carries too little meaning to
        place ("heavy" alone scores close to `heavy menstrual flow`). The
        clause is used, not the whole sentence, which would mostly re-find
        what Layer 1 already found.
        """
        if not norm:
            return None
        s, e = int(span[0]), int(span[1])
        left = max((norm.rfind(c, 0, s) for c in ".,;!?"), default=-1)
        right = min((i for i in (norm.find(c, e) for c in ".,;!?") if i != -1),
                    default=len(norm))
        text = norm[left + 1:right].strip()
        if not text:
            return None

        # A run-on sentence is one long clause, so keep at most WORD_WINDOW
        # words around the fragment.
        words = text.split()
        if len(words) <= WORD_WINDOW:
            return text
        frag = norm[s:e].split()
        at = 0
        for i in range(len(words) - len(frag) + 1):
            if words[i:i + len(frag)] == frag:
                at = i
                break
        spare = max(0, WORD_WINDOW - len(frag))
        start = max(0, at - spare // 2)
        return " ".join(words[start:start + max(len(frag), WORD_WINDOW)])

    def queries_for(self, result):
        """
        ([text actually scored], [fragment it came from]) for a Layer 1
        result. Anything that measures this stage must score through here, so
        it scores exactly what extend() scores.
        """
        left = list(result.get("unmatched") or [])
        spans = result.get("unmatched_spans") or []
        norm = result.get("normalized", "")
        if len(spans) == len(left) and norm:
            return [self.clause(norm, sp) or f
                    for f, sp in zip(left, spans)], left
        return list(left), left

    def extend(self, result):
        """
        Take `result["unmatched"]`, place what can be placed, and return the
        same dict. Rows added carry layer="embedding". Nothing Layer 1 decided
        is ever overwritten.
        """
        left = list(result.get("unmatched") or [])
        if not left:
            result.setdefault("layers_run", []).append("embed:nothing_to_do")
            return result
        queries, left = self.queries_for(result)
        try:
            sims = self.score(queries)
        except Exception as exc:
            # A missing model or library must never break extraction.
            self.reason = f"{type(exc).__name__}: {exc}"
            result.setdefault("layers_run", []).append("embed:unavailable")
            result["layer2_error"] = self.reason
            return result

        spans = result.get("unmatched_spans") or []
        norm = result.get("normalized", "")
        statuses = []
        if spans and len(spans) == len(left) and norm:
            try:
                # assess() returns {span_index: status}, read in span order.
                got = self.layer1.context.assess(norm, [tuple(s) for s in spans])
                statuses = [str(got.get(i, "present")).lower()
                            for i in range(len(spans))]
            except Exception:
                statuses = []
        if len(statuses) != len(left):
            statuses = ["present"] * len(left)

        taken = {s["column"] for s in result.get("symptoms", [])}
        taken |= {n["column"] for n in result.get("negated", [])}
        kept_unmatched, added = [], 0

        for phrase, row, status in zip(left, sims, statuses):
            cands = self.candidates(phrase, row)
            best, second = cands[0], (cands[1] if len(cands) > 1 else None)

            if best["score"] < self.min_similarity:
                kept_unmatched.append(phrase)
                continue
            if best["column"] in taken:
                kept_unmatched.append(phrase)
                continue

            entry = {"column": best["column"], "matched_text": phrase,
                     "layer": "embedding", "method": "sapbert",
                     "score": best["score"]}

            # Too close to call: ask rather than assert.
            if second and best["score"] - second["score"] < self.min_margin:
                result.setdefault("confirm", []).append({
                    **entry,
                    "question": (f"By \"{phrase}\", do you mean "
                                 f"{best['column']} or {second['column']}?"),
                    "reason": "low_margin",
                    "candidates": [c["column"] for c in cands[:3]],
                })
                added += 1
                taken.add(best["column"])
                continue

            status = str(status).lower()
            if status == "negated":
                result.setdefault("negated", []).append(entry)
            elif status in ("family", "historical", "age_mismatch"):
                result.setdefault("excluded", []).append({**entry, "status": status})
            elif status in ("uncertain", "dependent"):
                # Matched but not asserted: asked about, as in Layer 1.
                result.setdefault("confirm", []).append(
                    {**entry, "question": f"Do you have {best['column']}?",
                     "reason": status})
                result.setdefault("excluded", []).append({**entry, "status": status})
            else:
                result.setdefault("symptoms", []).append(entry)
                meta = self.layer1.vocab.get(best["column"], {})
                if meta.get("red_flag"):
                    result.setdefault("red_flags", []).append({
                        "column": best["column"], "level": meta["red_flag"],
                        "reason": meta.get("red_flag_reason", ""),
                    })
            taken.add(best["column"])
            added += 1

        result["unmatched"] = kept_unmatched
        result["n_actionable"] = len(result.get("symptoms", []))
        result.setdefault("layers_run", []).append(f"embed:+{added}")
        return result


# -- module-level entry point, used by pipeline.py when Layer 2 is off ------
_SINGLETON = None


def extend(result, layer1=None):
    """
    Pass-through when Layer 2 is off: records "embed:not_configured" in
    `layers_run` and returns the result unchanged.
    """
    if layer1 is None and _SINGLETON is None:
        result.setdefault("layers_run", []).append("embed:not_configured")
        return result
    return (_SINGLETON or Layer2(layer1)).extend(result)

