"""Knowledge-based + content-based hybrid phone recommendation engine.

This module deliberately does not own question wording, UI, or LLM prompts.
Both cold-start modes must translate their answers into SessionState.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

from phone_recommender.catalog import Phone, load_all
from .models import (
    ConstraintCheck, PreferenceSignal, RecommendationItem, RecommendationResult,
    SessionState,
)

SUPPORTED_PREFERENCES = {
    "performance", "battery", "portability", "display", "camera", "storage", "price"
}

# Canonical four-level preference scale agreed for SmartPick Scoring Model v1.0.
PREFERENCE_LEVEL_WEIGHTS = {
    "非常重要": 1.00,
    "重要": 0.75,
    "有點在意": 0.40,
    "不在意": 0.00,
}


@dataclass(frozen=True)
class _Feature:
    key: str
    label: str
    value: float | None
    higher_is_better: bool = True


def _feature(phone: Phone, key: str) -> _Feature:
    if key == "performance":
        return _Feature(key, "處理器效能", phone.normalized_soc_score)
    if key == "battery":
        value = float(phone.battery_mah) if phone.battery_mah is not None else None
        return _Feature(key, "電池容量", value)
    if key == "portability":
        return _Feature(key, "輕巧程度", phone.weight_g, higher_is_better=False)
    if key == "display":
        return _Feature(key, "螢幕細緻度", phone.display_ppi)
    if key == "camera":
        return _Feature(key, "相機能力", None)
    if key == "storage":
        values = getattr(phone, "storage_options_gb", ())
        return _Feature(key, "儲存容量", float(max(values)) if values else None)
    if key == "price":
        # Future Phone/catalog migration can expose official_msrp_twd.
        value = getattr(phone, "official_msrp_twd", None)
        return _Feature(key, "官方建議售價", float(value) if value is not None else None,
                        higher_is_better=False)
    raise ValueError(f"不支援的偏好類型：{key}")


def _signal(value: float | PreferenceSignal) -> PreferenceSignal:
    if isinstance(value, PreferenceSignal):
        return value
    return PreferenceSignal(weight=float(value), confidence=1.0, status="known")


def weight_for_importance(level: str) -> float:
    """Convert one of the four user-facing importance labels to its weight."""
    try:
        return PREFERENCE_LEVEL_WEIGHTS[level]
    except KeyError as exc:
        raise ValueError(f"不支援的偏好重要程度：{level}") from exc


def build_preferences(
    primary: str,
    secondary: str | None = None,
    *,
    primary_weight: float = 1.0,
    secondary_weight: float = 0.5,
    source: str = "structured",
) -> dict[str, PreferenceSignal]:
    """Adapter helper for option-based wizard answers; no questions are hard-coded here."""
    if primary not in SUPPORTED_PREFERENCES:
        raise ValueError(f"不支援的主要偏好：{primary}")
    if secondary is not None and secondary not in SUPPORTED_PREFERENCES:
        raise ValueError(f"不支援的次要偏好：{secondary}")
    result = {primary: PreferenceSignal(primary_weight, 1.0, "known", source, True)}
    if secondary is not None and secondary != primary:
        result[secondary] = PreferenceSignal(secondary_weight, 1.0, "known", source, True)
    return result


def merge_preferences(
    current: Mapping[str, float | PreferenceSignal],
    updates: Mapping[str, float | PreferenceSignal],
) -> dict[str, PreferenceSignal]:
    """Merge newly collected answers into the existing preference state."""
    merged = {key: _signal(value) for key, value in current.items()}
    merged.update({key: _signal(value) for key, value in updates.items()})
    unknown = set(merged) - SUPPORTED_PREFERENCES
    if unknown:
        raise ValueError(f"不支援的偏好類型：{', '.join(sorted(unknown))}")
    return merged


def _passes_known_constraints(phone: Phone, state: SessionState) -> bool:
    brands = state.preferred_brands or ((state.brand,) if state.brand else ())
    if brands and phone.brand.casefold() not in {b.strip().casefold() for b in brands}:
        return False
    if state.min_ram_gb is not None and (phone.ram_gb is None or phone.ram_gb < state.min_ram_gb):
        return False
    if state.min_battery_mah is not None and (phone.battery_mah is None or phone.battery_mah < state.min_battery_mah):
        return False
    if state.max_weight_g is not None and (phone.weight_g is None or phone.weight_g > state.max_weight_g):
        return False
    if state.min_soc_score is not None and (phone.normalized_soc_score is None or phone.normalized_soc_score < state.min_soc_score):
        return False
    if state.preferred_os and (phone.os is None or state.preferred_os.casefold() not in phone.os.casefold()):
        return False
    return True


def filter_by_budget(phone: Phone, budget_max_twd: int) -> ConstraintCheck:
    """Future-ready official-MSRP check. Unknown price is never treated as a pass."""
    price = getattr(phone, "official_msrp_twd", None)
    if price is None:
        return ConstraintCheck(None, "缺少台灣官方建議售價，無法驗證預算")
    return ConstraintCheck(price <= budget_max_twd,
                           "符合預算" if price <= budget_max_twd else "超出預算")


def filter_by_storage(phone: Phone, min_storage_gb: int) -> ConstraintCheck:
    """Check a phone's listed storage variants; missing storage is unverifiable."""
    options = getattr(phone, "storage_options_gb", ())
    if not options:
        return ConstraintCheck(None, "缺少儲存容量資料，無法驗證容量需求")
    passed = max(options) >= min_storage_gb
    return ConstraintCheck(passed, "符合容量需求" if passed else "不符合最低容量需求")


