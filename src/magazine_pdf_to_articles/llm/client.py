"""OpenAI-compatible Vision LLM client with strict JSON Schema output and refusal fallback."""

from __future__ import annotations

import base64
import json
import logging
import mimetypes
import os
import time
from importlib import resources
from pathlib import Path

import httpx

log = logging.getLogger("magazine_pdf_to_articles")


class VisionLLMError(RuntimeError):
    """Raised when a Vision LLM call fails after configured retries."""


class ContentRefusal(VisionLLMError):
    """Raised when the primary model triggers finish_reason='content_filter'."""


def load_prompt_text(filename: str) -> str:
    return (resources.files("magazine_pdf_to_articles.llm") / "prompts" / filename).read_text(
        encoding="utf-8"
    ).strip()


def load_prompt_json(filename: str) -> dict:
    return json.loads(load_prompt_text(filename))


def _load_dotenv_if_present() -> None:
    env_path = Path.cwd() / ".env"
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _image_data_url(image_path: Path) -> str:
    mime = mimetypes.guess_type(image_path.name)[0] or "image/png"
    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


class VisionLLMClient:
    """OpenAI-compatible multimodal JSON-schema client.

    Reads standard environment variables by default:
    - LLM_API_KEY (fallback: OPENAI_API_KEY)
    - LLM_BASE_URL (default: https://api.openai.com/v1)
    - LLM_MODEL (default: gpt-4o-mini)
    - LLM_FALLBACK_MODEL (optional fallback when primary hits content_filter)
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        fallback_model: str | None = None,
        timeout_sec: float = 180.0,
        retries: int = 2,
        http_client: httpx.Client | None = None,
    ) -> None:
        _load_dotenv_if_present()
        self.api_key = api_key or os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
        self.base_url = (
            base_url or os.environ.get("LLM_BASE_URL") or "https://api.openai.com/v1"
        ).rstrip("/")
        self.model = model or os.environ.get("LLM_MODEL") or "gpt-4o-mini"
        self.fallback_model = (
            fallback_model
            if fallback_model is not None
            else (os.environ.get("LLM_FALLBACK_MODEL") or "")
        )
        self.timeout_sec = timeout_sec
        self.retries = retries
        self._http_client = http_client

    @classmethod
    def is_configured(cls) -> bool:
        _load_dotenv_if_present()
        return bool(os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY"))

    def run_json_task(
        self,
        task_name: str,
        instructions: str,
        prompt: str,
        schema_name: str,
        schema: dict,
        images: list[Path],
        image_detail: str | None = None,
        max_tokens: int | None = None,
    ) -> dict:
        """Execute a multimodal JSON-schema task, falling back automatically on content_filter."""
        if not self.api_key:
            raise VisionLLMError(
                "Missing LLM_API_KEY (or OPENAI_API_KEY). Set it in your environment, "
                "use .env, or pass --no-llm to run heuristic mode."
            )
        try:
            return self._call_model(
                task_name=task_name,
                model_name=self.model,
                instructions=instructions,
                prompt=prompt,
                schema_name=schema_name,
                schema=schema,
                images=images,
                image_detail=image_detail,
                max_tokens=max_tokens,
            )
        except ContentRefusal as exc:
            if not self.fallback_model or self.fallback_model == self.model:
                raise VisionLLMError(
                    f"Task {task_name!r} refused by {self.model!r} (content_filter) "
                    "and no LLM_FALLBACK_MODEL is configured."
                ) from exc
            log.warning(
                "[llm:%s] primary model %s hit content_filter; retrying with fallback %s",
                task_name,
                self.model,
                self.fallback_model,
            )
            return self._call_model(
                task_name=task_name,
                model_name=self.fallback_model,
                instructions=instructions,
                prompt=prompt,
                schema_name=schema_name,
                schema=schema,
                images=images,
                image_detail=image_detail,
                max_tokens=max_tokens,
            )

    def _call_model(
        self,
        task_name: str,
        model_name: str,
        instructions: str,
        prompt: str,
        schema_name: str,
        schema: dict,
        images: list[Path],
        image_detail: str | None,
        max_tokens: int | None,
    ) -> dict:
        url = f"{self.base_url}/chat/completions"
        user_content: list[dict] = [{"type": "text", "text": prompt}]
        for img in images:
            image_obj: dict[str, str] = {"url": _image_data_url(img)}
            if image_detail:
                image_obj["detail"] = image_detail
            user_content.append({"type": "image_url", "image_url": image_obj})

        payload: dict = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": user_content},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "schema": schema,
                    "strict": True,
                },
            },
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        last_err = ""
        owns_client = self._http_client is None
        client = self._http_client or httpx.Client(timeout=self.timeout_sec)
        try:
            for attempt in range(1, self.retries + 2):
                log.info(
                    "[llm:%s] model=%s images=%d attempt=%d",
                    task_name,
                    model_name,
                    len(images),
                    attempt,
                )
                try:
                    resp = client.post(url, headers=headers, json=payload)
                except httpx.TimeoutException:
                    last_err = f"timeout after {self.timeout_sec}s"
                    continue
                except httpx.HTTPError as exc:
                    last_err = f"http error: {exc}"
                    time.sleep(min(2 * attempt, 4))
                    continue

                if resp.status_code != 200:
                    last_err = f"HTTP {resp.status_code}: {resp.text[-400:]}"
                    time.sleep(min(2 * attempt, 4))
                    continue

                try:
                    body = resp.json()
                    choice = body["choices"][0]
                    if choice.get("finish_reason") == "content_filter":
                        raise ContentRefusal(f"{model_name} content_filter")
                    raw_content = choice["message"]["content"]
                    if isinstance(raw_content, dict):
                        return raw_content
                    parsed = json.loads(raw_content)
                except ContentRefusal:
                    raise
                except (ValueError, KeyError, IndexError, TypeError) as exc:
                    last_err = f"invalid JSON response: {exc}"
                    continue

                tokens = body.get("usage", {}).get("total_tokens", "?")
                log.info("[llm:%s] ok (tokens=%s)", task_name, tokens)
                return parsed
        finally:
            if owns_client:
                client.close()

        raise VisionLLMError(f"Task {task_name!r} failed after {self.retries + 1} attempts: {last_err}")
