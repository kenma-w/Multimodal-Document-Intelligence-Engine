from time import perf_counter, sleep
import json
import logging

from google.genai import errors, types
from pydantic import ValidationError
import httpx

from backend.vision import request_schema, token_usage


log = logging.getLogger(__name__)


class ModelError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status

class AnswerModel:
    def __init__(self, settings):
        self.settings = settings

    def generate(self, client, schema, system: str, payload: dict, context: dict, usage: list):
        parts = [types.Part.from_text(text=json.dumps(payload, ensure_ascii=False))]
        for evidence_id, entry in context.items():
            if entry["image"] is not None:
                parts.append(types.Part.from_text(text=f"Source image for evidence ID {evidence_id}:"))
                parts.append(types.Part.from_bytes(data=entry["image"].read_bytes(), mime_type="image/png"))
        error = ModelError(502, "The model could not produce a valid structured response.")
        for attempt in range(self.settings.gemini_attempts):
            call_started = perf_counter()
            try:
                response = client.models.generate_content(
                    model=self.settings.gemini_model, contents=parts,
                    config=types.GenerateContentConfig(
                        system_instruction=system, response_mime_type="application/json",
                        response_json_schema=request_schema(schema), max_output_tokens=8192,
                        thinking_config=(types.ThinkingConfig(thinking_level=self.settings.gemini_thinking_level)
                                         if self.settings.gemini_thinking_level != "default" else None),
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                    ),
                )
                usage.append(token_usage(response, self.settings))
                log.info("inference_finished", extra={"fields": {"stage": schema.__name__, "model": self.settings.gemini_model,
                    "attempt": attempt + 1, "latency_ms": round((perf_counter() - call_started) * 1000, 2), **usage[-1]}})
                return schema.model_validate_json(response.text or "")
            except errors.APIError as exc:
                status = 429 if exc.code == 429 else 504 if exc.code in (408, 504) else 503 if exc.code in (401, 403) else 502
                error = ModelError(status, f"Model service returned HTTP {exc.code}. Check credentials, quota and model availability.")
                if exc.code not in (408, 429, 500, 502, 503, 504):
                    raise error from None
            except httpx.TransportError:
                error = ModelError(504, "Model request timed out or could not connect.")
            except (ValidationError, ValueError):
                error = ModelError(502, "Model returned an invalid structured response.")
            if attempt + 1 < self.settings.gemini_attempts:
                log.warning("reasoning_retry model=%s attempt=%s", self.settings.gemini_model, attempt + 1)
                sleep(min(2 ** attempt, 8))
        raise error
