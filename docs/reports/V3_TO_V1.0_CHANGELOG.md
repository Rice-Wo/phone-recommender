# SmartPick Module B：v3 → v1.0 變更紀錄

## 版本目標

在保留 v3 穩定架構與舊介面的前提下，正式落實四級偏好權重、Confidence 加權、Fit Score／Coverage 分離，以及 Coverage 不參與排序的政策。

## 修改紀錄

| 檔案 | 修改內容 | 原因／影響 |
|---|---|---|
| `src/phone_recommender/recommender/models.py` | `PreferenceSignal.weight` 支援 `None`；`RecommendationItem.score` 支援 `None` 並註明代表 Fit Score；Coverage 語意註明為 0～1 | 可表達尚未設定權重與沒有可計算分數的情況 |
| `src/phone_recommender/recommender/engine.py` | 新增四級權重對照與轉換函式 | 統一 Structured／Conversational 的偏好權重尺度 |
| `src/phone_recommender/recommender/engine.py` | Fit 只以手機有資料的有效權重作分母 | 避免缺值被錯當成 0 分或降低適合度 |
| `src/phone_recommender/recommender/engine.py` | Coverage 使用原始權重計算 | Coverage 衡量資料存在與否，不應受 Confidence 影響 |
| `src/phone_recommender/recommender/engine.py` | 移除 Coverage 排序條件 | 遵守 Fit 與 Coverage 獨立呈現的決策 |
| `src/phone_recommender/recommender/engine.py` | 將完整 Catalog 的特徵範圍預先計算 | 避免候選篩選後改變同一手機的正規化分數 |
| `src/phone_recommender/recommender/__init__.py` | 匯出權重對照與轉換函式 | 提供其他模組穩定呼叫入口 |
| `tests/test_recommendation_scenarios.py` | 更新缺值測試預期 | 測試改為驗證 Coverage 獨立揭露缺值 |
| `tests/test_scoring_model_v1.py` | 新增 7 項評分政策測試 | 驗證 v1.0 的公式與排序決策 |
| `src/phone_recommender/recommender/README.md` | 更新模型公式、欄位與使用範例 | 作為 B 模組使用說明 |
| `docs/RECOMMENDER_BACKEND_HANDOFF.md` | 更新 C／D／E 資料契約 | 避免不同模組對 Confidence、status、Coverage 認知不一致 |
| `docs/reports/SMARTPICK_SCORING_MODEL_V1.0_DESIGN_AND_IMPLEMENTATION.md` | 新增設計與實作報告 | 保留個人書面報告素材 |

## 重要語意決策

### `confirmed=False` 不等於不計分

若 `status="known"`，表示已有可供計分的偏好方向；即使尚未經使用者確認，也可以依 Confidence 參與排序，並在 caveats 中提醒。`status="uncertain"` 才是不參與排序。這使 Confidence 能實際調整推測偏好的影響力。

### Fit 與 Coverage 分開

- Fit：分母只包含該手機具有資料的有效權重。
- Coverage：分子與分母均採原始權重，不乘 Confidence。
- 排序：只依 Fit；Fit 平手依手機名稱，不比較 Coverage。

## 相容性說明

- `RecommendationItem.score` 名稱保留，語意定義為 Fit Score。
- `SessionState.preferences` 仍接受舊版 float 權重。
- `build_preferences()` 保留舊呼叫方式。
- `data_coverage` 保留原欄位名稱，數值仍為 0～1，但計算語意更新為原始權重覆蓋率。
- 新增 `score=None` 的可能性；E 模組需避免將 None 當成 0 分或直接做數值格式化。

## 測試驗收紀錄

- v3 修改前基線：20 項測試通過。
- v1.0：原有測試與新增測試合計 27 項；最終結果應以交付前實際執行結果更新。

## 尚未納入 v1.0

- 官方價格資料接入與價格評分。
- 儲存容量資料補齊與正式評分。
- 相機資料模型及相機品質評分政策。
- 使用者研究與四級權重校準。
- TOPSIS、機器學習或其他替代排序演算法。
