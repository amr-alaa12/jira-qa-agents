"""
Model Gateway for GP27 / SWE12 Jira UI Automation System Using Self-Healing.
Task 4 (Ahmed) - Single entry point for all LLM provider calls with retries,
exponential backoff, and JSONL usage/cost logging.
"""

from __future__ import annotations

import json
import logging
import os
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

# Import shared Pydantic schemas from backend/schemas.py (Task 2 - Amr).
# Fallback definitions allow standalone testing before schemas.py is pulled.
try:
    from backend.schemas import ModelRequest, ModelResponse  # type: ignore
except ImportError:
    from pydantic import BaseModel

    class ModelRequest(BaseModel):
        model_name: str
        prompt: str
        max_tokens: int = 2048

    class ModelResponse(BaseModel):
        model_name: str
        text: str
        tokens_in: int = 0
        tokens_out: int = 0
        seconds: float = 0.0
        cost: float = 0.0


logger = logging.getLogger(__name__)

DEFAULT_LOG_PATH = Path("storage/logs/model_calls.jsonl")


class BaseProvider(ABC):
    """Abstract base class that every LLM provider must implement."""

    name: str = "base"

    @abstractmethod
    def call(self, request: ModelRequest) -> ModelResponse:
        """Execute a single model call and return a standardized ModelResponse."""
        raise NotImplementedError


class MockProvider(BaseProvider):
    """Deterministic mock provider for unit tests and offline development."""

    def __init__(self, fixed_text: str = "mock response", name: str = "mock"):
        self.fixed_text = fixed_text
        self.name = name
        self.call_count = 0

    def call(self, request: ModelRequest) -> ModelResponse:
        self.call_count += 1
        start = time.perf_counter()
        tokens_in = max(1, len(request.prompt.split()))
        tokens_out = max(1, len(self.fixed_text.split()))
        elapsed = time.perf_counter() - start
        return ModelResponse(
            model_name=request.model_name,
            text=self.fixed_text,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            seconds=round(elapsed, 6),
            cost=0.0,
        )


class GeminiProvider(BaseProvider):
    """Google Gemini API provider (free tier available via Google AI Studio)."""

    def __init__(
        self,
        model_id: str = "gemini-2.0-flash",
        api_key_env: str = "GEMINI_API_KEY",
        cost_per_1m_in: float = 0.0,
        cost_per_1m_out: float = 0.0,
    ):
        self.name = model_id
        self.model_id = model_id
        self.api_key_env = api_key_env
        self.cost_per_1m_in = cost_per_1m_in
        self.cost_per_1m_out = cost_per_1m_out

    def call(self, request: ModelRequest) -> ModelResponse:
        import urllib.request

        api_key = os.getenv(self.api_key_env)
        if not api_key:
            raise RuntimeError(f"Missing environment variable: {self.api_key_env}")

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model_id}:generateContent?key={api_key}"
        )
        payload = {
            "contents": [{"parts": [{"text": request.prompt}]}],
            "generationConfig": {"maxOutputTokens": request.max_tokens},
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"}, method="POST"
        )

        start = time.perf_counter()
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        elapsed = time.perf_counter() - start

        text = ""
        candidates = body.get("candidates", [])
        if candidates:
            parts = candidates[0].get("content", {}).get("parts", [])
            text = "".join(p.get("text", "") for p in parts)

        usage = body.get("usageMetadata", {})
        tokens_in = int(usage.get("promptTokenCount", 0))
        tokens_out = int(usage.get("candidatesTokenCount", 0))
        cost = (tokens_in / 1_000_000) * self.cost_per_1m_in + (
            tokens_out / 1_000_000
        ) * self.cost_per_1m_out

        return ModelResponse(
            model_name=request.model_name,
            text=text,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            seconds=round(elapsed, 4),
            cost=round(cost, 6),
        )


class OpenAICompatibleProvider(BaseProvider):
    """Provider for Groq, OpenAI, OpenRouter, or local Ollama OpenAI-compatible APIs."""

    def __init__(
        self,
        model_id: str,
        base_url: str,
        api_key_env: str = "GROQ_API_KEY",
        cost_per_1m_in: float = 0.0,
        cost_per_1m_out: float = 0.0,
        system_prompt: str = "",
        timeout_seconds: float = 60,
        api_key: str = "",
    ):
        self.name = model_id
        self.model_id = model_id
        self.base_url = base_url.rstrip("/")
        self.system_prompt = system_prompt
        self.timeout_seconds = timeout_seconds
        self.api_key = api_key  # empty: read from the environment
        self.api_key_env = api_key_env
        self.cost_per_1m_in = cost_per_1m_in
        self.cost_per_1m_out = cost_per_1m_out

    def call(self, request: ModelRequest) -> ModelResponse:
        import urllib.request

        api_key = self.api_key or os.getenv(self.api_key_env)
        if not api_key:
            raise RuntimeError(f"Missing environment variable: {self.api_key_env}")

        messages = [{"role": "user", "content": request.prompt}]
        if self.system_prompt:
            messages.insert(0, {"role": "system", "content": self.system_prompt})
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model_id,
            "messages": messages,
            "max_tokens": request.max_tokens,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
        )

        start = time.perf_counter()
        with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        elapsed = time.perf_counter() - start

        text = body["choices"][0]["message"]["content"]
        usage = body.get("usage", {})
        tokens_in = int(usage.get("prompt_tokens", 0))
        tokens_out = int(usage.get("completion_tokens", 0))
        cost = (tokens_in / 1_000_000) * self.cost_per_1m_in + (
            tokens_out / 1_000_000
        ) * self.cost_per_1m_out

        return ModelResponse(
            model_name=request.model_name,
            text=text,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            seconds=round(elapsed, 4),
            cost=round(cost, 6),
        )


