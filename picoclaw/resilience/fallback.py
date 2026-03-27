import os

FALLBACK_CHAINS = {
    "gpt-4o": ["gpt-4o-mini"],
    "gpt-4-turbo": ["gpt-4o-mini"],
    "gpt-4o-mini": [],
    "claude-sonnet-4-20250514": ["claude-3-haiku-20240307"],
    "claude-3-5-sonnet-20241022": ["claude-3-haiku-20240307"],
    "claude-3-haiku-20240307": [],
}


def get_fallback_chain(model: str) -> list[str]:
    if override := os.getenv("PICOCLAW_FALLBACK_MODELS"):
        return [m.strip() for m in override.split(",") if m.strip()]
    return FALLBACK_CHAINS.get(model, [])
