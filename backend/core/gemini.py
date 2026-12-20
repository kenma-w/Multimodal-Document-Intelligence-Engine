from backend.core.config import Settings
from backend.schemas import VisualDescription


def token_usage(response, settings: Settings) -> dict:
    usage = response.usage_metadata
    prompt = usage.prompt_token_count if usage else None
    output = usage.candidates_token_count if usage else None
    thinking = usage.thoughts_token_count if usage else None
    cached = usage.cached_content_token_count if usage else None
    cost = None
    if (prompt is not None and output is not None and not cached
            and settings.gemini_input_usd_per_million is not None
            and settings.gemini_output_usd_per_million is not None):
        cost = (prompt * settings.gemini_input_usd_per_million
                + (output + (thinking or 0)) * settings.gemini_output_usd_per_million) / 1_000_000
    return {"input_tokens": prompt, "output_tokens": output,
            "thinking_tokens": thinking, "cached_tokens": cached,
            "estimated_cost_usd": cost}


def request_schema(schema_type=VisualDescription) -> dict:
    schema = schema_type.model_json_schema()

    def simplify(node):
        if isinstance(node, dict):
            for key in ("maxItems", "minItems"):
                node.pop(key, None)
            if isinstance(node.get("title"), str):
                node.pop("title")
            for value in node.values():
                simplify(value)
        elif isinstance(node, list):
            for value in node:
                simplify(value)

    # Large array bounds exceed Gemini's schema state budget; enforce them locally.
    simplify(schema)
    return schema
