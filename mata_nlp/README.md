# Ma'ta: NLP component

Turns the user's free-text symptom description into the symptoms the
condition model understands (the 327 symptom columns of the dataset), each
with a status, plus red flags, severity and timing details, and the
questions the app should ask on the review screen.

The server (`mata_server/main.py`) is the only caller:

```python
from mata_nlp.pipeline import Pipeline

p = Pipeline(use_followup=False, use_layer2=False, use_layer3=True)
out = p.run("my chest feels tight and i have no cough")
```

## Folder layout

| path | what it is |
|---|---|
| `pipeline.py` | the `Pipeline` class: runs the layers in order |
| `src/layer1_lexicon.py` | Layer 1: spelling, exact / synonym / composed / loose matching |
| `src/normalize.py` | text normalisation and negation scope |
| `src/fuzzy_match.py` | word-level spelling correction |
| `src/loose_match.py` | matching a phrase's words in any order |
| `src/context_assess.py`, `src/local_context.py`, `src/patient_context_rules.py` | context: denied, somebody else's, past, uncertain (ConText with patient-language rules) |
| `src/subject.py` | whose symptom it is, and the view for the person assessed |
| `src/modifiers.py` | severity, onset, duration, progression |
| `src/layer3_llm.py` | Layer 3: Gemini fallback for wording Layer 1 missed |
| `src/layer2_embed.py` | Layer 2: embedding retrieval, built and rejected, not used |
| `src/followup.py` | follow-up questions, waiting for the Sprint 3 model |
| `src/vocab_utils.py` | shared vocabulary helpers |
| `data/vocabulary.csv` | the 327 columns, with families, red flags and age ranges |
| `data/lexicon.csv` | 1,712 lay phrases mapped to columns |
| `data/compositional.csv` | body sites and sensations for composed matches |
| `data/display_labels.csv` | plain words shown to the user for each column |
| `data/english_words.txt.gz` | English word list that protects correct words from spelling correction (SCOWL, see `SCOWL-NOTICE.txt`) |
| `data/Mata_model.ipynb`, `data/classifier.joblib` | the condition model notebook and the trained model |

## What comes back

| field | what it holds |
|---|---|
| `symptoms` | the user has it now |
| `negated` | the user says they do **not** have it |
| `excluded` | real mentions that are not current complaints: past, somebody else's, wrong age |
| `confirm` | the user sounds unsure; one yes/no question settles it |
| `clarify` | the wording names a group of columns, not one ("my tummy hurts"); carries the question to ask |
| `red_flags` | `EMERGENCY` or `URGENT_24H`, with the reason |
| `modifiers` | severity, onset, duration and progression, attached to the nearest symptom |
| `confirm_subject` | true when the text may be about somebody else |
| `unmatched` | text no layer could place |
| `layers_run` | which layers ran and what they did, for example `llm:+1` or `llm:failed` |

Each finding also has `display` (plain words for the column), `matched_text`
(the user's own words), `layer` (`lexicon` or `llm`) and `subject` (`self`,
`other`, `both` or `unknown`).

`next_step` (follow-up questions) is added only when a condition model and
the follow-up table are loaded; the server does not do this yet.

## The layers

1. **Lexicon and context rules.** Deterministic and offline. Spelling is
   corrected word by word, then a column is reached by its own name, a
   synonym, a body site plus a sensation, or a loose match. Each match is
   then judged in context by the ConText algorithm over a rule table written
   for patient language.
2. **Embedding retrieval.** Built, calibrated and rejected on its
   measurements; switched off.
3. **Gemini fallback.** Runs on the server only when Layer 1 leaves text
   unmatched and the user has not turned Gemini off. It needs
   `GEMINI_API_KEY`. Its findings are validated against the vocabulary and
   the user's text, and their status is still decided by the context rules.

The API key must never ship inside the Android app.

The measured accuracy of each layer is reported in the report's System
Evaluation chapter.

## Dependencies

Layer 1 itself uses only the Python standard library; `pipeline.py` also
needs `numpy`, and Layer 3 needs `google-genai` (all in
`mata_server/requirements.txt`). `rapidfuzz` makes spelling correction
faster if installed.
