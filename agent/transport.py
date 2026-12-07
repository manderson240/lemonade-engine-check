"""How the agent talks to Lemonade.

The default is AMD's GAIA SDK (`gaia.llm.lemonade_client.LemonadeClient`, the
official Python client for Lemonade). The agent's routing fields (`metadata` with
the tool error streak, `route_trace`) pass straight through its chat_completions,
and Lemonade's routing decision comes back in the response body.

A plain HTTP client (`enginecheck.client.LemonadeClient`) is the fallback when GAIA
is not installed. The engine checks always use the plain client, because they
inspect raw streaming chunks and headers.
"""

from __future__ import annotations

import os
import time

from enginecheck.client import LemonadeClient, ServerError


class GaiaTransport:
    """Adapter with the same chat(payload) -> (body, seconds) shape as LemonadeClient."""

    name = "gaia"

    def __init__(self, server: str, timeout: int = 600):
        # One attempt per request: the agent's own step budget is the only retry, so a
        # malformed model output is not re-sent five times, and every arm and transport
        # retries identically. Override by setting the variable before starting.
        os.environ.setdefault("GAIA_LLM_RETRY_ATTEMPTS", "1")
        from gaia.llm.lemonade_client import LemonadeClient as GaiaClient  # optional dependency

        self.client = GaiaClient(base_url=server.rstrip("/") + "/api/v1", verbose=False)
        self.timeout = timeout

    def chat(self, payload: dict) -> tuple[dict, float]:
        body = dict(payload)
        model, messages = body.pop("model"), body.pop("messages")
        t0 = time.perf_counter()
        try:
            out = self.client.chat_completions(
                model=model,
                messages=messages,
                timeout=self.timeout,
                auto_download=False,
                **body,
            )
        except Exception as e:  # GAIA raises its own types; the loop handles ServerError
            raise ServerError(0, f"{type(e).__name__}: {e}") from e
        if not isinstance(out, dict):  # only a streaming call returns a generator
            raise ServerError(0, "expected a non-streaming chat completion")
        return out, time.perf_counter() - t0


def make_transport(server: str, kind: str = "auto"):
    """'gaia', 'http', or 'auto' (GAIA when installed)."""
    if kind in ("gaia", "auto"):
        try:
            return GaiaTransport(server)
        except ImportError:
            if kind == "gaia":
                raise
    client = LemonadeClient(server)
    client.name = "http"
    return client
