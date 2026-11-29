# SmartPick 互動式推薦測試工具

## 用途

`examples/interactive_recommender.py` 是供開發者手動操作的終端機測試入口。它會讀取專案的 `data/phones.db`，將使用者輸入轉成現有的 `SessionState`／`PreferenceSignal`，再直接呼叫 `phone_recommender.recommender.recommend()`。

它**不會複製或另寫一套推薦計分邏輯**，因此看到的 Fit Score、Coverage、篩選結果與警告，都是目前 Module B 引擎實際回傳的結果。

## 執行方式

在專案根目錄執行。

### Windows PowerShell（使用 uv）

```powershell
$env:PYTHONPATH = "src"
uv run python examples/interactive_recommender.py
```

### macOS / Linux

```bash
PYTHONPATH=src python examples/interactive_recommender.py
```

如果已將專案安裝到目前 Python 環境，也可以直接執行：

```bash
python examples/interactive_recommender.py
```

## 操作流程

1. 載入手機資料庫並顯示手機數量。
2. 選擇一項或多項偏好：效能、電池、輕巧程度、螢幕、相機、容量、價格。
3. 逐項選擇重要程度：非常重要、重要、有點在意、不在意、不確定。
4. 選填品牌、最低 RAM、最低電池容量、最高重量、最低 SoC 效能分數等硬性條件。
5. 選填預算與最低容量。由於目前資料集缺少完整官方售價／容量資料，工具會再次詢問是否接受暫定候選；不允許時，引擎會依既有政策阻擋正式推薦。
6. 設定 Top-K 數量並查看結果。

## 結果欄位

- **Fit Score**：引擎回傳的偏好適合度分數（0–100）。
- **Data Coverage**：偏好資料完整度（顯示為百分比），獨立於 Fit Score，不參與排序。
- **特徵分數**：目前可評估偏好的個別正規化分數。
- **推薦理由／注意事項**：引擎提供的理由與資料缺漏、偏好未確認等 caveats。
- **狀態與系統提醒**：例如 `ready`、`blocked`、`provisional`、`no_match`。

## 目前資料限制

- 相機：沒有可用評分資料，選擇相機偏好會觸發缺值說明，不會捏造分數。
- 儲存容量：資料庫尚未完整提供，作為偏好時會反映在 Coverage／注意事項；作為硬性最低容量時可能無法驗證。
- 價格：目前沒有台灣官方建議售價欄位；設定預算硬性條件時可能阻擋正式推薦。
- 電池容量、重量、PPI、SoC 分數是現有引擎使用的規格代理指標，不等於實際續航、完整攜帶體驗、整體螢幕品質或實際使用效能。

## 與自動化測試的關係

這個工具提供「人手輸入一組條件，觀察真實推薦輸出」的操作方式；`tests/` 裡的 unittest 則負責固定案例的回歸驗證。兩者用途不同，互相補足。
