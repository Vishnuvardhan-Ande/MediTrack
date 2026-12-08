"""Google Gemini image extraction for medicine packages.

The model is asked to transcribe only clearly visible package fields. The
application validates all values and leaves unreadable or ambiguous dates blank.
"""

from __future__ import annotations

import base64
import json
import os
import re
from typing import Any

import requests
from flask import current_app, has_app_context
import logging

logger = logging.getLogger(__name__)
from .dates import normalize_date

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"
MAX_IMAGE_BYTES = 8 * 1024 * 1024
FIELD_NAMES = ("medicine_name", "expiry_date", "manufacturing_date", "batch_number")

_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "medicine_name": {
            "type": "STRING",
            "description": "The clearly visible medicine or brand name only; empty string if not legible.",
        },
        "expiry_date": {
            "type": "STRING",
            "description": "The date printed next to EXP, expiry, use-by, or best-before; copy exactly as printed, or empty string if unclear or absent.",
        },
        "manufacturing_date": {
            "type": "STRING",
            "description": "The date printed next to MFG, MFD, or manufactured; copy exactly as printed, or empty string if unclear or absent.",
        },
        "batch_number": {
            "type": "STRING",
            "description": "The code printed next to BATCH, LOT, or equivalent; empty string if unclear or absent.",
        },
    },
    "required": list(FIELD_NAMES),
}

_EXTRACTION_PROMPT = """Read the medicine package in the attached image and transcribe only information that is clearly visible on the physical packaging.

Return exactly the four schema fields. Do not guess, complete, correct, or infer text from medical knowledge or common packaging conventions. Return an empty string for any field that is missing, covered, blurred, or not confidently legible. Do not mistake the manufacturer name for the medicine name. Use the actual label cues: EXP/EXPIRY/USE BY/BEST BEFORE for expiry, MFG/MFD/MANUFACTURED for manufacturing date, and BATCH/LOT for batch number. Copy dates exactly as printed; do not change their order or infer a day/month convention. If more than one package is visible and it is unclear which item is intended, leave affected fields empty."""


class GeminiExtractionError(RuntimeError):
    """A safe, user-facing Gemini failure; terminal errors stop the image batch."""

    def __init__(self, message: str, *, stop_batch: bool = False):
        super().__init__(message)
        self.stop_batch = stop_batch


def empty_extraction_fields(quality_warning: str | None = None) -> dict[str, Any]:
    return {
        "medicine_name": "",
        "name_confidence": None,
        "expiry_date": "",
        "expiry_confidence": None,
        "manufacturing_date": "",
        "manufacturing_confidence": None,
        "batch_number": "",
        "batch_confidence": None,
        "quality_warning": quality_warning,
    }


def _clean_text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split()).strip()
    if not text or len(text) > limit:
        return ""
    return text


