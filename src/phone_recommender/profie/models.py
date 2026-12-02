"""Data contracts for the user-profile / interaction-learning module (Module D).

All dataclasses are immutable, matching the style of Module B.  Learning
functions return *new* UserProfile objects instead of mutating in place.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping

from phone_recommender.recommender import PreferenceSignal

# Features the interaction learner can infer from phone specs. camera / storage /
# price have no usable catalog data yet (see Module B README), so they can only
# be set by explicit user statements, never by behaviour.
LEARNABLE_FEATURES = ("performance", "battery", "portability", "display")

# Behaviour -> signed strength in [-1, 1].  "rating" is derived from value 1..5.
EVENT_STRENGTH: dict[str, float] = {
    "view": 0.10,
    "click": 0.25,
    "compare": 0.40,
    "favorite": 0.80,
    "unfavorite": -0.50,
    "like": 0.80,        # thumbs-up on a recommendation
    "dislike": -0.80,    # thumbs-down on a recommendation
    "dismiss": -0.50,    # "not interested" / skipped
    "select": 1.00,      # user finally picked this phone
}
PHONE_EVENTS = set(EVENT_STRENGTH) | {"rating"}
EVENT_TYPES = PHONE_EVENTS | {"feature_feedback"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class InteractionEvent:
    """One append-only interaction record.

    phone events   : phone_slug required (rating also needs value 1..5)
    feature_feedback: feature required, value = +1 ("more important") / -1 ("less")
    """
    user_id: str
    event_type: str
    phone_slug: str | None = None
    value: float | None = None
    feature: str | None = None
    note: str = ""
    session_id: str = ""
    timestamp: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not self.user_id:
            raise ValueError("InteractionEvent.user_id 不可為空")
        if self.event_type not in EVENT_TYPES:
            raise ValueError(f"不支援的互動類型：{self.event_type}")
        if self.event_type in PHONE_EVENTS and not self.phone_slug:
            raise ValueError(f"{self.event_type} 事件必須提供 phone_slug")
        if self.event_type == "rating" and (self.value is None or not 1 <= self.value <= 5):
            raise ValueError("rating 事件的 value 必須介於 1 到 5")
        if self.event_type == "feature_feedback":
            if not self.feature:
                raise ValueError("feature_feedback 必須提供 feature")
            if self.value not in (1, -1, 1.0, -1.0):
                raise ValueError("feature_feedback 的 value 必須是 +1 或 -1")

    @property
    def strength(self) -> float:
        """Signed behavioural strength for phone events (0 for feature_feedback)."""
        if self.event_type == "rating":
            return (float(self.value) - 3.0) / 2.0
        return EVENT_STRENGTH.get(self.event_type, 0.0)

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "InteractionEvent":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


@dataclass(frozen=True)
class FeatureState:
    """Profile's belief about one preference dimension.

    anchor: weight the user explicitly stated (None = purely inferred).
            Behaviour may only drift a confirmed weight by MAX_DRIFT around it.
    """
    weight: float = 0.0
    status: str = "uncertain"          # known / uncertain / indifferent
    confirmed: bool = False            # the user explicitly stated it at some point
    anchor: float | None = None
    evidence: int = 0                  # number of events that touched this feature
    source: str = "behavior"           # provenance: original PreferenceSignal.source, "feature_feedback" or "behavior"

    def to_signal(self) -> PreferenceSignal:
        """Convert to the Module-B contract (so it can go into SessionState)."""
        if self.status == "indifferent":
            return PreferenceSignal(0.0, 1.0, "indifferent", "profile", True)
        if self.status == "uncertain":
            return PreferenceSignal(None, 0.0, "uncertain", "profile", False)
        drifted = self.anchor is not None and abs(self.weight - self.anchor) > 1e-9
        if self.confirmed and not drifted:
            return PreferenceSignal(self.weight, 1.0, "known", "profile", True)
        if self.anchor is not None:      # stated, then nudged by behaviour
            conf = 0.9
        else:                            # purely inferred: confidence grows with evidence
            conf = min(0.9, self.evidence / (self.evidence + 5.0))
        return PreferenceSignal(self.weight, max(0.1, conf), "known", "profile_learned", False)

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "FeatureState":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


@dataclass(frozen=True)
class UserProfile:
    user_id: str
    features: Mapping[str, FeatureState] = field(default_factory=dict)
    brand_affinity: Mapping[str, float] = field(default_factory=dict)   # -1..1, informational
    favorite_slugs: tuple[str, ...] = ()
    disliked_slugs: tuple[str, ...] = ()
    usage_scenarios: tuple[str, ...] = ()
    event_count: int = 0
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    version: int = 1

    def to_preferences(self, *, include_learned: bool = True) -> dict[str, PreferenceSignal]:
        """Signals ready for SessionState.preferences / merge_preferences."""
        out = {}
        for key, st in self.features.items():
            if not include_learned and not st.confirmed:
                continue
            if st.status == "uncertain":      # still-gathering evidence; not a preference yet
                continue
            if st.status == "known" and st.weight <= 0:
                continue
            out[key] = st.to_signal()
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "features": {k: v.to_dict() for k, v in self.features.items()},
            "brand_affinity": dict(self.brand_affinity),
            "favorite_slugs": list(self.favorite_slugs),
            "disliked_slugs": list(self.disliked_slugs),
            "usage_scenarios": list(self.usage_scenarios),
            "event_count": self.event_count,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "version": self.version,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "UserProfile":
        return cls(
            user_id=d["user_id"],
            features={k: FeatureState.from_dict(v) for k, v in d.get("features", {}).items()},
            brand_affinity=dict(d.get("brand_affinity", {})),
            favorite_slugs=tuple(d.get("favorite_slugs", ())),
            disliked_slugs=tuple(d.get("disliked_slugs", ())),
            usage_scenarios=tuple(d.get("usage_scenarios", ())),
            event_count=int(d.get("event_count", 0)),
            created_at=d.get("created_at") or utc_now(),
            updated_at=d.get("updated_at") or utc_now(),
            version=int(d.get("version", 1)),
        )
