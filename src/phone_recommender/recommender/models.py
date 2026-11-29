"""Stable data contracts shared by both SmartPick cold-start modes."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Mapping

InteractionMode = Literal["structured", "conversational"]
PreferenceKey = Literal[
    "performance", "battery", "portability", "display", "camera", "storage", "price"
]
PreferenceStatus = Literal["known", "uncertain", "indifferent"]


@dataclass(frozen=True)
class PreferenceSignal:
    """A normalized preference supplied by a wizard or extracted from dialogue.

    weight: relative importance, normally 0.0..1.0.
    confidence: confidence that the preference was understood correctly, 0.0..1.0.
    status='uncertain' means unknown (not a zero-weight preference).
    status='indifferent' means the user explicitly does not care about this feature.
    """
    weight: float | None = 1.0
    confidence: float = 1.0
    status: PreferenceStatus = "known"
    source: str = "user"
    confirmed: bool = True

    def __post_init__(self) -> None:
        if self.weight is not None and not 0.0 <= self.weight <= 1.0:
            raise ValueError("PreferenceSignal.weight 必須介於 0 到 1，或設為 None")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("PreferenceSignal.confidence 必須介於 0 到 1")
        if self.status not in ("known", "uncertain", "indifferent"):
            raise ValueError("PreferenceSignal.status 不合法")


@dataclass(frozen=True)
class SessionState:
    """Canonical request passed to the recommender by either interaction mode."""
    interaction_mode: InteractionMode = "structured"
    intake_complete: bool = False

    # Explicit hard constraints. None means not provided, not zero.
    brand: str | None = None
    preferred_brands: tuple[str, ...] = ()
    min_ram_gb: float | None = None
    min_battery_mah: int | None = None
    max_weight_g: float | None = None
    min_soc_score: float | None = None
    preferred_os: str | None = None
    budget_max_twd: int | None = None
    min_storage_gb: int | None = None

    # Preference weights. Float values remain accepted for simple adapters;
    # richer adapters should pass PreferenceSignal.
    preferences: Mapping[str, float | PreferenceSignal] = field(default_factory=dict)
    usage_scenarios: tuple[str, ...] = ()

    # Deprecated compatibility field for the earlier phase-1 interface.
    preferences_confirmed: bool | None = None

    @property
    def ready_to_recommend(self) -> bool:
        return self.intake_complete or self.preferences_confirmed is True


@dataclass(frozen=True)
class ConstraintCheck:
    """Three-valued result: True=pass, False=fail, None=cannot verify."""
    passed: bool | None
    reason: str


@dataclass(frozen=True)
class RecommendationItem:
    phone_slug: str
    phone_name: str
    # Backward-compatible field name: score means Fit Score (0..100).
    # None means no available feature has a positive effective weight.
    score: float | None
    score_breakdown: dict[str, float]
    # Independent data completeness metric, represented as 0..1.
    data_coverage: float
    reasons: tuple[str, ...]
    caveats: tuple[str, ...]


@dataclass(frozen=True)
class RecommendationResult:
    items: tuple[RecommendationItem, ...]
    candidate_count: int
    filtered_count: int
    warnings: tuple[str, ...] = ()
    needs_input: bool = False
    unverified_constraints: tuple[str, ...] = ()
    status: Literal["needs_input", "ready", "blocked", "provisional", "no_match"] = "needs_input"
