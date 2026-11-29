# SmartPick 推薦情境測試紀錄（Module B）— v1.0

## 測試目的

確認同一份手機資料庫在不同偏好組合下會產生合理的相對排序；硬性條件能縮小候選集合；缺失特徵不會被當成規格低分；Fit Score 與 Coverage 依各自定義計算。

## 情境測試

| 情境 | 偏好輸入 | 預期行為 |
|---|---|---|
| 遊戲效能優先 | performance=1.0 | 依 SoC 分數排序 |
| 續航優先 | battery=1.0 | 依電池容量代理指標排序 |
| 輕巧優先 | portability=1.0 | 重量較低者取得較高分 |
| 螢幕優先 | display=1.0 | 依 PPI 代理指標排序 |
| 效能＋續航 | performance=1.0, battery=0.5 | 同時計入兩項可用特徵，並揭露缺值 |
| 續航＋輕巧 | battery=1.0, portability=0.5 | 依兩項有效權重排序 |
| 品牌限制 | brand=Apple | 非 Apple 手機不得進入候選集合 |

## v1.0 評分政策驗證

- Fit Score 分母只納入候選手機有資料的有效權重。
- Confidence 乘入原始權重，調整不同偏好的相對影響。
- Coverage 使用原始權重，不乘 Confidence。
- Coverage 不參與排序；Fit 平手時使用手機名稱作穩定排序。
- 缺失特徵不當成 0 分；沒有可計算有效權重時不產生假分數。
- 未確認但 `status="known"` 的推測偏好可依 Confidence 參與排序，並附 caveat。
- `status="uncertain"` 不參與排序。

## 資料限制

目前 412 筆手機資料適合驗證程式流程與相對排序，不足以證明推薦品質已達到真實市場水準：

- 價格與儲存容量資料尚未完整。
- 相機偏好尚無可計分的相機規格資料。
- 電池容量不等於實際續航時間。
- 重量不代表完整攜帶體驗。
- SoC 分數與 PPI 是規格代理指標，不等於完整使用體驗。

## 執行方式

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

測試通過只代表程式符合目前定義的規則，不應解讀為推薦準確率或使用者滿意度已獲證明。