class ModelGateway:
    """Routes all model requests through registered providers with retry and logging."""

    def __init__(
        self,
        log_path: Optional[Path] = None,
        max_retries: int = 3,
        base_delay_seconds: float = 0.5,
    ):
        self.providers: Dict[str, BaseProvider] = {}
        self.log_path = Path(log_path) if log_path else DEFAULT_LOG_PATH
        self.max_retries = max_retries
        self.base_delay_seconds = base_delay_seconds

    def register(self, role_name: str, provider: BaseProvider) -> None:
        """Register a provider under a role key such as 'A', 'B', 'C', or 'D'."""
        self.providers[role_name] = provider

    def _log_call(
        self,
        request: ModelRequest,
        response: Optional[ModelResponse],
        attempts: int,
        error: Optional[str] = None,
    ) -> None:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "model": request.model_name,
            "attempts": attempts,
            "tokens_in": response.tokens_in if response else 0,
            "tokens_out": response.tokens_out if response else 0,
            "seconds": response.seconds if response else 0.0,
            "cost": response.cost if response else 0.0,
            "error": error,
        }
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except OSError as exc:  # e.g. Vercel's read-only disk: keep the answer
            logger.warning("Could not write the model call log: %s", exc)

    def generate(self, request: ModelRequest) -> ModelResponse:
        """Call the registered provider with exponential backoff retries and JSONL logging."""
        if request.model_name not in self.providers:
            raise KeyError(
                f"No provider registered for model role '{request.model_name}'. "
                f"Registered: {list(self.providers.keys())}"
            )

        provider = self.providers[request.model_name]
        last_exc: Optional[Exception] = None

        for attempt in range(1, self.max_retries + 1):
            try:
                response = provider.call(request)
                self._log_call(request, response, attempts=attempt)
                return response
            except TimeoutError as exc:
                # The same request would time out again, and the model is still busy.
                self._log_call(request, None, attempts=attempt, error=str(exc))
                raise RuntimeError(
                    f"Model '{request.model_name}' did not answer in time."
                ) from exc
            except Exception as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(self.base_delay_seconds * (2 ** (attempt - 1)))

        self._log_call(request, None, attempts=self.max_retries, error=str(last_exc))
        raise RuntimeError(
            f"ModelGateway failed for '{request.model_name}' after {self.max_retries} attempts: {last_exc}"
        ) from last_exc


def trained_model_provider(
    model_name: str, server_url: str, api_key: str = ""
) -> OpenAICompatibleProvider:
    """Our trained Model "A" or "B", served by ``ai_models/server.py``."""
    from ai_models.prompts import SYSTEM_GEN

    return OpenAICompatibleProvider(
        model_id=f"model_{model_name.lower()}",
        base_url=f"{server_url.rstrip('/')}/v1",
        api_key_env=f"MODEL_{model_name}_API_KEY",
        api_key=api_key,
        system_prompt=SYSTEM_GEN,
        timeout_seconds=280,  # below Vercel's 300 s limit for one request
    )


def build_default_gateway(use_mocks: bool = True) -> ModelGateway:
    """Factory helper returning a gateway pre-registered for roles A, B, C, and D."""
    gw = ModelGateway()
    if use_mocks:
        gw.register("A", MockProvider("mock output from A", name="mock-A"))
        gw.register("B", MockProvider("mock output from B", name="mock-B"))
        gw.register("C", MockProvider('{"score": 0.9, "feedback": "Looks good"}', name="mock-C"))
        gw.register("D", MockProvider('{"category": "code_bug", "reason": "Assertion failed"}', name="mock-D"))
    else:
        gw.register("A", trained_model_provider("A", os.getenv("MODEL_A_URL", "")))
        gw.register("B", trained_model_provider("B", os.getenv("MODEL_B_URL", "")))
        gw.register("C", GeminiProvider("gemini-2.0-flash"))
        gw.register(
            "D",
            OpenAICompatibleProvider(
                model_id="llama-3.1-8b-instant",
                base_url="https://api.groq.com/openai/v1",
                api_key_env="GROQ_API_KEY",
            ),
        )
    return gw
