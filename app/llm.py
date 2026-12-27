from __future__ import annotations

import json
import logging
from typing import Iterator

import httpx

from app.runtime_auth import get_gemini_api_key, get_gemini_model

logger = logging.getLogger(__name__)

OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "gemma3:4b"
LOCAL_MODEL_NAME = DEFAULT_OLLAMA_MODEL


def is_ollama_available() -> bool:
    try:
        resp = httpx.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=1.5)
        if resp.status_code == 200:
            models = resp.json().get("models", [])
            return any(LOCAL_MODEL_NAME in m.get("name", "") for m in models)
    except Exception:
        pass
    return False


class LLMBrain:
    """Bộ não suy luận & chuốt từ của Agent:
    - Ưu tiên 1: Local LLM gemma3:4b qua Ollama (100% miễn phí, offline, an toàn).
    - Ưu tiên 2: Gemini Cloud qua google-genai (nếu có key).
    - Ưu tiên 3: Deterministic Fallback (không để crash hệ thống).
    """

    def __init__(self, preferred_backend: str = "auto") -> None:
        self.preferred_backend = preferred_backend

    def stream_polish(self, prompt: str, system_instruction: str = "") -> Iterator[str]:
        full_prompt = f"{system_instruction}\n\n{prompt}" if system_instruction else prompt

        # Chế độ thuần tất định: không gọi LLM
        if self.preferred_backend == "deterministic":
            return

        # 1. Thử gọi Local LLM gemma3:4b qua Ollama
        if self.preferred_backend in {"auto", "ollama", "local_ollama"} and is_ollama_available():
            try:
                with httpx.stream(
                    "POST",
                    f"{OLLAMA_BASE_URL}/api/generate",
                    json={
                        "model": LOCAL_MODEL_NAME,
                        "prompt": full_prompt,
                        "stream": True,
                        "options": {
                            "temperature": 0.2, # Giữ nhiệt độ thấp để chuốt từ chính xác, chống bịa đặt
                        },
                    },
                    timeout=45.0,
                ) as response:
                    if response.status_code == 200:
                        has_tokens = False
                        for line in response.iter_lines():
                            if line:
                                try:
                                    chunk = json.loads(line)
                                    text = chunk.get("response", "")
                                    if text:
                                        has_tokens = True
                                        yield text
                                except Exception:
                                    continue
                        if has_tokens:
                            return
            except Exception as exc:
                logger.warning("Local Ollama inference failed, trying fallback: %s", exc)

        # 2. Thử gọi Gemini Cloud nếu có API key
        gemini_key = get_gemini_api_key()
        if gemini_key and self.preferred_backend in {"auto", "gemini"}:
            gemini_model = get_gemini_model()
            try:
                from google import genai

                client = genai.Client(api_key=gemini_key)
                response = client.models.generate_content_stream(model=gemini_model, contents=full_prompt)
                has_tokens = False
                for chunk in response:
                    if chunk.text:
                        has_tokens = True
                        yield chunk.text
                if has_tokens:
                    return
            except Exception as exc:
                logger.warning("Gemini cloud generation failed: %s", exc)
                if self.preferred_backend == "gemini":
                    yield f"*(Không gọi được Gemini `{gemini_model}`: {exc})*\n\n"
                    return

        # 3. Fallback: Nếu không có LLM nào chạy được, trả về thông báo và toàn bộ facts sạch
        yield "*(Gợi ý: Khởi động Ollama `gemma3:4b` hoặc nhập Gemini API key để kích hoạt bộ não chuốt từ AI)*\n\n"

    def polish(self, prompt: str, system_instruction: str = "") -> str:
        return "".join(self.stream_polish(prompt, system_instruction=system_instruction))
