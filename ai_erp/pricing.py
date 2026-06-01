"""模型定价表 + token -> 美元的换算。

价格单位：美元 / 每百万 token (per MTok)。
表格可被覆盖（企业自有折扣价），用 set_pricing() 注入即可。

注意：这里的价格是公开参考价的近似值，仅用于横向比较与 ROI 估算，
不作为账单依据。需要精确账单请接入官方计费 API 后替换本表。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional


@dataclass(frozen=True)
class ModelPrice:
    """单个模型的四种 token 单价（USD / MTok）。"""
    input: float
    output: float
    cache_write: float  # cache_creation_input_tokens
    cache_read: float   # cache_read_input_tokens

    def tier(self) -> str:
        """按 output 单价粗分档：用来判断"贵/便宜"。"""
        if self.output >= 50:
            return "premium"   # Opus 级
        if self.output >= 8:
            return "standard"  # Sonnet 级
        return "economy"       # Haiku 级


# 参考价（USD / MTok）。键是匹配模型名用的子串（小写）。
_DEFAULT_PRICING: Dict[str, ModelPrice] = {
    "opus":   ModelPrice(input=15.0, output=75.0, cache_write=18.75, cache_read=1.50),
    "sonnet": ModelPrice(input=3.0,  output=15.0, cache_write=3.75,  cache_read=0.30),
    "haiku":  ModelPrice(input=0.80, output=4.0,  cache_write=1.0,   cache_read=0.08),
}

# 同档位里"更便宜的下一档"，供降配建议使用。
DOWNGRADE_PATH = {
    "premium": "sonnet",
    "standard": "haiku",
    "economy": None,
}

_pricing: Dict[str, ModelPrice] = dict(_DEFAULT_PRICING)

# 未知模型时的兜底（按 standard 估算，避免低估成本）。
_FALLBACK = ModelPrice(input=3.0, output=15.0, cache_write=3.75, cache_read=0.30)


def set_pricing(table: Dict[str, ModelPrice]) -> None:
    """整体替换定价表（企业自有价）。"""
    global _pricing
    _pricing = dict(table)


def get_pricing() -> Dict[str, ModelPrice]:
    return dict(_pricing)


def price_for(model: str) -> ModelPrice:
    """按模型名做子串匹配，拿到单价；匹配不到走兜底价。"""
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
    """把一次调用的各类 token 折算成美元。"""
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
    """返回下一档更便宜模型的名字（如 opus -> sonnet）。已是最便宜则 None。"""
    return DOWNGRADE_PATH.get(model_tier(model))