def normalize_extracted_fields(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate Gemini's transcription and reject dates whose order is ambiguous."""
    medicine_name = _clean_text(payload.get("medicine_name"), 160)
    raw_expiry = _clean_text(payload.get("expiry_date"), 64)
    raw_manufacturing = _clean_text(payload.get("manufacturing_date"), 64)
    batch_number = _clean_text(payload.get("batch_number"), 80)

    expiry = normalize_date(raw_expiry) or "" if raw_expiry else ""
    manufacturing = normalize_date(raw_manufacturing) or "" if raw_manufacturing else ""
    warnings: list[str] = []
    if raw_expiry and not expiry:
        warnings.append("The expiry date could not be interpreted unambiguously. Enter it manually after checking the package.")
    if raw_manufacturing and not manufacturing:
        warnings.append("The manufacturing date could not be interpreted unambiguously. Enter it manually after checking the package.")
    if not medicine_name or not expiry or not manufacturing or not batch_number:
        warnings.append("Some package details were missing or unclear. Fill them in manually after checking the physical package.")

    fields = empty_extraction_fields(" ".join(warnings) if warnings else None)
    fields.update(
        medicine_name=medicine_name,
        expiry_date=expiry,
        manufacturing_date=manufacturing,
        batch_number=batch_number,
    )
    return fields


def _settings() -> tuple[str, str]:
    if has_app_context():
        api_key = str(current_app.config.get("GEMINI_API_KEY") or "").strip()
        model = str(current_app.config.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip()
    else:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        model = os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip()
    model = model.removeprefix("models/")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", model):
        raise GeminiExtractionError("The Gemini model setting is invalid. Check the server configuration.", stop_batch=True)
    if not api_key:
        raise GeminiExtractionError("Gemini is not configured on this server. Add GEMINI_API_KEY in protected project settings.", stop_batch=True)
    return api_key, model


def _provider_error(status_code: int) -> GeminiExtractionError:
    if status_code in {401, 403}:
        return GeminiExtractionError(
            "Google Gemini rejected the configured API key or access. Check the protected key and Gemini API access in Google AI Studio.",
            stop_batch=True,
        )
    if status_code == 429:
        return GeminiExtractionError(
            "Google Gemini quota or rate limit was reached. Check your Google AI Studio quota and try again later.",
            stop_batch=True,
        )
    if status_code == 400:
        return GeminiExtractionError(
            "Google Gemini could not accept this image request. Try a valid, clear JPG or PNG photo.",
            stop_batch=True,
        )
    if status_code >= 500:
        return GeminiExtractionError("Google Gemini is temporarily unavailable. Try again later.")
    return GeminiExtractionError("Google Gemini could not extract this package image. Enter the details manually after checking the label.")


def _response_text(response_body: dict[str, Any]) -> str:
    candidates = response_body.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise GeminiExtractionError("Gemini did not return readable package details. Try a clearer close-up or enter them manually.")
    content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    text = "".join(
        part.get("text", "")
        for part in parts or []
        if isinstance(part, dict) and isinstance(part.get("text", ""), str)
    ).strip()
    if not text:
        raise GeminiExtractionError("Gemini returned no readable package details. Try a clearer close-up or enter them manually.")
    return text


def _parse_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        result = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start < 0 or end <= start:
            raise GeminiExtractionError("Gemini's response could not be validated. Enter the package details manually.")
        try:
            result = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise GeminiExtractionError("Gemini's response could not be validated. Enter the package details manually.") from exc
    if not isinstance(result, dict):
        raise GeminiExtractionError("Gemini returned an unexpected response. Enter the package details manually.")
    return result


def extract_medicine_info(image_bytes: bytes, mime_type: str) -> dict[str, Any]:
    """Send one validated package image to Gemini and return safe review suggestions."""
    if mime_type not in {"image/jpeg", "image/png"}:
        raise ValueError("Only JPG, JPEG, and PNG images are supported.")
    if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("The medicine image is empty or exceeds the 8 MB limit.")

    api_key, model = _settings()
    request_body = {
        "contents": [
            {
                "parts": [
                    {"text": _EXTRACTION_PROMPT},
                    {
                        "inlineData": {
                            "mimeType": mime_type,
                            "data": base64.b64encode(image_bytes).decode("ascii"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": 512,
            "responseMimeType": "application/json",
            "responseSchema": _RESPONSE_SCHEMA,
        },
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    try:
        logger.info(
            "Gemini request: model=%s, image_size=%.2f MB, mime_type=%s",
            model,
            len(image_bytes) / (1024 * 1024),
            mime_type,
        )
        print("Gemini model:", model)
        print("Gemini API key loaded:", bool(api_key))
        print("Image size:", len(image_bytes), "bytes")
        response = requests.post(
            url,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json=request_body,
            timeout=(10, 120),
        )
    except requests.Timeout as exc:
        raise GeminiExtractionError("Gemini took too long to read this image. Try again or enter the details manually.") from exc
    except requests.RequestException as exc:
        raise GeminiExtractionError("Could not connect to Google Gemini. Check the connection and try again.") from exc

    if response.status_code >= 400:
        print("GEMINI HTTP STATUS:", response.status_code)
        print("GEMINI ERROR BODY:", response.text[:2000])
        raise _provider_error(response.status_code)
    try:
        body = response.json()
    except (ValueError, requests.JSONDecodeError) as exc:
        raise GeminiExtractionError("Google Gemini returned an invalid response. Enter the details manually.") from exc
    if not isinstance(body, dict):
        raise GeminiExtractionError("Google Gemini returned an invalid response. Enter the details manually.")
    if body.get("error"):
        status = body["error"].get("code") if isinstance(body["error"], dict) else 0
        raise _provider_error(int(status or 0))
    raw_text = _response_text(body)

    print("\n========== GEMINI RAW RESPONSE ==========")
    print(repr(raw_text))
    print("=========================================\n")

    parsed = _parse_json(raw_text)

    print("\n========== GEMINI PARSED DATA ==========")
    print(parsed)
    print("========================================\n")

    return normalize_extracted_fields(parsed)
