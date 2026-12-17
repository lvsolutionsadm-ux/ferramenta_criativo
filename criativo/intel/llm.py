"""Acesso a modelos de linguagem com visão, com saída estruturada (Pydantic).

Provedores (CRIATIVO_LLM_PROVIDER):
- "gemini" (padrão): API do Google Gemini no plano gratuito. Chave grátis em aistudio.google.com,
  variável GEMINI_API_KEY. Atenção: no plano gratuito o Google pode usar o conteúdo enviado para
  melhorar os produtos dele.
- "ollama": modelo local e gratuito (ex.: qwen3-vl:8b) rodando no Ollama. Nada sai da máquina,
  mas precisa de uma placa de vídeo para ficar rápido. CRIATIVO_OLLAMA_URL, CRIATIVO_LLM_MODEL.
- "claude": API do Claude (paga por uso), opcional. ANTHROPIC_API_KEY.

O conteúdo enviado é uma lista de partes: {"type": "text", "text": ...}, {"type": "image", "path": ...}
ou {"type": "audio", "path": ...} (MP3). Só o Gemini ouve áudio; nos outros provedores a parte de áudio
é trocada por um aviso no texto (supports_audio = False).
"""
from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODELS = {"gemini": "gemini-3.8-flash", "ollama": "qwen3-vl:8b", "claude": "claude-opus-5-5"}
# Nível de raciocínio pedido por tarefa, traduzido para cada provedor.
EFFORT_THINKING = {"low": 1024, "medium": 4096, "high": 8192}
# Esperas (s) entre novas tentativas quando o Gemini está sobrecarregado (503).
GEMINI_RETRY_WAITS = [5, 20]
# Modelos reserva quando o principal está sobrecarregado (o flash-lite costuma responder mesmo em pico).
GEMINI_FALLBACKS = "gemini-3.5-flash-lite,gemini-3.7-flash,gemini-3.1-flash-lite"


class LLMError(RuntimeError):
    pass


class LLM(Protocol):
    def structured(self, system: str, content: list[dict], schema: type[T], effort: str = "high") -> T: ...


def image_block(path: Path, caption: str | None = None) -> list[dict]:
    blocks: list[dict] = []
    if caption:
        blocks.append({"type": "text", "text": caption})
    blocks.append({"type": "image", "path": str(path)})
    return blocks


_MIME = {".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg"}


def mime_of(path: str | Path, default: str = "image/jpeg") -> str:
    return _MIME.get(Path(path).suffix.lower(), default)


def supports_audio(llm) -> bool:
    return bool(getattr(llm, "supports_audio", False))


def _without_audio(content: list[dict]) -> list[dict]:
    out = []
    for c in content:
        if c["type"] == "audio":
            out.append({"type": "text", "text": "(áudio não disponível neste provedor de IA)"})
        else:
            out.append(c)
    return out


def _model(provider: str) -> str:
    return os.environ.get("CRIATIVO_LLM_MODEL") or DEFAULT_MODELS[provider]


class GeminiLLM:
    """Gemini com novas tentativas e modelos reserva.

    No plano gratuito o modelo principal às vezes fica sobrecarregado (503) ou demora minutos para
    responder. Cada chamada tem um tempo limite; se o principal falhar, tenta os modelos reserva
    (CRIATIVO_LLM_FALLBACKS, separados por vírgula; vazio desliga).
    """

    supports_audio = True

    def __init__(self, model: str | None = None, fallbacks: list[str] | None = None):
        from google import genai
        from google.genai import types

        if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
            raise LLMError("defina GEMINI_API_KEY (chave gratuita em aistudio.google.com)")
        self.model = model or _model("gemini")
        if fallbacks is None:
            env = os.environ.get("CRIATIVO_LLM_FALLBACKS", GEMINI_FALLBACKS)
            fallbacks = [m.strip() for m in env.split(",") if m.strip()]
        self.models = [self.model] + [m for m in fallbacks if m != self.model]
        timeout_s = float(os.environ.get("CRIATIVO_LLM_TIMEOUT", "240"))
        self.client = genai.Client(http_options=types.HttpOptions(timeout=int(timeout_s * 1000)))

    def structured(self, system: str, content: list[dict], schema: type[T], effort: str = "high") -> T:
        import httpx
        from google.genai import errors, types

        parts = []
        for c in content:
            if c["type"] == "text":
                parts.append(types.Part.from_text(text=c["text"]))
            else:
                parts.append(types.Part.from_bytes(data=Path(c["path"]).read_bytes(), mime_type=mime_of(c["path"])))
        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=schema,
            thinking_config=types.ThinkingConfig(thinking_budget=EFFORT_THINKING.get(effort, 4096)),
        )
        last: Exception | None = None
        for model in self.models:
            for wait in GEMINI_RETRY_WAITS + [None]:
                try:
                    resp = self.client.models.generate_content(model=model, contents=parts, config=config)
                except errors.ClientError as e:
                    if getattr(e, "code", None) == 429:
                        last = e
                        break  # cota deste modelo esgotada: tenta o próximo
                    raise LLMError(f"erro do Gemini: {e}") from e
                except httpx.TransportError as e:
                    last = e
                    break  # passou do tempo limite ou caiu: não insiste no mesmo modelo
                except errors.ServerError as e:
                    last = e
                    if wait is None:
                        break
                    time.sleep(wait)
                    continue
                if isinstance(resp.parsed, schema):
                    return resp.parsed
                try:
                    return schema.model_validate_json(resp.text or "")
                except ValidationError as e:
                    last = e
                    break
        if isinstance(last, errors.ClientError):
            raise LLMError("limite gratuito do Gemini atingido; tente de novo mais tarde") from last
        if isinstance(last, ValidationError):
            raise LLMError("resposta do Gemini fora do formato esperado") from last
        raise LLMError(f"Gemini indisponível ou lento demais agora: {last}") from last


