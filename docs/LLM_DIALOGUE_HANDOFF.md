# SmartPick 對話與語意解析模組交接說明（Module C）— v1.0

## 1. 模組定位與協作原則

Module C（`phone_recommender.llm`）負責處理自然語言輸入、動態追問以及推薦理由的口語化整理。

為方便各模組並行開發與整合，本模組採用**低耦合設計**：只要資料交換格式（`SessionState`）一致，各模組內部實作與呼叫方式皆保有彈性。

- **Module C 負責：** 自然語言解析、追問文案生成、推薦結果口語潤飾。
- **Module C 不介入：** 候選篩選與計分排序（Module B）、資料持久化儲存（Module D）、前端畫面排版（Module E）。

## 2. 與 Module B（推薦引擎）的資料對齊

Module C 輸出給推薦引擎的 `SessionState` 與 `PreferenceSignal` 會對齊 `RECOMMENDER_BACKEND_HANDOFF.md` 定義之欄位：

- **權重與狀態對應：** 依使用者語氣映射至標準權重（1.0 / 0.75 / 0.4 / 0.0 / None），並區分明確確認（`confirmed=True`）、情境推測（`confirmed=False` 搭配較低 `confidence`）與不確定（`status="uncertain"`）。
- **收斂時機：** 僅在條件充足或使用者主動要求推薦時將 `intake_complete` 設為 `True`，實際推薦結果仍全權交由 `recommend()` 計算。

## 3. 給 Module D（使用者偏好與互動學習）的協作彈性

- **原始訊號保留：** Module C 更新進 `SessionState.preferences` 的 `PreferenceSignal` 會保留 `weight`、`confidence`、`status`、`source`、`confirmed` 等原始欄位，方便 Module D 依需求決定要保存完整紀錄或僅擷取部分欄位建立 Profile。
- **回饋更新方式（可依 D 的架構自由搭配）：**
  - **純介面操作（如點選「太重／太貴」按鈕）：** 可由 Module D 直接依既定規則調整權重，無需經過 Module C。
  - **自然語言回饋（如使用者輸入文字修正需求）：** 可將文字傳入 Module C 協助解析為新的偏好訊號或硬性條件，再交由 Module D 執行權重更新與紀錄保存。
- **情境標籤參考：** 萃取之 `usage_scenarios` 會同步附帶於 `SessionState` 中，Module D 可自由決定是否納入長期 Profile 統計。

## 4. 給 Module E（前端與系統整合）的串接選項

前端可依目前開發進度選擇最適合的串接方式：

- **標準整合方式（推薦）：** 透過 `DialogueManager` 統一管理多輪對話狀態，當 `intake_complete=True` 時將 `SessionState` 轉交 Module B 取得推薦清單，再呼叫文案生成方法取得口語推薦理由。
- **細粒度呼叫（彈性選項）：** 若前端已自行設計狀態機或精靈流程，亦可僅單獨呼叫解析函式或推薦理由潤飾函式，無需被 `DialogueManager` 綁定。
- **狀態顯示輔助（選用）：** 若希望在介面側邊欄顯示目前連線引擎（方便測試或錄影確認），可直接呼叫 `manager.client.get_status_label()`（會回傳如 `🟢 本機 AI (qwen2.5:7b)` 或 `🟡 Mock 保底模式`），不顯示亦不影響任何功能。
- **缺值與狀態配合：** 當 Module B 回傳 `blocked` 或 `provisional` 時，Module C 的文案生成會配合保守呈現，不會捏造缺少的價格或相機數據。

## 5. 本地測試指令

```cmd
set PYTHONPATH=src && python -m unittest tests/test_llm.py -v