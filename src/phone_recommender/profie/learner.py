"""Preference-weight learning from explicit answers, behaviour and feedback.

Update rule for a phone event with signed strength s and a feature whose
normalized value for that phone is x in [0, 1]:

    weight_f  +=  LEARNING_RATE * s * (2x - 1)

* liked phone that is strong in f  -> f matters more
* liked phone that is weak in f    -> user tolerates weakness, f matters less
* disliked phone weak in f         -> f probably matters more
* disliked phone strong in f       -> f matters a bit less
Normalization reuses Module B's catalog-wide min/max so both modules agree.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Iterable, Mapping

from phone_recommender.catalog import Phone, load_all
from phone_recommender.recommender import SessionState
from phone_recommender.recommender.engine import (
    SUPPORTED_PREFERENCES, _feature, _feature_ranges, _normalize,
)
from .models import (
    LEARNABLE_FEATURES, FeatureState, InteractionEvent, UserProfile, utc_now,
)

LEARNING_RATE = 0.12      # per-event step scale for behavioural signals
EXPLICIT_STEP = 0.20      # step for "this matters more/less" feedback
MAX_DRIFT = 0.25          # behaviour may move a user-stated weight at most this far
ACTIVATION_EVIDENCE = 3   # events needed before an inferred feature becomes "known"
MIN_ACTIVE_WEIGHT = 0.15  # ...and its weight must be at least this
BRAND_STEP = 0.10


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


class FeatureSpace:
    """Catalog-wide feature normalization + slug lookup (loaded lazily)."""

    def __init__(self, catalog: list[Phone] | None = None) -> None:
        self._catalog = catalog
        self._ranges: dict[str, list[float]] | None = None
        self._by_slug: dict[str, Phone] | None = None

    def _ensure(self) -> None:
        if self._catalog is None:
            self._catalog = load_all()
        if self._ranges is None:
            self._ranges = _feature_ranges(self._catalog, LEARNABLE_FEATURES)
            self._by_slug = {p.slug: p for p in self._catalog}

    def lookup(self, slug: str) -> Phone | None:
        self._ensure()
        return self._by_slug.get(slug)  # type: ignore[union-attr]

    def strengths(self, phone: Phone) -> dict[str, float]:
        """Normalized 0..1 value per learnable feature; missing data is omitted."""
        self._ensure()
        out: dict[str, float] = {}
        for key in LEARNABLE_FEATURES:
            f = _feature(phone, key)
            values = self._ranges.get(key) if self._ranges else None
            if f.value is None or not values:
                continue
            out[key] = _normalize(float(f.value), values, f.higher_is_better)
        return out


# --------------------------------------------------------------------------- #
# explicit information
# --------------------------------------------------------------------------- #
def absorb_state(profile: UserProfile, state: SessionState) -> UserProfile:
    """Store what the user *explicitly confirmed* in a session (wizard / dialogue).

    Unconfirmed LLM guesses are ignored on purpose: they are not facts.
    """
    features = dict(profile.features)
    for key, value in state.preferences.items():
        sig = value
        if not hasattr(sig, "confirmed"):      # plain float adapter -> treat as explicit
            from phone_recommender.recommender import PreferenceSignal
            sig = PreferenceSignal(weight=float(sig))
        if key not in SUPPORTED_PREFERENCES or not sig.confirmed or sig.weight is None:
            continue
        prev = features.get(key)
        if sig.status == "indifferent":
            features[key] = FeatureState(0.0, "indifferent", True, 0.0,
                                         (prev.evidence if prev else 0) + 1, sig.source)
        elif sig.status == "known":
            features[key] = FeatureState(sig.weight, "known", True, sig.weight,
                                         (prev.evidence if prev else 0) + 1, sig.source)
    scenarios = tuple(dict.fromkeys([*profile.usage_scenarios, *state.usage_scenarios]))
    return replace(profile, features=features, usage_scenarios=scenarios, updated_at=utc_now())


def _apply_feature_feedback(profile: UserProfile, event: InteractionEvent) -> UserProfile:
    key = event.feature
    if key not in SUPPORTED_PREFERENCES:
        raise ValueError(f"不支援的偏好類型：{key}")
    prev = profile.features.get(key, FeatureState())
    base = prev.weight if prev.status == "known" else 0.4   # start mid-low if never stated
    new_w = _clamp(base + float(event.value) * EXPLICIT_STEP)
    status = "indifferent" if new_w == 0.0 else "known"
    # An explicit statement re-anchors the weight: the user said it, so it is confirmed.
    state = FeatureState(new_w, status, True, new_w, prev.evidence + 1, "feature_feedback")
    return replace(profile, features={**profile.features, key: state})


# --------------------------------------------------------------------------- #
# behaviour
# --------------------------------------------------------------------------- #
def _apply_phone_event(profile: UserProfile, event: InteractionEvent,
                       space: FeatureSpace) -> UserProfile:
    s = event.strength
    slug = event.phone_slug
    favorites, disliked = list(profile.favorite_slugs), list(profile.disliked_slugs)
    if event.event_type in ("favorite", "like", "select"):
        if slug not in favorites:
            favorites.append(slug)
        disliked = [x for x in disliked if x != slug]
    elif event.event_type in ("dislike", "dismiss") or (event.event_type == "rating" and s <= -0.5):
        if slug not in disliked:
            disliked.append(slug)
        favorites = [x for x in favorites if x != slug]
    elif event.event_type == "unfavorite":
        favorites = [x for x in favorites if x != slug]

    phone = space.lookup(slug)
    features = dict(profile.features)
    affinity = dict(profile.brand_affinity)
    if phone is not None and s != 0:
        brand = phone.brand.strip().casefold()
        affinity[brand] = round(_clamp(affinity.get(brand, 0.0) + BRAND_STEP * s, -1.0, 1.0), 4)
        for key, x in space.strengths(phone).items():
            prev = features.get(key, FeatureState())
            if prev.status == "indifferent":       # user said "don't care": respect it
                continue
            new_w = _clamp(prev.weight + LEARNING_RATE * s * (2 * x - 1))
            if prev.confirmed and prev.anchor is not None:
                new_w = _clamp(new_w, prev.anchor - MAX_DRIFT, prev.anchor + MAX_DRIFT)
            evidence = prev.evidence + 1
            status = prev.status
            if status == "uncertain" and evidence >= ACTIVATION_EVIDENCE and new_w >= MIN_ACTIVE_WEIGHT:
                status = "known"
            features[key] = replace(prev, weight=round(new_w, 6), status=status, evidence=evidence)
    return replace(profile, features=features, brand_affinity=affinity,
                   favorite_slugs=tuple(favorites), disliked_slugs=tuple(disliked))


def apply_event(profile: UserProfile, event: InteractionEvent,
                space: FeatureSpace | None = None) -> UserProfile:
    """Return a new profile with the event learned."""
    if event.user_id != profile.user_id:
        raise ValueError("event.user_id 與 profile.user_id 不一致")
    space = space or FeatureSpace()
    if event.event_type == "feature_feedback":
        updated = _apply_feature_feedback(profile, event)
    else:
        updated = _apply_phone_event(profile, event, space)
    return replace(updated, event_count=profile.event_count + 1, updated_at=event.timestamp)


def replay(user_id: str, events: Iterable[InteractionEvent],
           space: FeatureSpace | None = None) -> UserProfile:
    """Rebuild behavioural learning from a log (explicit session answers are not in the log)."""
    profile = UserProfile(user_id=user_id)
    for e in events:
        profile = apply_event(profile, e, space)
    return profile


# --------------------------------------------------------------------------- #
# forgetting
# --------------------------------------------------------------------------- #
def decay_profile(profile: UserProfile, now: str | None = None,
                  half_life_days: float = 60.0) -> UserProfile:
    """Fade stale behaviour: learned weights shrink to 0, drift around an anchor shrinks to it."""
    now_dt = datetime.fromisoformat(now) if now else datetime.now(timezone.utc)
    last = datetime.fromisoformat(profile.updated_at)
    if now_dt.tzinfo is None: now_dt = now_dt.replace(tzinfo=timezone.utc)
    if last.tzinfo is None: last = last.replace(tzinfo=timezone.utc)
    days = (now_dt - last).total_seconds() / 86400.0
    if days <= 0 or half_life_days <= 0:
        return profile
    factor = 0.5 ** (days / half_life_days)
    features = {}
    for key, st in profile.features.items():
        if st.status == "indifferent":
            features[key] = st
        elif st.anchor is not None:
            features[key] = replace(st, weight=round(st.anchor + (st.weight - st.anchor) * factor, 6))
        else:
            features[key] = replace(st, weight=round(st.weight * factor, 6))
    affinity = {k: round(v * factor, 4) for k, v in profile.brand_affinity.items()}
    return replace(profile, features=features, brand_affinity=affinity)