class OllamaLLM:
    def __init__(self, model: str | None = None, url: str | None = None):
        self.model = model or _model("ollama")
        self.url = (url or os.environ.get("CRIATIVO_OLLAMA_URL", "http://localhost:11434")).rstrip("/")

    def structured(self, system: str, content: list[dict], schema: type[T], effort: str = "high") -> T:
        import httpx

        content = _without_audio(content)
        text = "\n".join(c["text"] for c in content if c["type"] == "text")
        images = [base64.b64encode(Path(c["path"]).read_bytes()).decode() for c in content if c["type"] == "image"]
        msg = {"role": "user", "content": text}
        if images:
            msg["images"] = images
        body = {"model": self.model, "stream": False, "format": schema.model_json_schema(),
                "messages": [{"role": "system", "content": system}, msg], "options": {"temperature": 0.7}}
        try:
            r = httpx.post(f"{self.url}/api/chat", json=body, timeout=900)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"não foi possível usar o Ollama em {self.url}: {e}") from e
        try:
            return schema.model_validate_json(r.json()["message"]["content"])
        except (ValidationError, KeyError, json.JSONDecodeError) as e:
            raise LLMError("resposta do modelo local fora do formato esperado") from e


class ClaudeLLM:
    def __init__(self, model: str | None = None):
        import anthropic

        self.model = model or _model("claude")
        self.client = anthropic.Anthropic()

    def structured(self, system: str, content: list[dict], schema: type[T], effort: str = "high") -> T:
        import anthropic

        blocks = []
        for c in _without_audio(content):
            if c["type"] == "text":
                blocks.append({"type": "text", "text": c["text"]})
            else:
                data = base64.standard_b64encode(Path(c["path"]).read_bytes()).decode()
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": mime_of(c["path"]),
                                                           "data": data}})
        try:
            resp = self.client.beta.messages.parse(
                model=self.model, max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                system=system, output_config={"effort": effort},
                messages=[{"role": "user", "content": blocks}], output_format=schema,
            )
        except anthropic.AuthenticationError as e:
            raise LLMError("chave da API do Claude inválida ou ausente (ANTHROPIC_API_KEY)") from e
        except anthropic.RateLimitError as e:
            raise LLMError("limite de uso da API do Claude atingido") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"erro da API do Claude ({e.status_code}): {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("sem conexão com a API do Claude") from e
        if resp.stop_reason == "refusal":
            raise LLMError("o modelo recusou o pedido")
        if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
            raise LLMError("resposta do modelo incompleta")
        return resp.parsed_output


PROVIDERS = {"gemini": GeminiLLM, "ollama": OllamaLLM, "claude": ClaudeLLM}
_default: LLM | None = None


def get_llm() -> LLM:
    global _default
    if _default is None:
        provider = os.environ.get("CRIATIVO_LLM_PROVIDER", "gemini")
        if provider not in PROVIDERS:
            raise LLMError(f"provedor de IA desconhecido: {provider}")
        _default = PROVIDERS[provider]()
    return _default


def set_llm(llm: LLM | None) -> None:
    """Troca o provedor (testes ou outro modelo)."""
    global _default
    _default = llm
