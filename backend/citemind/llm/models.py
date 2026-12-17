"""Known analysis models. Any model id can be configured with NVIDIA_MODEL;
these entries only record what was checked in NVIDIA's documentation.

Checked 2026-12-17 against build.nvidia.com and docs.api.nvidia.com:
nemotron-3.5-lightning-30b-a3b is a 30B (3B active) MoE text model with a
1M-token context, tool calling and structured output listed as supported,
thinking on by default (``chat_template_kwargs.enable_thinking``) and
``max_tokens`` up to 32768 on the hosted endpoint.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelInfo:
    id: str
    label: str
    max_output_tokens: int | None  # None: not checked
    tools: bool
    thinking_toggle: bool
    status: str  # "default" | "future"
    docs_url: str


DEFAULT_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"

MODELS: dict[str, ModelInfo] = {
    "nvidia/nemotron-3.5-lightning-30b-a3b": ModelInfo(
        "nvidia/nemotron-3.5-lightning-30b-a3b", "Nemotron 3.5 Lightning 30B A3B", 32768, True, True, "default",
        "https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b"),
    # Listed for later use; capabilities not yet checked, so nothing is capped.
    "nvidia/nemotron-3.5-super-vl-120b-a12b": ModelInfo(
        "nvidia/nemotron-3.5-super-vl-120b-a12b", "Nemotron 3.5 Super VL 120B A12B", None, False, False, "future",
        "https://docs.api.nvidia.com/nim/reference/llm-apis"),
    "nvidia/nemotron-3-ultra-550b-a55b": ModelInfo(
        "nvidia/nemotron-3-ultra-550b-a55b", "Nemotron 3 Ultra 550B A55B", None, False, False, "future",
        "https://docs.api.nvidia.com/nim/reference/llm-apis"),
}


def info(model_id: str) -> ModelInfo | None:
    return MODELS.get(model_id)


def output_cap(model_id: str, requested: int) -> int:
    m = MODELS.get(model_id)
    return min(requested, m.max_output_tokens) if m and m.max_output_tokens else requested
