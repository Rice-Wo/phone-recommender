# SmartPick 後端推薦系統交接規格（Module B）— v1.0

## 1. 交接目的與責任邊界

Module B 接收標準化的 `SessionState`，負責 Knowledge-Based 硬性條件檢查、Content-Based 偏好評分、Hybrid 排序、推薦理由、資料完整度與未驗證條件揭露。

Module B 不負責 Streamlit UI、題目設計、LLM Prompt、自然語言理解或追問文案。C 模組負責語意解析與追問；B 提供標準資料契約及推薦結果；E 負責呈現。

## 2. 兩種互動模式共用同一契約

- Structured Wizard：選項式精靈將答案轉成標準 `SessionState`。
- Conversational Wizard：LLM／對話模組解析自然語言、追問並整理成相同的 `SessionState`。

兩者不得各自實作推薦分數；都由整合層呼叫 `recommend(state, top_k=3)`。

## 3. SessionState

```python
SessionState(
    interaction_mode="structured" | "conversational",
    intake_complete=False,
    brand=None,
    preferred_brands=(),
    min_ram_gb=None,
    min_battery_mah=None,
    max_weight_g=None,
    min_soc_score=None,
    preferred_os=None,
    budget_max_twd=None,
    min_storage_gb=None,
    preferences={},
    usage_scenarios=(),
)
```

`intake_complete=True` 代表使用者允許開始推薦，不代表所有欄位都已知。應在使用者明確表示已回答夠了或要求推薦後才設為 True。

## 4. PreferenceSignal：C／D 模組必須遵循

```python
PreferenceSignal(
    weight=1.0,
    confidence=1.0,
    status="known",       # known / uncertain / indifferent
    source="user",
    confirmed=True,
)
```

### 權重對照

| 使用者表達 | weight |
|---|---:|
| 非常重要 | 1.00 |
| 重要 | 0.75 |
| 有點在意 | 0.40 |
| 不在意 | 0.00 |
| 不確定 | `None`，不設定權重 |

使用 `weight_for_importance("重要")` 可取得標準權重。舊介面仍接受 0～1 float，但新整合請採四級權重。

### 欄位語意

- `weight`：使用者重視程度，0～1；`None` 表示尚未設定。
- `confidence`：偏好判讀可信度，0～1。
- `status="known"`：有可供計分的偏好方向。即使 `confirmed=False`，仍可依 Confidence 參與排序。
- `status="uncertain"`：使用者不確定或系統沒有足夠判斷，不參與排序；建議 `weight=None`。
- `status="indifferent"`：使用者明確不在意，不參與排序；建議 `weight=0.0`。
- `confirmed=True`：使用者明確確認；明確確認的偏好 Confidence 設為 1.0。
- `confirmed=False`：尚未經使用者確認的推測。若 status 為 known，可帶低 Confidence 參與排序，結果會附 caveat；若 status 為 uncertain，則完全不參與。

**特別注意：** `confirmed=False` 不代表必然不計分。`status` 決定偏好是否有可用方向，`confidence` 決定該方向影響力。C 模組不得把「不確定」轉成權重 0；「不確定」與「不在意」不同。

## 5. 評分規則與 E 模組呈現

### Fit Score

有效權重：`effective_weight = raw_weight * confidence`。


候選手機 Fit Score 只以該手機具有可用資料的偏好項目計算：

\[
Fit=\frac{\sum_{i\in K_p}w_{raw,i}c_i s_{p,i}}{\sum_{i\in K_p}w_{raw,i}c_i}
\]

Fit Score 範圍 0～100。缺少資料不當成 0 分；若沒有可計算的有效權重，`score=None`。

### Coverage

\[
Coverage=\frac{\sum_{i\in K_p}w_{raw,i}}{\sum_{i\in R_u}w_{raw,i}}\times100\%
\]

Coverage 衡量資料完整度，不乘 Confidence。程式欄位 `data_coverage` 為 0～1，前端顯示百分比時乘以 100。

### 排序與警告

- 排序依 Fit Score 由高至低；平分依手機名稱排序。
- Coverage 不參與 Fit 計算，也不參與排序。
- Coverage 獨立顯示；低於 100% 時結果會附資料缺漏警告及個別 caveats。
- v1.0 不設定任意 Coverage 門檻。
- `score=None` 必須以「無可計算分數／資料不足」呈現，不可格式化成 0 分。

## 6. 硬性條件與缺值

硬性條件由 B 篩選，軟性偏好由 B 評分。同一規格可依使用者語意成為硬性或軟性條件。

預算只使用台灣官方建議售價；儲存容量缺漏不能視為符合。預設遇到未驗證的預算／容量硬性條件時回傳 `blocked`。只有整合端明確傳入 `allow_unverified_constraints=True` 才可回傳 `provisional`，且 E 必須醒目呈現警告。不得自行放寬使用者明確條件。

## 7. 推薦結果契約

`RecommendationResult`：
- `items`：Top-K 推薦項目。
- `candidate_count`：Catalog 總數。
- `filtered_count`：硬性條件篩選後候選數。
- `warnings`：整體警告。
- `needs_input`：是否需要互動模組繼續蒐集。
- `unverified_constraints`：無法驗證的硬性條件。
- `status`：`needs_input`／`ready`／`blocked`／`provisional`／`no_match`。

`RecommendationItem`：
- `phone_slug`、`phone_name`。
- `score`：Fit Score（0～100，可能為 `None`）。為維持 v3 相容性，欄位名稱暫時保留 `score`。
- `score_breakdown`：各可用特徵分數（0～100）。
- `data_coverage`：Coverage（0～1）。
- `reasons`：推薦理由。
- `caveats`：單筆手機資料限制、未確認偏好等提醒。

## 8. 模組交接事項

### C：語意理解與對話
- 將自然語言轉為標準偏好 key、四級 weight、confidence、status、source、confirmed。
- 明確確認的偏好設 `confirmed=True`、`confidence=1.0`。
- 未確認但有方向的推測可設 `status="known"`、`confirmed=False`，並給合理的低 Confidence。
- 無法判斷或使用者表示不確定時設 `status="uncertain"`、`weight=None`。
- 不在意設 `status="indifferent"`、`weight=0.0`。
- 不自行計算分數或排序；持續追問與否由對話流程控制。

### D：偏好與回饋
- 保存原始 weight、confidence、status、source、confirmed。
- 不要只保存 effective_weight，否則失去使用者原始重視程度與解析可信度的區別。
- 使用者修正偏好時更新對應訊號，保留可追溯來源。

### E：前端與整合
- 顯示 Fit Score 與 Coverage 兩個不同指標。
- `data_coverage` 顯示為百分比。
- `score=None` 顯示資料不足，不可顯示為 0 分。
- 顯示 `warnings`、`unverified_constraints`、每支手機的 `caveats`。
- `blocked` 不得顯示為正式符合條件的推薦；`provisional` 必須標示暫定。
- Coverage 不得被前端重新混入排序。

## 9. 目前資料能力

目前可計分：performance（SoC 分數）、battery（電池容量代理）、portability（重量反向）、display（PPI 代理）。Camera、storage、price 尚未具備完整可驗證評分能力。不得將電池容量宣稱為續航時間，也不得將 PPI 或 SoC 分數宣稱為完整使用體驗。

## 10. 測試指令

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```
