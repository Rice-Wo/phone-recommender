from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Optional

from phone_recommender.catalog import get_by_slugs
from phone_recommender.recommender import (
    PREFERENCE_LEVEL_WEIGHTS,
    PreferenceSignal,
    RecommendationResult,
    SessionState,
    merge_preferences,
    weight_for_importance,
)
from phone_recommender.recommender.engine import SUPPORTED_PREFERENCES
from .client import LLMClient

FEATURE_LABELS = {
    "performance": "處理器效能",
    "battery": "電池容量",
    "portability": "機身輕巧度",
    "display": "螢幕細緻度",
    "camera": "相機拍照",
    "storage": "儲存容量",
    "price": "價格預算",
}


@dataclass(frozen=True)
class FollowUpOption:
    label: str
    status: str  # "known" | "indifferent" | "uncertain"
    weight: Optional[float]
    confidence: float = 1.0
    confirmed: bool = True


@dataclass(frozen=True)
class FollowUpQuestion:
    feature: str
    question: str
    options: tuple[FollowUpOption, ...]


class DialogueManager:
    def __init__(self, client: Optional[LLMClient] = None) -> None:
        self.client = client or LLMClient()

    def parse_user_input(
        self,
        user_text: str,
        state: SessionState,
    ) -> tuple[SessionState, list[str]]:
        """解析自然語言並回傳 (更新後的不可變 SessionState, 中文條件膠囊清單)。"""
        system_prompt = """
你是智慧型手機推薦系統的語意解析器。請將使用者的口語需求精準轉換為 JSON。

【允許的偏好 key（只能用這 7 個）】：
"performance", "battery", "portability", "display", "camera", "storage", "price"

【偏好級距對照】：
- 非常強調/核心痛點 -> level: "非常重要" (weight 1.0)
- 有明確提到想要 -> level: "重要" (weight 0.75)
- 順便提到/稍微在意 -> level: "有點在意" (weight 0.40)
- 明確說不在乎/沒差 -> status: "indifferent"
- 明確說不知道/沒概念 -> status: "uncertain"

【輸出 JSON 格式（嚴格遵守）】：
{
  "hard_constraints": {
    "brand": null 或字串(如 "Apple", "Samsung", "ASUS"),
    "min_ram_gb": null 或數字(如 8, 12),
    "min_battery_mah": null 或整數(如 5000),
    "max_weight_g": null 或數字(如 190),
    "min_soc_score": null 或數字(重度遊戲可設 75),
    "preferred_os": null 或 "iOS" / "Android",
    "budget_max_twd": null 或整數(僅限明確說出預算上限),
    "min_storage_gb": null 或整數(如 256)
  },
  "preferences": {
    "偏好key": {
      "status": "known" | "indifferent" | "uncertain",
      "level": "非常重要" | "重要" | "有點在意" | null,
      "confirmed": true(使用者直接點名該硬體規格) 或 false(AI從使用情境推測),
      "confidence": 0.6 到 1.0 之間的浮點數
    }
  },
  "usage_scenarios": ["提取出的生活情境短詞，如 打遊戲、追劇、單手操作"],
  "captured_tags": ["給前端顯示的簡短中文膠囊標籤，最多 4 個，如 效能優先、不要太重"],
  "ready_to_recommend": true(使用者明確表示「直接推薦」、「不用再問了」) 或 false
}
"""
        raw_reply = self.client.chat(system_prompt, user_text, json_mode=True, temperature=0.1)

        if not raw_reply:
            return self._fallback_parse(user_text, state)

        try:
            data = json.loads(raw_reply)
        except json.JSONDecodeError:
            return self._fallback_parse(user_text, state)

        hc = data.get("hard_constraints") or {}
        new_prefs: dict[str, PreferenceSignal] = {}

        for key, info in (data.get("preferences") or {}).items():
            if key not in SUPPORTED_PREFERENCES or not isinstance(info, dict):
                continue
            status = info.get("status", "known")
            if status == "uncertain":
                new_prefs[key] = PreferenceSignal(
                    weight=None, confidence=0.0, status="uncertain",
                    source="llm_inference", confirmed=False,
                )
            elif status == "indifferent":
                new_prefs[key] = PreferenceSignal(
                    weight=0.0, confidence=1.0, status="indifferent",
                    source="llm_inference", confirmed=bool(info.get("confirmed", True)),
                )
            else:
                level = info.get("level") or "重要"
                weight = PREFERENCE_LEVEL_WEIGHTS.get(level, 0.75)
                confirmed = bool(info.get("confirmed", False))
                conf = 1.0 if confirmed else float(info.get("confidence", 0.75))
                conf = max(0.1, min(1.0, conf))
                new_prefs[key] = PreferenceSignal(
                    weight=weight, confidence=conf, status="known",
                    source="user" if confirmed else "llm_inference",
                    confirmed=confirmed,
                )

        merged_prefs = merge_preferences(state.preferences, new_prefs) if new_prefs else state.preferences
        scenarios = tuple(dict.fromkeys([*state.usage_scenarios, *(data.get("usage_scenarios") or [])]))
        tags = list(data.get("captured_tags") or [])[:4]

        updated_state = replace(
            state,
            interaction_mode="conversational",
            intake_complete=bool(data.get("ready_to_recommend", state.intake_complete)),
            brand=hc.get("brand") if hc.get("brand") is not None else state.brand,
            min_ram_gb=hc.get("min_ram_gb") if hc.get("min_ram_gb") is not None else state.min_ram_gb,
            min_battery_mah=hc.get("min_battery_mah") if hc.get("min_battery_mah") is not None else state.min_battery_mah,
            max_weight_g=hc.get("max_weight_g") if hc.get("max_weight_g") is not None else state.max_weight_g,
            min_soc_score=hc.get("min_soc_score") if hc.get("min_soc_score") is not None else state.min_soc_score,
            preferred_os=hc.get("preferred_os") if hc.get("preferred_os") is not None else state.preferred_os,
            budget_max_twd=hc.get("budget_max_twd") if hc.get("budget_max_twd") is not None else state.budget_max_twd,
            min_storage_gb=hc.get("min_storage_gb") if hc.get("min_storage_gb") is not None else state.min_storage_gb,
            preferences=merged_prefs,
            usage_scenarios=scenarios,
        )
        return updated_state, tags

    def pick_next_feature(self, state: SessionState) -> Optional[str]:
        """優先挑選尚未確認（confirmed=False）或尚未詢問的可評分特徵。"""
        scorable_priority = ["performance", "battery", "portability", "display"]
        for feat in scorable_priority:
            sig = state.preferences.get(feat)
            if sig is None:
                return feat
            if isinstance(sig, PreferenceSignal) and not sig.confirmed and sig.status != "uncertain":
                return feat
        return None

    def generate_followup_question(
        self,
        state: SessionState,
        feature: Optional[str] = None,
    ) -> FollowUpQuestion:
        """針對指定特徵（或自動挑選未確認特徵）生成生活化追問與 Module B 標準五級選項。"""
        target = feature or self.pick_next_feature(state) or "battery"
        label = FEATURE_LABELS.get(target, target)

        standard_options = (
            FollowUpOption("非常重要", "known", weight_for_importance("非常重要"), 1.0, True),
            FollowUpOption("重要", "known", weight_for_importance("重要"), 1.0, True),
            FollowUpOption("有點在意", "known", weight_for_importance("有點在意"), 1.0, True),
            FollowUpOption("不在意", "indifferent", 0.0, 1.0, True),
            FollowUpOption("不確定", "uncertain", None, 0.0, False),
        )

        system_prompt = (
            "你是智慧型手機推薦顧問。請針對指定的手機規格維度，寫出一句自然、口語、不帶艱澀術語的單輪追問（不超過 35 個中文字），"
            "幫助使用者釐清日常使用習慣。只輸出問題本身，不要加引號或選項。"
        )
        user_prompt = f"要確認的規格維度：{label}（{target}），已知使用者情境：{state.usage_scenarios}"
        question_text = self.client.chat(system_prompt, user_prompt, json_mode=False, temperature=0.5)

        if not question_text:
            default_questions = {
                "performance": "平常會玩大型 3D 遊戲，或是需要同時開很多 App 嗎？",
                "battery": "出門在外時，你會很在意手機電池容量夠不夠大嗎？",
                "portability": "平常習慣單手滑手機，對機身輕巧度有要求嗎？",
                "display": "你常常用手機追劇、看高畫質影片，很在意螢幕細緻度嗎？",
            }
            question_text = default_questions.get(target, f"在挑選手機時，你對「{label}」的重視程度如何？")

        return FollowUpQuestion(
            feature=target,
            question=question_text.strip(),
            options=standard_options,
        )

    def explain_recommendations(
        self,
        state: SessionState,
        result: RecommendationResult,
    ) -> str:
        """根據 Module B 的真實計算結果與資料庫規格，生成零幻覺的顧問解析。"""
        if result.status not in ("ready", "provisional"):
            return "目前尚未產生推薦清單：" + "；".join(result.warnings)

        if not result.items:
            return "目前沒有找到符合條件的手機，建議放寬部分硬性條件再試試看。"

        phones = {p.slug: p for p in get_by_slugs([item.phone_slug for item in result.items])}
        facts_lines: list[str] = []

        for idx, item in enumerate(result.items, start=1):
            p = phones.get(item.phone_slug)
            spec_str = (
                f"品牌:{p.brand}, SoC:{p.soc}(正規化分:{p.normalized_soc_score}), "
                f"RAM:{p.ram_gb}GB, 電池:{p.battery_mah}mAh, 重量:{p.weight_g}g, "
                f"螢幕:{p.display_size_inch}吋/{p.display_ppi}PPI"
                if p else "規格資料從缺"
            )
            facts_lines.append(
                f"第{idx}名：{item.phone_name}｜Fit分數:{item.score}｜資料完整度:{round(item.data_coverage*100)}%\n"
                f"  - 真實規格：{spec_str}\n"
                f"  - 系統判定亮點：{', '.join(item.reasons)}\n"
                f"  - 系統提醒與限制：{', '.join(item.caveats) if item.caveats else '無'}"
            )

        system_prompt = """
你是專業、親切的智慧型手機推薦顧問。請根據【使用者需求】與【系統核對後的真實資料】，為使用者撰寫白話推薦解析。

【嚴格紅線（違反會導致系統失準）】：
1. 事實鎖死：所有數字（電池mAh、重量g、螢幕吋數、PPI、RAM）必須 100% 來自下方提供的資料，嚴禁自行補充價格、相機畫素或未提供的功能。
2. 用語精準：電池容量大只能說「電池容量大」，不可直接宣稱為「實際續航時間一定很長」；重量輕只能說「機身輕巧」，不可誇大為「完整攜帶體驗」。
3. 誠實揭露：必須將每支手機的「系統提醒與限制（caveats）」用貼心顧問語氣轉達給使用者。
4. 結構清晰：為每支手機寫出約 60~90 字的定位點評，並點出它們之間的差異。
"""
        user_prompt = (
            f"使用者情境：{state.usage_scenarios}\n"
            f"整體系統警告：{result.warnings}\n\n"
            + "\n\n".join(facts_lines)
        )

        explanation = self.client.chat(system_prompt, user_prompt, json_mode=False, temperature=0.4)
        if explanation:
            return explanation.strip()

        fallback_parts = ["以下是為你精選的推薦機型與規格重點：\n"]
        for idx, item in enumerate(result.items, start=1):
            fallback_parts.append(
                f"**{idx}. {item.phone_name}**（契合度 {item.score} 分｜資料完整度 {round(item.data_coverage*100)}%）\n"
                f"- 推薦理由：{'、'.join(item.reasons)}\n"
                f"- 貼心提醒：{'；'.join(item.caveats) if item.caveats else '規格資料完整'}"
            )
        return "\n".join(fallback_parts)

    def _fallback_parse(self, user_text: str, state: SessionState) -> tuple[SessionState, list[str]]:
        """無網路或無 API Key 時的關鍵字保底解析，確保離線測試流程不中斷。"""
        updates: dict[str, PreferenceSignal] = {}
        tags: list[str] = []
        if any(k in user_text for k in ("遊戲", "效能", "順暢", "不卡")):
            updates["performance"] = PreferenceSignal(0.75, 0.7, "known", "llm_inference", False)
            tags.append("重視效能")
        if any(k in user_text for k in ("電池", "續航", "電量")):
            updates["battery"] = PreferenceSignal(0.75, 0.7, "known", "llm_inference", False)
            tags.append("重視電池容量")
        if any(k in user_text for k in ("輕", "單手", "好握", "小支")):
            updates["portability"] = PreferenceSignal(0.75, 0.7, "known", "llm_inference", False)
            tags.append("機身輕巧")
        if any(k in user_text for k in ("螢幕", "追劇", "畫質")):
            updates["display"] = PreferenceSignal(0.75, 0.7, "known", "llm_inference", False)
            tags.append("重視螢幕")

        merged = merge_preferences(state.preferences, updates) if updates else state.preferences
        return replace(state, interaction_mode="conversational", preferences=merged), tags


_default_manager: Optional[DialogueManager] = None


def _get_manager() -> DialogueManager:
    global _default_manager
    if _default_manager is None:
        _default_manager = DialogueManager()
    return _default_manager


def parse_user_input(user_text: str, state: SessionState) -> tuple[SessionState, list[str]]:
    return _get_manager().parse_user_input(user_text, state)


def generate_followup_question(state: SessionState, feature: Optional[str] = None) -> FollowUpQuestion:
    return _get_manager().generate_followup_question(state, feature)


def explain_recommendations(state: SessionState, result: RecommendationResult) -> str:
    return _get_manager().explain_recommendations(state, result)