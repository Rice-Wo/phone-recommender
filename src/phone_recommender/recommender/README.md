# SmartPick 推薦核心（Module B）— Scoring Model v1.0

## 1. 模組定位

本模組負責統一需求資料模型、Knowledge-Based 硬性條件篩選、Content-Based 偏好評分、Hybrid 排序、推薦理由與資料缺漏揭露。模組不負責 Streamlit UI、LLM Prompt、自然語言解析或追問文案。

Structured Wizard 與 Conversational Wizard 必須將輸入轉成同一份 `SessionState`，再呼叫 `recommend()`。

## 2. 偏好重要程度

v1.0 的使用者偏好採四級權重：

| 使用者選項 | 原始權重 |
|---|---:|
| 非常重要 | 1.00 |
| 重要 | 0.75 |
| 有點在意 | 0.40 |
| 不在意 | 0.00 |
| 不確定 | `None`，不設定權重 |

可使用 `weight_for_importance("重要")` 取得對應數值；`PREFERENCE_LEVEL_WEIGHTS` 提供完整對照。為維持舊版介接相容性，`SessionState.preferences` 仍接受 0～1 的 float，但前端新選項應使用四級對照。

## 3. PreferenceSignal 語意

```python
PreferenceSignal(
    weight=1.0,
    confidence=1.0,
    status="known",       # known / uncertain / indifferent
    source="user",        # user / structured / llm_inference 等來源標籤
    confirmed=True,
)
```

- `weight`：使用者重視程度，0～1；`None` 表示尚未設定。
- `confidence`：系統對偏好解析／推測正確性的信心，0～1。
- `status="known"`：目前已有可供計分的偏好判斷。即使 `confirmed=False`，仍可依 Confidence 參與排序。
- `status="uncertain"`：使用者尚不確定或系統無法判斷，不參與排序；建議搭配 `weight=None`。
- `status="indifferent"`：使用者明確表示不在意，不參與排序；通常搭配 `weight=0.0`。
- `confirmed=True`：使用者已明確確認；明確確認的偏好 Confidence 應設為 1.0。
- `confirmed=False`：尚未由使用者確認的推測。若 status 為 `known`，仍可依低 Confidence 降低其排序影響，並在結果 caveats 提醒。

`confirmed` 不等同 `status`：未確認的推測可以是 `known`（有方向但可信度有限），也可以是 `uncertain`（目前沒有足夠方向，不能計分）。

## 4. Fit Score

有效權重：

\[
w_{effective,i}=w_{raw,i}\times confidence_i
\]

對候選手機 `p`，只對該手機具有可用資料的偏好項目計算：

\[
Fit(p,u)=\frac{\sum_{i\in K_p}w_{effective,i}s_{p,i}}{\sum_{i\in K_p}w_{effective,i}}
\]

- `K_p`：候選手機具有可用資料的有效偏好項目。
- `s`：正規化後的特徵適合度，範圍 0～100。
- `RecommendationItem.score` 是 Fit Score，範圍 0～100；為維持 v3 API 相容性，欄位名稱暫時保留 `score`。
- 若沒有任何可計算的正有效權重，`score=None`；若整個資料集都沒有使用者指定特徵的可用資料，回傳 `needs_input`，不產生假分數。
- 缺值不會被當成 0 分，也不會被放進 Fit 分母。

## 5. Coverage

Coverage 是獨立資料完整度指標：

\[
Coverage(p,u)=\frac{\sum_{i\in K_p}w_{raw,i}}{\sum_{i\in R_u}w_{raw,i}}\times100\%
\]

- 分子：候選手機具有可用資料的偏好項目原始權重總和。
- 分母：所有 `status="known"` 且原始權重大於 0 的偏好原始權重總和。
- Coverage 不乘 Confidence，因為它衡量手機資料是否存在，不衡量偏好判讀可信度。
- 程式中的 `RecommendationItem.data_coverage` 使用 0～1 儲存；前端若顯示百分比，乘以 100 即可。
- Coverage 獨立顯示與警告，不加入 Fit Score，也不作為排序條件。初版不設定任意 Coverage 門檻。

