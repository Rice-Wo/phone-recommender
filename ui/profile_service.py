"""Module E adapter: use Module D without duplicating its learning rules."""
from dataclasses import replace
from integration_service import get_recommendations
from phone_recommender.profie import ProfileService, InteractionEvent


def personalized_result(service, user_id, state, allow_unverified=False):
    if not user_id:
        return get_recommendations(state, allow_unverified=allow_unverified)
    result = service.recommend_for(user_id, state, top_k=5,
        allow_unverified_constraints=allow_unverified)
    if result.status in ('ready', 'provisional') and not result.items:
        result = replace(result, status='no_match', warnings=(*result.warnings,
            '目前沒有剩餘候選手機，可能包含曾經拒絕的機型。'))
    return result


def save_current_session(service, user_id, state):
    # Do not re-anchor preferences imported from the profile.
    if user_id:
        prefs = {k:v for k,v in state.preferences.items()
                 if not str(getattr(v,'source','')).startswith('profile')}
        return service.record_session(user_id, replace(state, preferences=prefs))


def record_phone_action(service, user_id, slug, action, session_id):
    if user_id:
        return service.record_event(InteractionEvent(user_id=user_id,
            event_type=action, phone_slug=slug, session_id=session_id))