def score_camera_preference(
    phone: Phone,
    camera_data: Iterable[Mapping[str, object]] | None = None,
) -> tuple[float | None, str]:
    """Reserved camera scorer. Returns unavailable until camera records are supplied.

    Camera rows are expected to be provided by a future camera repository; the
    function intentionally does not infer image quality from megapixels alone.
    """
    rows = list(camera_data or ())
    if not rows:
        return None, "尚無相機規格資料，無法計算相機偏好分數"
    # A future scoring policy must consider lens role, OIS, aperture and zoom;
    # returning None is safer than inventing an unvalidated camera-quality score.
    return None, "已取得相機資料，但相機評分規則尚待定義與驗證"


def _normalize(value: float, values: list[float], higher_is_better: bool) -> float:
    """Normalize against the complete catalog, never the filtered candidate set."""
    low, high = min(values), max(values)
    score = 1.0 if high == low else (value - low) / (high - low)
    return score if higher_is_better else 1.0 - score


def _feature_ranges(catalog: list[Phone], keys: Iterable[str]) -> dict[str, list[float]]:
    """Precompute stable reference values from the complete catalog once per request."""
    ranges: dict[str, list[float]] = {}
    for key in keys:
        ranges[key] = [
            float(feature.value)
            for phone in catalog
            if (feature := _feature(phone, key)).value is not None
        ]
    return ranges


def _score(
    phone: Phone,
    preferences: Mapping[str, float | PreferenceSignal],
    feature_ranges: Mapping[str, list[float]],
) -> RecommendationItem:
    signals = {key: _signal(value) for key, value in preferences.items()}
    # A known preference can be inferred but not yet confirmed. It may influence
    # ranking in proportion to confidence; an explicit confirmation should use 1.0.
    active = {
        key: signal for key, signal in signals.items()
        if signal.status == "known" and signal.weight is not None and signal.weight > 0
    }
    requested_raw_weight = sum(signal.weight for signal in active.values())

    breakdown: dict[str, float] = {}
    reasons: list[str] = []
    caveats: list[str] = []
    weighted_score = available_effective_weight = available_raw_weight = 0.0

    for key, signal in active.items():
        current = _feature(phone, key)
        values = feature_ranges.get(key, [])
        if current.value is None or not values:
            caveats.append(f"缺少{current.label}資料，未納入此項評分")
            continue
        component = _normalize(float(current.value), values, current.higher_is_better)
        breakdown[key] = round(component * 100, 2)
        effective_weight = float(signal.weight) * signal.confidence
        weighted_score += component * effective_weight
        available_effective_weight += effective_weight
        available_raw_weight += float(signal.weight)
        if component >= 0.70 and effective_weight > 0:
            reasons.append(f"{current.label}表現相對突出")
        if not signal.confirmed:
            caveats.append(f"「{current.label}」偏好尚未經使用者確認，已依 Confidence 降低排序影響")

    # Fit uses only available features. Missing data is not interpreted as a zero score.
    score = (
        weighted_score / available_effective_weight * 100
        if available_effective_weight > 0 else None
    )
    # Coverage measures data availability, so it uses raw importance weights,
    # not confidence-adjusted weights.
    coverage = (
        available_raw_weight / requested_raw_weight
        if requested_raw_weight > 0 else 0.0
    )
    for key, signal in signals.items():
        if signal.status == "uncertain":
            caveats.append(f"使用者對「{key}」尚不確定，未納入排序")
        elif signal.status == "indifferent":
            caveats.append(f"使用者對「{key}」不在意，不納入排序")
    if not reasons:
        reasons.append("依照目前可取得的規格與有效偏好排序")
    if coverage < 1:
        caveats.append("部分偏好欄位缺值，資料完整度不足；Fit Score 僅依可評估項目計算")
    return RecommendationItem(
        phone_slug=phone.slug, phone_name=phone.name,
        score=round(score, 2) if score is not None else None,
        score_breakdown=breakdown, data_coverage=round(coverage, 3),
        reasons=tuple(reasons), caveats=tuple(dict.fromkeys(caveats)),
    )


