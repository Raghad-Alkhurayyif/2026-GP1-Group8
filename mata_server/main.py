# Ma'ta API server (FastAPI). The app sends the user's symptom description
# here; the NLP pipeline in mata_nlp/ extracts the symptoms.
#
#   GET  /health          is the server up?
#   POST /extract         description -> recognized symptoms
#   POST /assign-subject  keep only the findings of the person assessed
#   POST /apply-age       apply the age rules once the age is known
#
# Run from the repository root (see README.md):
#   python -m uvicorn mata_server.main:app --host 0.0.0.0 --port 8000

from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, field_validator

from mata_nlp.pipeline import Pipeline


# GEMINI_API_KEY is read from mata_server/.env (copy .env.example).
load_dotenv(Path(__file__).with_name(".env"))

app = FastAPI(
    title="Ma'ta API",
    version="1.0.0",
)

# Loaded once at start-up. Follow-up questions wait for the Sprint 3 model,
# and Layer 2 (embeddings) was rejected, so only Layers 1 and 3 run.
pipeline = Pipeline(
    use_followup=False,
    use_layer2=False,
    use_layer3=True,
)


# ----------------------------------------------------------------- /extract

class ExtractionRequest(BaseModel):
    text: str
    # False when the user has declined Gemini in the app.
    use_gemini: bool = True

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Text cannot be empty.")

        # Longest description accepted (also the most sent to Gemini).
        if len(value) > 2000:
            raise ValueError(
                "Text cannot exceed 2000 characters."
            )

        return value


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/extract")
def extract(request: ExtractionRequest) -> dict:
    try:
        result = pipeline.run(
            request.text,
            use_llm=request.use_gemini,
        )

        # Gemini failed or is not configured: the app tells the user that
        # some wording may not have been recognized.
        layers_run = result.get("layers_run", [])
        result["degraded"] = any(
            layer in {
                "llm:failed",
                "llm:unavailable",
            }
            for layer in layers_run
        )
        # Gemini was declined and part of the text went unmatched, so the
        # app tells the user less common wording may have been missed.
        result["gemini_off"] = (
            "llm:declined" in layers_run
            and bool(result.get("unmatched"))
        )

        return result

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail="Symptom extraction failed.",
        ) from error


# ---------------------------------------------------------- /assign-subject

class SubjectRequest(BaseModel):
    # `result` is the /extract response; `subject` is who it is for.
    result: dict
    subject: Literal["self", "other"]


@app.post("/assign-subject")
def assign_subject(request: SubjectRequest) -> dict:
    try:
        return pipeline.for_subject(request.result, request.subject)

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail="Updating the symptoms failed.",
        ) from error


# --------------------------------------------------------------- /apply-age

class AgeRequest(BaseModel):
    result: dict
    age: int

    @field_validator("age")
    @classmethod
    def validate_age(cls, value: int) -> int:
        if not 0 <= value <= 120:
            raise ValueError("Age must be from 0 to 120.")

        return value


@app.post("/apply-age")
def apply_age(request: AgeRequest) -> dict:
    try:
        return pipeline.for_age(request.result, request.age)

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail="Applying the age rules failed.",
        ) from error
