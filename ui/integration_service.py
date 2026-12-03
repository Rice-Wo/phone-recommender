
import sys
from pathlib import Path

# 找到小組專案根目錄
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

# 匯入組員的模組
from phone_recommender.catalog import load_all
from phone_recommender.recommender import (
    SessionState,
    PreferenceSignal,
    recommend
)

from question_config import IMPORTANCE


# 取得所有手機資料（模組 A）
def get_phones():
    return load_all()

def get_brands():
    phones = get_phones()

    return sorted(
        {phone.brand for phone in phones if phone.brand},
        key=str.casefold
    )


# 建立使用者初始狀態
def create_state(mode="structured"):
    return SessionState(
        interaction_mode=mode,
        intake_complete=False,
        preferences={}
    )


# 將回答轉換成標準偏好訊號
def make_signal(choice):
    weight = IMPORTANCE[choice]

    if weight is None:
        return PreferenceSignal(
            weight=None,
            confidence=0.0,
            status="uncertain",
            source="user",
            confirmed=False
        )

    return PreferenceSignal(
        weight=weight,
        confidence=1.0,
        status="indifferent" if weight == 0 else "known",
        source="user",
        confirmed=True
    )


# 將回答整理成推薦所需的資料

def build_state(
    answers,
    mode="structured",
    constraints=None
):

    # 如果沒有設定硬性條件，就使用空字典
    if constraints is None:
        constraints = {}

    # 將回答轉換成 PreferenceSignal
    preferences = {
        feature: make_signal(choice)
        for feature, choice in answers.items()
    }

    # 建立完整的 SessionState
    return SessionState(
        interaction_mode=mode,
        intake_complete=True,
        preferences=preferences,

        brand=constraints.get("brand"),
        min_ram_gb=constraints.get("min_ram_gb"),
        min_battery_mah=constraints.get("min_battery_mah"),
        max_weight_g=constraints.get("max_weight_g"),
        min_soc_score=constraints.get("min_soc_score"),
        budget_max_twd=constraints.get("budget_max_twd"),
        min_storage_gb=constraints.get("min_storage_gb")
    )



# 呼叫推薦引擎（模組 B）
def get_recommendations(
    state,
    top_k=5,
    allow_unverified=False
):
    return recommend(
        state,
        top_k=top_k,
        allow_unverified_constraints=allow_unverified
    )

# =========================
# Module C：LLM 整合
# =========================

from dataclasses import replace

from phone_recommender.llm import DialogueManager


# 建立對話管理器
def create_manager():
    return DialogueManager()


# 解析使用者文字
def parse_wish(manager, text, state):

    updated_state, tags = manager.parse_user_input(
        text,
        state
    )

    # 由 UI 控制正式推薦的時機
    updated_state = replace(
        updated_state,
        intake_complete=False
    )

    return updated_state, tags


# 取得下一個動態問題
def get_next_question(manager, state):

    feature = manager.pick_next_feature(state)

    # 已無需要追問的特徵
    if feature is None:
        return None

    return manager.generate_followup_question(
        state,
        feature
    )


# 將動態問題的答案寫入共用狀態
def apply_option(state, feature, option):

    signal = PreferenceSignal(
        weight=option.weight,
        confidence=option.confidence,
        status=option.status,
        source="user",
        confirmed=option.confirmed
    )

    preferences = {
        **state.preferences,
        feature: signal
    }

    return replace(
        state,
        preferences=preferences
    )


# 完成需求確認
def complete_state(state):

    return replace(
        state,
        intake_complete=True
    )


# 生成口語化推薦理由
def get_explanation(manager, state, result):

    return manager.explain_recommendations(
        state,
        result
    )
