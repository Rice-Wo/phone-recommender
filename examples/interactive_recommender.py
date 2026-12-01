"""SmartPick 終端機互動式推薦測試工具。

在專案根目錄執行：
    PYTHONPATH=src python examples/interactive_recommender.py
Windows PowerShell：
    $env:PYTHONPATH = "src"
    uv run python examples/interactive_recommender.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# 允許直接執行 examples/ 下的腳本，不必先安裝成套件。
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from phone_recommender.catalog import load_all
from phone_recommender.recommender import (
    PreferenceSignal,
    SessionState,
    recommend,
)

FEATURES = {
    "1": ("performance", "處理器效能"),
    "2": ("battery", "電池容量"),
    "3": ("portability", "輕巧程度（重量）"),
    "4": ("display", "螢幕細緻度（PPI）"),
    "5": ("camera", "相機能力（目前無可用評分資料）"),
    "6": ("storage", "儲存容量（目前資料缺漏）"),
    "7": ("price", "價格（目前無官方售價資料）"),
}
IMPORTANCE_OPTIONS = {
    "1": ("非常重要", 1.00),
    "2": ("重要", 0.75),
    "3": ("有點在意", 0.40),
    "4": ("不在意", 0.00),
    "5": ("不確定", None),
}


def ask_text(prompt: str, default: str = "") -> str:
    answer = input(f"{prompt}" + (f" [{default}]" if default else "") + "：").strip()
    return answer or default


def ask_number(prompt: str, cast, *, minimum=None, maximum=None):
    while True:
        raw = input(f"{prompt}（直接 Enter 略過）：").strip()
        if not raw:
            return None
        try:
            value = cast(raw)
            if minimum is not None and value < minimum:
                raise ValueError
            if maximum is not None and value > maximum:
                raise ValueError
            return value
        except ValueError:
            bounds = []
            if minimum is not None:
                bounds.append(f"至少 {minimum}")
            if maximum is not None:
                bounds.append(f"至多 {maximum}")
            print("輸入格式不正確" + ("，" + "、".join(bounds) if bounds else "") + "，請重試。")


def choose_preferences() -> dict[str, PreferenceSignal]:
    print("\n【偏好設定】請選擇要納入排序的項目，可輸入多個編號，以逗號分隔。")
    for key, (name, label) in FEATURES.items():
        print(f"  {key}. {label}")
    raw = ask_text("選擇項目，例如 1,2,3", "1,2")
    selected = list(dict.fromkeys(x.strip() for x in raw.split(",") if x.strip()))
    invalid = [x for x in selected if x not in FEATURES]
    if invalid:
        print(f"忽略無效編號：{', '.join(invalid)}")

    preferences = {}
    for number in selected:
        if number not in FEATURES:
            continue
        key, label = FEATURES[number]
        print(f"\n{label}的重要程度：")
        for option, (name, weight) in IMPORTANCE_OPTIONS.items():
            print(f"  {option}. {name}" + (f"（{weight:.2f}）" if weight is not None else ""))
        choice = ask_text("請選擇 1–5", "2")
        while choice not in IMPORTANCE_OPTIONS:
            choice = ask_text("請輸入 1–5", "2")
        name, weight = IMPORTANCE_OPTIONS[choice]
        if weight is None:
            preferences[key] = PreferenceSignal(
                weight=None, confidence=0.0, status="uncertain",
                source="interactive_cli", confirmed=False,
            )
        elif weight == 0:
            preferences[key] = PreferenceSignal(
                weight=0.0, confidence=1.0, status="indifferent",
                source="interactive_cli", confirmed=True,
            )
        else:
            preferences[key] = PreferenceSignal(
                weight=weight, confidence=1.0, status="known",
                source="interactive_cli", confirmed=True,
            )
    return preferences


def choose_brand(catalog) -> str | None:
    brands = sorted({p.brand for p in catalog if p.brand}, key=str.casefold)
    print("\n【硬性條件】品牌（可略過）")
    print("  " + "、".join(brands))
    value = ask_text("只推薦指定品牌")
    if not value:
        return None
    match = next((b for b in brands if b.casefold() == value.casefold()), None)
    if match:
        return match
    print("找不到完全相符的品牌，這項條件將略過。")
    return None


def show_result(result) -> None:
    print("\n" + "=" * 58)
    print("SmartPick 推薦結果")
    print("=" * 58)
    print(f"狀態：{result.status}")
    print(f"資料庫手機數：{result.candidate_count} | 硬性條件篩選後：{result.filtered_count}")

    if result.unverified_constraints:
        print("\n尚未驗證的硬性條件：")
        for item in result.unverified_constraints:
            print(f"  - {item}")
    if result.warnings:
        print("\n系統提醒：")
        for warning in result.warnings:
            print(f"  - {warning}")

    if not result.items:
        print("\n目前沒有可顯示的推薦項目。")
        return

    for index, item in enumerate(result.items, 1):
        fit = f"{item.score:.2f}/100" if item.score is not None else "無法計算"
        print(f"\n#{index} {item.phone_name}")
        print(f"  Fit Score：{fit}")
        print(f"  Data Coverage：{item.data_coverage * 100:.1f}%")
        if item.score_breakdown:
            print("  特徵分數：")
            for key, score in item.score_breakdown.items():
                label = FEATURES_LABELS.get(key, key)
                print(f"    - {label}：{score:.2f}")
        if item.reasons:
            print("  推薦理由：")
            for reason in item.reasons:
                print(f"    - {reason}")
        if item.caveats:
            print("  注意事項：")
            for caveat in item.caveats:
                print(f"    - {caveat}")


FEATURES_LABELS = {key: label for key, label in FEATURES.values()}


def run() -> int:
    print("\nSmartPick｜互動式推薦測試工具 v1.0")
    print("本工具會直接呼叫專案現有推薦引擎，不會另行計算推薦分數。")
    try:
        catalog = load_all()
    except Exception as exc:
        print(f"\n無法讀取手機資料庫：{exc}")
        return 1
    if not catalog:
        print("\n資料庫沒有手機資料，無法進行推薦。")
        return 1
    print(f"\n已載入 {len(catalog)} 支手機。")

    preferences = choose_preferences()
    if not any(
        isinstance(v, PreferenceSignal) and v.status == "known"
        and v.weight is not None and v.weight > 0 and v.confidence > 0
        for v in preferences.values()
    ):
        print("\n提醒：目前沒有可計分的正有效權重。至少選一項「有點在意」以上的偏好。")
        return 0

    brand = choose_brand(catalog)
    print("\n【其他硬性條件】直接 Enter 代表不限制。")
    min_ram = ask_number("最低 RAM（GB）", float, minimum=0)
    min_battery = ask_number("最低電池容量（mAh）", int, minimum=0)
    max_weight = ask_number("最高重量（g）", float, minimum=0)
    min_soc = ask_number("最低處理器效能分數（約 0–100）", float, minimum=0, maximum=100)
    budget = ask_number("最高預算（新台幣；目前缺少官方售價資料）", int, minimum=0)
    min_storage = ask_number("最低儲存容量（GB；目前資料缺漏）", int, minimum=1)

    top_k = ask_number("顯示幾筆推薦", int, minimum=1) or 5
    allow_unverified = False
    if budget is not None or min_storage is not None:
        print("\n你設定了目前資料庫無法完整驗證的硬性條件。")
        answer = ask_text("是否仍要查看「暫定候選」？輸入 y 才允許", "n").casefold()
        allow_unverified = answer == "y"

    state = SessionState(
        interaction_mode="structured",
        intake_complete=True,
        brand=brand,
        min_ram_gb=min_ram,
        min_battery_mah=min_battery,
        max_weight_g=max_weight,
        min_soc_score=min_soc,
        budget_max_twd=budget,
        min_storage_gb=min_storage,
        preferences=preferences,
    )
    try:
        result = recommend(
            state,
            top_k=top_k,
            allow_unverified_constraints=allow_unverified,
        )
    except Exception as exc:
        print(f"\n推薦引擎執行失敗：{type(exc).__name__}: {exc}")
        return 1
    show_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
