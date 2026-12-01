"""Tests for OpenAI-compatible VisionLLMClient and content_filter refusal fallback."""

import json
from pathlib import Path

import httpx
import pytest

from magazine_pdf_to_articles.llm import VisionLLMClient, VisionLLMError


def test_llm_client_content_filter_fallback(tmp_path: Path) -> None:
    img = tmp_path / "page.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")

    seen_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_models.append(body["model"])
        if body["model"] == "primary-vl":
            return httpx.Response(
                200,
                json={
                    "choices": [{"finish_reason": "content_filter", "message": {"content": ""}}]
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps({"entries": []})},
                    }
                ],
                "usage": {"total_tokens": 42},
            },
        )

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as http_client:
        client = VisionLLMClient(
            api_key="sk-test",
            base_url="https://api.example.invalid/v1",
            model="primary-vl",
            fallback_model="backup-vl",
            http_client=http_client,
        )
        result = client.run_json_task(
            task_name="toc_extract",
            instructions="Extract TOC",
            prompt="Read image",
            schema_name="magazine_toc",
            schema={"type": "object", "properties": {"entries": {"type": "array"}}},
            images=[img],
        )

    assert seen_models == ["primary-vl", "backup-vl"]
    assert result == {"entries": []}


def test_llm_client_refusal_without_fallback_raises(tmp_path: Path) -> None:
    img = tmp_path / "page.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"finish_reason": "content_filter", "message": {"content": ""}}]},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        client = VisionLLMClient(
            api_key="sk-test",
            model="primary-vl",
            fallback_model="",
            http_client=http_client,
        )
        with pytest.raises(VisionLLMError, match="content_filter"):
            client.run_json_task(
                task_name="toc_extract",
                instructions="Extract TOC",
                prompt="Read image",
                schema_name="magazine_toc",
                schema={"type": "object"},
                images=[img],
            )