排序先依 Fit Score 由高到低；Fit 相同時依手機名稱排序。Coverage 不參與排序。

## 6. 特徵正規化

所有可評分特徵轉換為 0～1（輸出 breakdown 時乘 100）：

正向指標：

\[
s=\frac{x-x_{min}}{x_{max}-x_{min}}
\]

反向指標：

\[
s=1-\frac{x-x_{min}}{x_{max}-x_{min}}
\]

`min`、`max` 使用完整 Catalog 的可用資料計算，不因使用者硬性條件篩選候選集合而改變。同一特徵若全體數值相同，目前依既有 v3 行為給予 1.0；後續若要改為中性分數，需另立版本與測試。

| 特徵 | 方向 | 目前資料狀態 |
|---|---|---|
| performance | 越高越好 | SoC 正規化分數，可計分 |
| battery | 越高越好 | 電池容量代理指標，可計分；不等於實際續航 |
| portability | 越低越好 | 重量，可計分；不等於完整攜帶體驗 |
| display | 越高越好 | PPI 代理指標，可計分；不等於完整顯示品質 |
| camera | 尚未定義 | 無可用評分資料，不計分 |
| storage | 越大越好 | Catalog 尚未完整提供容量，不計分／缺值揭露 |
| price | 越低越好 | 台灣官方建議售價尚未接入，不計分／缺值揭露 |

## 7. Knowledge-Based 硬性條件

明確硬性條件先篩選候選手機；偏好權重只用於候選集合內排序。同一規格可依使用者語意成為硬性條件或軟性偏好，例如「重量不得超過 190g」是硬性條件，「希望輕一點」是軟性偏好。

若硬性條件所需資料缺漏，不得當成符合。預算與容量預設會阻擋正式推薦；只有呼叫端明確傳入 `allow_unverified_constraints=True`，才會回傳帶警告的 `provisional` 暫定清單。不得自行放寬使用者明確條件。

## 8. 最小使用範例

```python
from phone_recommender.recommender import (
    SessionState, PreferenceSignal, recommend, weight_for_importance,
)

state = SessionState(
    interaction_mode="conversational",
    intake_complete=True,
    preferences={
        "performance": PreferenceSignal(
            weight=weight_for_importance("非常重要"),
            confidence=1.0,
            status="known",
            source="user",
            confirmed=True,
        ),
        "battery": PreferenceSignal(
            weight=weight_for_importance("重要"),
            confidence=0.7,
            status="known",
            source="llm_inference",
            confirmed=False,
        ),
        "camera": PreferenceSignal(
            weight=None,
            confidence=0.0,
            status="uncertain",
            source="dialogue",
            confirmed=False,
        ),
    },
)

result = recommend(state, top_k=3)
```

目前資料庫沒有台灣官方建議售價，因此若設定 `budget_max_twd`，預設回傳 `blocked`；容量硬性條件也採相同的缺值保護政策。

## 9. 對外介面

- `recommend(state, top_k=3, allow_unverified_constraints=False)`
- `weight_for_importance(level)`：四級權重轉換。
- `PREFERENCE_LEVEL_WEIGHTS`：四級權重對照表。
- `build_preferences(primary, secondary=None)`：舊版選項式介面，仍接受自訂數值權重。
- `merge_preferences(current, updates)`：合併多輪偏好。
- `filter_by_budget(...)`、`filter_by_storage(...)`、`score_camera_preference(...)`：預留或未完成資料功能。

`RecommendationResult.status`：
- `needs_input`：需求尚未結束、沒有有效偏好，或資料集無法評估已設定偏好。
- `ready`：可正常推薦。
- `blocked`：硬性條件有資料缺漏，不能驗證。
- `provisional`：呼叫端允許未驗證條件下輸出暫定候選。
- `no_match`：沒有符合可驗證硬性條件的候選。

## 10. 測試

在專案根目錄執行：

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

v1.0 測試涵蓋原有 Catalog／推薦流程，以及四級權重、Confidence、Fit／Coverage 分離、Coverage 不影響排序、未知偏好與資料缺漏處理。
