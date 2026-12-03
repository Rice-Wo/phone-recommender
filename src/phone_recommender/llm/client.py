from __future__ import annotations

import json
import os
import urllib.request
from typing import Any, Optional

from openai import OpenAI

# 統一採用繁體中文理解與 JSON 結構化輸出表現最穩定的 Qwen 系列（高階 / 中階 / 入門三級）
SUPPORTED_CHINESE_MODELS = (
    "qwen2.5:7b",
    "qwen3.5:4b",
    "qwen2.5:3b",
)


def _is_local_ollama_running(base_url: str, timeout: float = 0.5) -> bool:
    """快速探測本機 Ollama 服務是否正在運作。"""
    health_url = base_url.rstrip("/")
    if health_url.endswith("/v1"):
        health_url = health_url[:-3]
    try:
        with urllib.request.urlopen(health_url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _resolve_ollama_model(ollama_url: str, timeout: float = 1.5) -> str:
    """從本機已安裝模型中挑選最適合的對話模型：手動指定 -> Qwen 白名單 -> 容量最大對話模型。"""
    env_model = os.getenv("OLLAMA_MODEL", "").strip()
    if env_model:
        return env_model

    tags_url = ollama_url.rstrip("/")
    if tags_url.endswith("/v1"):
        tags_url = tags_url[:-3]
    tags_url += "/api/tags"

    try:
        with urllib.request.urlopen(tags_url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = data.get("models", [])
            installed = {m["name"] for m in models if m.get("name")}

            # 1. 優先挑選繁中與 JSON 表現穩定的 Qwen 白名單模型
            for candidate in SUPPORTED_CHINESE_MODELS:
                if candidate in installed:
                    return candidate

            # 2. 若無白名單模型，排除 embed 向量模型後，依容量由大到小自動挑選最強對話模型
            chat_models = [
                m["name"]
                for m in sorted(models, key=lambda x: x.get("size", 0), reverse=True)
                if m.get("name") and "embed" not in m["name"].lower()
            ]
            if chat_models:
                return chat_models[0]
    except Exception:
        pass

    return "qwen2.5:7b"


class LLMClient:
    """自動偵測連線器：優先使用本機運行中的 Ollama -> 其次通用 OpenAI 相容端點 / 雲端 Gemini -> 最後 Mock 保底。"""

    def __init__(self) -> None:
        self.client: Optional[OpenAI] = None
        self.model: str = ""
        self.mode: str = "mock"

        ollama_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
        # 同時相容 LLM_* 與標準 OPENAI_* 環境變數，方便組員直接切換 llama-server 或其他端點
        api_key = (os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()
        custom_base_url = (os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "").strip()
        custom_model = (os.getenv("LLM_MODEL") or os.getenv("OPENAI_MODEL") or "").strip()
        force_provider = os.getenv("LLM_PROVIDER", "").strip().lower()

        # 1. 若明確指定 ollama，或未指定其他端點且偵測到本機正在執行 Ollama -> 優先採用本地端
        if force_provider == "ollama" or (
            force_provider not in ("gemini", "openai", "custom")
            and not custom_base_url
            and _is_local_ollama_running(ollama_url)
        ):
            self.client = OpenAI(base_url=ollama_url, api_key="ollama")
            self.model = _resolve_ollama_model(ollama_url)
            self.mode = "ollama"
            print(f"[LLMClient] 已連線本機 Ollama | 使用模型：{self.model}")
        # 2. 設定了自訂端點（如老師課堂的 llama-server）或 API Key（如雲端 Gemini）
        elif api_key or custom_base_url:
            base_url = custom_base_url or "https://generativelanguage.googleapis.com/v1beta/openai/"
            self.client = OpenAI(base_url=base_url, api_key=api_key or "no-key")
            self.model = custom_model or "gemini-2.5-flash"
            self.mode = "custom" if ("localhost" in base_url or "127.0.0.1" in base_url) else "gemini"
            label = "本機自訂端點" if self.mode == "custom" else "雲端 API"
            print(f"[LLMClient] 已連線{label} ({base_url}) | 使用模型：{self.model}")
        # 3. 兩者都沒有 -> 維持 self.mode = "mock" 保底模式
        else:
            print("[LLMClient] 未偵測到可用 LLM，目前使用 Mock 保底模式")

    @property
    def is_available(self) -> bool:
        return self.client is not None

    def get_status_label(self) -> str:
        """回傳適合直接顯示在前端介面的目前 AI 引擎狀態標籤。"""
        if self.mode == "ollama":
            return f"🟢 本機 AI ({self.model})"
        if self.mode == "custom":
            return f"🟢 本機自訂端點 ({self.model})"
        if self.mode == "gemini":
            return f"🔵 雲端 AI ({self.model})"
        return "🟡 Mock 保底模式（離線規則）"

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        json_mode: bool = False,
        temperature: float = 0.2,
    ) -> Optional[str]:
        """發送對話請求；任何連線或格式異常皆回傳 None，由上層無縫切換保底規則。"""
        if not self.is_available:
            return None

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            resp = self.client.chat.completions.create(**kwargs)
            content = (resp.choices[0].message.content or "").strip()
            if json_mode and content.startswith("```"):
                content = content.strip("`").removeprefix("json").strip()
            return content or None
        except Exception as exc:
            print(f"[LLMClient 警告] ({self.mode}/{self.model}) 呼叫失敗，切換保底模式：{exc}")
            return None