def recommend(
    state: SessionState,
    top_k: int = 3,
    *,
    allow_unverified_constraints: bool = False,
) -> RecommendationResult:
    """Recommend phones from a canonical SessionState.

    By default, an explicit budget/storage hard constraint with missing source
    data blocks final recommendations. Set allow_unverified_constraints=True
    only when the caller explicitly wants a provisional shortlist with warnings.
    """
    if top_k < 1:
        raise ValueError("top_k 必須至少為 1")
    catalog = load_all()
    if not state.ready_to_recommend:
        return RecommendationResult(
            items=(), candidate_count=len(catalog), filtered_count=0,
            warnings=("需求蒐集尚未由使用者明確結束；目前不產生推薦",),
            needs_input=True, status="needs_input",
        )
    if not catalog:
        return RecommendationResult((), 0, 0, ("手機資料庫目前沒有資料",), status="no_match")

    unknown_preferences = set(state.preferences) - SUPPORTED_PREFERENCES
    if unknown_preferences:
        raise ValueError(f"不支援的偏好類型：{', '.join(sorted(unknown_preferences))}")
    active = [(_signal(v)) for v in state.preferences.values()]
    if not any(
        s.status == "known" and s.weight is not None and s.weight > 0 and s.confidence > 0
        for s in active
    ):
        return RecommendationResult(
            items=(), candidate_count=len(catalog), filtered_count=0,
            warnings=("尚無具備正有效權重的偏好；請由互動模組繼續蒐集或確認偏好",),
            needs_input=True, status="needs_input",
        )

    candidates = [p for p in catalog if _passes_known_constraints(p, state)]
    if not candidates:
        return RecommendationResult((), len(catalog), 0,
                                    ("目前沒有手機符合已知硬性條件；請考慮放寬條件",),
                                    status="no_match")

    unverified: list[str] = []
    if state.budget_max_twd is not None:
        checks = [filter_by_budget(p, state.budget_max_twd) for p in candidates]
        if any(c.passed is None for c in checks):
            unverified.append("預算：缺少台灣官方建議售價")
        # Known failures are always excluded; unknowns remain provisional only.
        candidates = [p for p, c in zip(candidates, checks) if c.passed is not False]
    if state.min_storage_gb is not None and candidates:
        checks = [filter_by_storage(p, state.min_storage_gb) for p in candidates]
        if any(c.passed is None for c in checks):
            unverified.append("儲存容量：目前資料庫缺少容量資料")
        candidates = [p for p, c in zip(candidates, checks) if c.passed is not False]

    if unverified and not allow_unverified_constraints:
        return RecommendationResult(
            items=(), candidate_count=len(catalog), filtered_count=len(candidates),
            warnings=("存在尚未驗證的硬性條件；為避免推薦不符合需求的手機，暫不輸出正式推薦",),
            unverified_constraints=tuple(unverified), status="blocked",
        )
    if not candidates:
        return RecommendationResult((), len(catalog), 0,
                                    ("目前沒有手機符合所有可驗證的硬性條件",),
                                    unverified_constraints=tuple(unverified), status="no_match")

    active_keys = [
        key for key, value in state.preferences.items()
        if (signal := _signal(value)).status == "known"
        and signal.weight is not None and signal.weight > 0
    ]
    feature_ranges = _feature_ranges(catalog, active_keys)
    if not any(feature_ranges.values()):
        return RecommendationResult(
            items=(), candidate_count=len(catalog), filtered_count=len(candidates),
            warnings=("目前資料庫沒有可評估的已設定偏好特徵；請補充其他偏好或資料",),
            needs_input=True, status="needs_input",
        )
    ranked = [_score(p, state.preferences, feature_ranges) for p in candidates]
    # Coverage is deliberately not a ranking key; it is displayed and warned independently.
    ranked.sort(key=lambda item: (item.score is None, -(item.score or 0.0), item.phone_name.casefold()))
    warnings: list[str] = []
    if any(item.data_coverage < 1.0 for item in ranked):
        warnings.append("部分候選手機缺少使用者重視的規格資料；請同時查看各項資料完整度與 caveats")
    if unverified:
        warnings.append("以下結果僅為暫定候選，不能宣稱符合未驗證的硬性條件")
    if any(not p.storage_options_gb for p in candidates):
        warnings.append("目前資料庫沒有儲存容量資料；未提供容量硬性條件時不影響其他偏好排序")
    if any("camera" in state.preferences for _ in [0]):
        warnings.append("相機評分介面已保留，但目前尚無相機資料可供計分")
    return RecommendationResult(
        items=tuple(ranked[:top_k]), candidate_count=len(catalog),
        filtered_count=len(candidates), warnings=tuple(warnings),
        unverified_constraints=tuple(unverified),
        status="provisional" if unverified else "ready",
    )
