
import sys
from pathlib import Path
from pprint import pprint
from time import perf_counter

# 設定模組搜尋路徑
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# 匯入 C 模組
from phone_recommender.llm import (
    parse_user_input,
    generate_followup_question
)

# 匯入共用資料物件
from phone_recommender.recommender import SessionState

# 1. 建立初始狀態
state = SessionState(
    interaction_mode="conversational"
)

# 2. 取得使用者輸入
user_text = input("請輸入你的手機需求：")

# 3. 呼叫 C 模組
print("\n諾亞正在解析需求...")

start = perf_counter()

state, tags = parse_user_input(
    user_text,
    state
)

print(f"解析時間：{perf_counter() - start:.2f} 秒")

# 4. 查看完整狀態
print("\n===== SessionState =====")
pprint(state)

print("\n===== 偏好資料 =====")
pprint(state.preferences)

print("\n===== 需求標籤 =====")
pprint(tags)

# 5. 產生下一個問題
print("\n諾亞正在產生追問...")

start = perf_counter()

q = generate_followup_question(state)

print(f"追問生成時間：{perf_counter() - start:.2f} 秒")

print("\n===== 下一個問題 =====")
print(q.question)

print("\n===== 回答選項 =====")

for option in q.options:
    pprint(option)

print("\n===== 完整問題物件 =====")
pprint(q)
