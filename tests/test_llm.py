import unittest
from dataclasses import replace

from phone_recommender.llm import (
    explain_recommendations,
    generate_followup_question,
    parse_user_input,
)
from phone_recommender.recommender import SessionState, recommend


class TestLLMDialogueModule(unittest.TestCase):
    def test_end_to_end_c_to_b_pipeline(self) -> None:
        # 1. 初始空狀態
        state = SessionState(interaction_mode="conversational")

        # 2. 模組 C 解析自然語言
        state, tags = parse_user_input("我平常很喜歡打遊戲，而且希望電池容量大一點", state)
        self.assertIn("performance", state.preferences)
        self.assertIn("battery", state.preferences)

        # 3. 模組 C 生成動態追問與五級選項
        q = generate_followup_question(state)
        self.assertTrue(len(q.question) > 0)
        self.assertEqual(len(q.options), 5)

        # 4. 模擬使用者結束問答，交由模組 B 計算推薦結果
        ready_state = replace(state, intake_complete=True)
        result = recommend(ready_state, top_k=3)
        self.assertEqual(result.status, "ready")
        self.assertEqual(len(result.items), 3)

        # 5. 模組 C 生成防幻覺推薦解釋
        explanation = explain_recommendations(ready_state, result)
        self.assertTrue(len(explanation) > 20)


if __name__ == "__main__":
    unittest.main()