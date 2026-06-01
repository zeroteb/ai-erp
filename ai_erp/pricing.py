"""Model pricing table + token -> USD conversion.

Unit: USD per million tokens (per MTok). The table can be overridden with your
own negotiated rates via set_pricing().

Note: these are approximations of public reference prices, used only for
cross-task comparison and cost estimates — not for billing. For exact billing,
plug in the official billing API and replace this table.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional


@dataclass(frozen=True)
class ModelPrice:
    """Per-token unit prices for one model (USD / MTok)."""
    input: float
    output: float
    cache_write: float  # cache_creation_input_tokens
    cache_read: float   # cache_read_input_tokens

    def tier(self) -> str:
        """Rough tier by output price — used to judge "expensive vs cheap"."""
        if self.output >= 50:
            return "premium"   # Opus-class
        if self.output >= 8:
            return "standard"  # Sonnet-class
        return "economy"       # Haiku-class


# Reference prices (USD / MTok). Keys are lowercase substrings to match model names.
_DEFAULT_PRICING: Dict[str, ModelPrice] = {
    "opus":   ModelPrice(input=15.0, output=75.0, cache_write=18.75, cache_read=1.50),
    "sonnet": ModelPrice(input=3.0,  output=15.0, cache_write=3.75,  cache_read=0.30),
    "haiku":  ModelPrice(input=0.80, output=4.0,  cache_write=1.0,   cache_read=0.08),
}

# The next cheaper tier within the same family, for downgrade suggestions.
DOWNGRADE_PATH = {
    "premium": "sonnet",
    "standard": "haiku",
    "economy": None,
}

_pricing: Dict[str, ModelPrice] = dict(_DEFAULT_PRICING)

# Fallback for unknown models (priced as standard to avoid under-counting cost).
_FALLBACK = ModelPrice(input=3.0, output=15.0, cache_write=3.75, cache_read=0.30)


def set_pricing(table: Dict[str, ModelPrice]) -> None:
    """Replace the whole pricing table (e.g. your negotiated rates)."""
    global _pricing
    _pricing = dict(table)


def get_pricing() -> Dict[str, ModelPrice]:
    return dict(_pricing)


def price_for(model: str) -> ModelPrice:
    """Substring-match the model name to a price; fall back if no match."""
    name = (model or "").lower()
    for key, price in _pricing.items():
        if key in name:
            return price
    return _FALLBACK


def cost_usd(
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_write_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float:
    """Convert one call's token counts into USD."""
    p = price_for(model)
    return (
        input_tokens * p.input
        + output_tokens * p.output
        + cache_write_tokens * p.cache_write
        + cache_read_tokens * p.cache_read
    ) / 1_000_000.0


def model_tier(model: str) -> str:
    return price_for(model).tier()


def cheaper_alternative(model: str) -> Optional[str]:
    """Name of the next cheaper tier (e.g. opus -> sonnet). None if already cheapest."""
    return DOWNGRADE_PATH.get(model_tier(model))
