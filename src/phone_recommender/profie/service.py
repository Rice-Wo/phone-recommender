"""High-level facade used by the UI / dialogue layer."""
from __future__ import annotations

from dataclasses import replace

from phone_recommender.recommender import RecommendationResult, SessionState, recommend
from .learner import FeatureSpace, absorb_state, apply_event, decay_profile
from .models import InteractionEvent, UserProfile
from .store import ProfileStore


class ProfileService:
    def __init__(self, store: ProfileStore | None = None, space: FeatureSpace | None = None,
                 half_life_days: float = 60.0) -> None:
        self.store = store or ProfileStore()
        self.space = space or FeatureSpace()
        self.half_life_days = half_life_days

    def get_profile(self, user_id: str) -> UserProfile:
        return self.store.load_profile(user_id) or UserProfile(user_id=user_id)

    def record_event(self, event: InteractionEvent) -> UserProfile:
        """Log the event, fade stale learning, learn from it, persist — in one transaction."""
        profile = decay_profile(self.get_profile(event.user_id), event.timestamp, self.half_life_days)
        profile = apply_event(profile, event, self.space)
        self.store.commit(profile, event)
        return profile

    def record_session(self, user_id: str, state: SessionState) -> UserProfile:
        """Save the user's explicitly confirmed answers from a finished intake."""
        profile = absorb_state(self.get_profile(user_id), state)
        self.store.commit(profile)
        return profile

    def seed_state(self, user_id: str, state: SessionState, *, include_learned: bool = True) -> SessionState:
        """Fill preferences the user did not mention this session from their profile.

        Anything already in `state.preferences` wins: today's words beat history.
        """
        profile = self.get_profile(user_id)
        stored = profile.to_preferences(include_learned=include_learned)
        prefs = {**stored, **state.preferences}
        scenarios = tuple(dict.fromkeys([*profile.usage_scenarios, *state.usage_scenarios]))
        return replace(state, preferences=prefs, usage_scenarios=scenarios)

    def recommend_for(self, user_id: str, state: SessionState, top_k: int = 3,
                      **kwargs) -> RecommendationResult:
        """Personalized recommend(): seeded with the profile, minus phones the user rejected."""
        disliked = set(self.get_profile(user_id).disliked_slugs)
        result = recommend(self.seed_state(user_id, state), top_k=top_k + len(disliked), **kwargs)
        if not disliked:
            return replace(result, items=result.items[:top_k])
        kept = tuple(i for i in result.items if i.phone_slug not in disliked)[:top_k]
        return replace(result, items=kept)

    def export_user(self, user_id: str) -> dict:
        return self.store.export_user(user_id)

    def delete_user(self, user_id: str) -> None:
        self.store.delete_user(user_id)
