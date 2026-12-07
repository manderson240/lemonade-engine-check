"""Find what this machine can check: downloaded chat models crossed with installed engines.

Reads only two Lemonade endpoints, /api/v1/models and /api/v1/system-info, so it works on
any Lemonade install. Nothing is loaded here; the caller decides whether to run the plan.
"""

from __future__ import annotations

# LLM recipes from Lemonade's custom-models guide (ryzenai-llm is the Ryzen AI NPU and hybrid
# recipe on Windows). An allowlist, so audio, image and video recipes are never planned; a
# model must also carry the `chat` label.
LLM_RECIPES = (
    "llamacpp",
    "llamacpp-hrx",
    "flm",
    "ryzenai-llm",
    "loom",
    "gufo",
    "vllm",
    "ds4",
    "rocmfpx",
    "halogen",
)
# Lemonade's docs (docs/api/openai.md, "Model Labels") say the `chat` label is what makes a model
# an LLM, and that `vision`, `reasoning`, `tool-calling` and `chat-transcription` are traits of a
# chat model, not modes. So an OCR or vision model that carries `chat` is planned like any other
# chat model, and its check results say whether it answers text requests.
# llama.cpp is the only recipe whose backend is picked at load time.
SELECTABLE_BACKEND = "llamacpp"
CTX_SIZE = 32768


def installed_backends(system_info: dict, recipe: str) -> list[str]:
    backends = ((system_info.get("recipes") or {}).get(recipe) or {}).get("backends") or {}
    if not isinstance(backends, dict):
        return []
    return [
        name
        for name, b in backends.items()
        if isinstance(b, dict) and b.get("state") == "installed"
    ]


def plan(
    models: list[dict],
    system_info: dict,
    max_gb: float = 8.0,
    include: list[str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Return (targets, skipped). Each skipped entry says why, so the plan is auditable."""
    targets, skipped = [], []
    wanted = [w.lower() for w in include or []]
    for m in models:
        mid, recipe = m.get("id") or "", m.get("recipe") or ""
        labels = m.get("labels")

        def skip(why: str, mid=mid) -> None:
            skipped.append({"model": mid, "reason": why})

        if wanted and not any(w in mid.lower() for w in wanted):
            continue
        if not mid or any(t["model"] == mid for t in targets):
            continue
        if not m.get("downloaded"):
            skip("not downloaded")
            continue
        if recipe not in LLM_RECIPES or not isinstance(labels, list) or "chat" not in labels:
            skip(f"not a chat model ({recipe})")
            continue
        size = m.get("size")
        if not isinstance(size, int | float) or size <= 0:
            skip("size unknown, so --max-gb cannot be applied")
            continue
        if size > max_gb:
            skip(f"{size} GB is above --max-gb {max_gb}")
            continue
        backends = installed_backends(system_info, recipe)
        if not backends:
            skip(f"no installed {recipe} backend")
            continue
        for be in backends if recipe == SELECTABLE_BACKEND else backends[:1]:
            opts: dict[str, int | str] = {"ctx_size": CTX_SIZE}
            if recipe == SELECTABLE_BACKEND:
                opts["llamacpp_backend"] = be
            targets.append(
                {
                    "label": f"{recipe}:{be}",
                    "family": mid,
                    "model": mid,
                    "load_options": opts,
                }
            )
    return targets, skipped
