from integration_service import (
    get_phones,
    build_state,
    get_recommendations
)

phones = get_phones()

print("手機資料數量：", len(phones))

answers = {
    "performance": "非常重要",
    "battery": "非常重要"
}

state = build_state(answers)

result = get_recommendations(state)

print("推薦狀態：", result.status)

for item in result.items:
    print(item.phone_name, item.score)