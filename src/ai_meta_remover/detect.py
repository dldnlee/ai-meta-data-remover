"""Heuristics for labelling metadata as AI-generation related.

Labels are informational only: every metadata item is removed regardless of
whether it is recognised here.
"""

from __future__ import annotations

import re
from typing import Optional

# Metadata keys (PNG text chunks etc.) written by popular generators.
_KEYS = {
    "parameters": "Stable Diffusion parameters (A1111/Forge)",
    "prompt": "generation prompt (ComfyUI)",
    "workflow": "ComfyUI workflow",
    "extra_pnginfo": "ComfyUI workflow",
    "sd-metadata": "InvokeAI metadata",
    "invokeai_metadata": "InvokeAI metadata",
    "invokeai_graph": "InvokeAI graph",
    "dream": "InvokeAI/Dream prompt",
    "negative_prompt": "negative prompt",
    "generation_data": "generation data",
    "fooocus_scheme": "Fooocus metadata",
    "sui_image_params": "SwarmUI parameters",
}

# Content signatures. Matched case-insensitively against the raw payload.
_SIGNATURES = [
    (rb"negative prompt:", "Stable Diffusion parameters"),
    (rb"steps: \d+, sampler:", "Stable Diffusion parameters"),
    (rb"cfg scale:", "Stable Diffusion parameters"),
    (rb'"sampler(_name)?"\s*:', "generation parameters (JSON)"),
    (rb"comfyui|\"class_type\"", "ComfyUI"),
    (rb"invokeai", "InvokeAI"),
    (rb"novelai", "NovelAI"),
    (rb"fooocus", "Fooocus"),
    (rb"midjourney", "Midjourney"),
    (rb"stable[ _-]?diffusion|sdxl", "Stable Diffusion"),
    (rb"dall[-.\s]?e", "DALL-E"),
    (rb"adobe firefly|firefly", "Adobe Firefly"),
    (rb"civitai", "CivitAI"),
    (rb"leonardo\.?ai", "Leonardo.Ai"),
    (rb"c2pa|contentauth|contentcredentials", "C2PA Content Credentials"),
    (rb"trainedalgorithmicmedia", "IPTC 'AI generated' marker"),
    (rb"compositewithtrainedalgorithmicmedia", "IPTC 'AI composite' marker"),
    (rb"algorithmicmedia", "IPTC 'algorithmic media' marker"),
    (rb"synthid", "SynthID reference"),
]
_COMPILED = [(re.compile(p, re.IGNORECASE), label) for p, label in _SIGNATURES]


def classify(key: Optional[str], payload: bytes) -> Optional[str]:
    """Return a short label if the item looks AI-related, else None."""
    if key:
        label = _KEYS.get(key.strip().lower())
        if label:
            return label
    sample = payload[:200_000]
    for rx, label in _COMPILED:
        if rx.search(sample):
            return label
    return None


def preview(payload: bytes, limit: int = 100) -> str:
    """Printable one-line preview of a metadata payload."""
    text = payload[:4096].decode("utf-8", "replace")
    if text.count("�") > len(text) // 8 or "\x00" in text:
        # Binary payload (EXIF, JUMBF, ...): show printable ASCII runs only.
        runs = re.findall(rb"[\x20-\x7e]{6,}", payload[:65536])
        text = " | ".join(r.decode("ascii") for r in runs[:6])
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"
