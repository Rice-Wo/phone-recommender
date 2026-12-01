import ast
import json
import re
from pathlib import Path

import pandas as pd

# ===== 設定 =====
ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
INTERIM_DIR = DATA_DIR / "interim"

CSV_PATH = RAW_DIR / "phones.csv"

if not CSV_PATH.is_file():
    raise FileNotFoundError(CSV_PATH)

raw_df = pd.read_csv(CSV_PATH, encoding="utf-8-sig", low_memory=False)


# ===== 儲存空間解析與清洗輔助函式 =====
def _parse_storage_list(val) -> list[int]:
    if pd.isna(val):
        return []
    try:
        parsed = json.loads(val) if isinstance(val, str) else val
    except Exception:
        try:
            parsed = ast.literal_eval(str(val))
        except Exception:
            return []
    if isinstance(parsed, (list, tuple)):
        return [int(x) for x in parsed if isinstance(x, (int, float)) and x > 0]
    return []


def _clean_storage_set(opts: set[int]) -> list[int]:
    """過濾誤混入的 RAM 數值（<=24 GB）並統一 1TB/2TB 為 1024/2048 GB"""
    normalized = set()
    for x in opts:
        if x == 1000:
            normalized.add(1024)
        elif x == 2000:
            normalized.add(2048)
        elif x == 245:
            normalized.add(256)
        else:
            normalized.add(x)

    real_storage = {x for x in normalized if x >= 32}
    if real_storage:
        return sorted(real_storage)
    return sorted(x for x in normalized if x >= 16)


def extract_canonical_name(row) -> str:
    name = str(row.get("name", "")).strip()
    brand = str(row.get("brand", "")).strip()

    # 去掉括號內容，如 (Apple iPhone 15,4) 或 (Global)
    clean = re.sub(r"\s*\([^)]*\)", "", name)

    # 從常見的通訊制式、SIM卡規格、容量或地區後綴處截斷，保留純型號
    # 例如 "Apple iPhone 15 5G A3089 Dual SIM..." -> "Apple iPhone 15"
    clean = re.split(
        r"\s+(?:5G|4G|LTE|TD-LTE|Dual\s+SIM|Single\s+SIM|Global|International|Unlocked|\d+(?:GB|TB))\b",
        clean,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]

    clean = re.sub(r"\s+", " ", clean).strip().lower()
    return f"{brand.lower()}::{clean}"


def extract_model_without_capacity(row) -> str:
    """僅移除容量字樣（如 256GB、1TB），保留 4G/5G 與地區版本區別"""
    name = str(row.get("name", "")).strip()
    brand = str(row.get("brand", "")).strip()
    clean = re.sub(r"\b\d+\s*(?:GB|TB)\b", "", name, flags=re.IGNORECASE)
    clean = re.sub(r"\s+", " ", clean).strip().lower()
    return f"{brand.lower()}::{clean}"


raw_df["_canonical_model"] = raw_df.apply(extract_canonical_name, axis=1)
raw_df["_model_no_cap"] = raw_df.apply(extract_model_without_capacity, axis=1)

# ===== 1. 保留已驗證資料 =====
df = raw_df.loc[raw_df["verified"].eq(True)].copy()

# ===== 2. 跨資料來源的市場篩選（涵蓋所有品牌） =====
mc = df["market_countries"].fillna("")
mr = df["market_regions"].fillna("")
vmc = df["variant.market_country"].fillna("")
vr = df["variant.region"].fillna("")

# 條件 A：明確標註台灣（涵蓋各來源的國家欄位）
is_taiwan = (
        mc.str.contains(r"\bTaiwan\b", case=False, regex=True)
        | vmc.str.contains(r"\bTaiwan\b|\bTW\b", case=False, regex=True)
)

# 條件 B：全球/國際通用版（涵蓋 phonedb 的 Worldwide 與 smartprix 的 global）
is_global = (
        mc.str.contains(r"\bGlobal\b|\bWorldwide\b", case=False, regex=True)
        | mr.str.contains(r"\bGlobal\b|\bWorldwide\b", case=False, regex=True)
        | vmc.str.contains(r"\bGlobal\b|\bWorldwide\b", case=False, regex=True)
        | vr.str.contains(r"\bGlobal\b|\bWorldwide\b", case=False, regex=True)
)

# 設定優先權：1 = 明確台灣版 > 2 = 全球版
df["_region_priority"] = 99
df.loc[is_global, "_region_priority"] = 2
df.loc[is_taiwan, "_region_priority"] = 1

df = df.loc[df["_region_priority"] < 99].copy()


# ===== 3. 彙整各變體的儲存容量並執行去重（台灣版優先於全球版） =====
def _build_storage_map(frame: pd.DataFrame, key_col: str) -> dict[str, list[int]]:
    storage_map: dict[str, list[int]] = {}
    for key, group in frame.dropna(subset=[key_col]).groupby(key_col):
        opts: set[int] = set()
        for val in group["storage_options_gb"].dropna():
            opts.update(_parse_storage_list(val))
        cleaned = _clean_storage_set(opts)
        if cleaned:
            storage_map[key] = cleaned
    return storage_map


tw_canon_storage = _build_storage_map(df, "_canonical_model")
nocap_storage = _build_storage_map(raw_df, "_model_no_cap")
bms_storage = _build_storage_map(raw_df, "base_model_slug")

# 依優先權排序（1 在前），同一款手機只保留台灣版（若無則保留全球版）
df = (
    df.sort_values(by=["_region_priority", "release_date"], ascending=[True, False])
    .drop_duplicates(subset=["_canonical_model"], keep="first")
)


def _resolve_storage_json(row) -> str | None:
    opts = set(tw_canon_storage.get(row["_canonical_model"], []))
    opts.update(nocap_storage.get(row["_model_no_cap"], []))
    if not opts and pd.notna(row.get("base_model_slug")):
        opts.update(bms_storage.get(row["base_model_slug"], []))
    cleaned = _clean_storage_set(opts)
    return json.dumps(cleaned) if cleaned else None


df["storage_options_gb"] = df.apply(_resolve_storage_json, axis=1)

# ===== 4. 刪除全空欄位 =====
df = df.dropna(axis=1, how="all")

# ===== 5. 刪除原始來源欄位 =====
raw_columns = [
    column for column in df.columns
    if column.startswith(("raw_smartprix.", "raw_phones_2024.", "raw_aitoolbuzz."))
]
df = df.drop(columns=raw_columns)

# ===== 6. 檢視並刪除低完整度欄位 =====
MIN_COMPLETENESS = 0.7
WHITELIST_COLUMNS = {"cameras"}

completeness = df.notna().mean().sort_values(ascending=False)

low_completeness_columns = [
    col for col in completeness[completeness < MIN_COMPLETENESS].index
    if col not in WHITELIST_COLUMNS
]
df = df.drop(columns=low_completeness_columns)

# ===== 7. 刪除不需要的欄位（包含暫存輔助欄位） =====
REMOVE_COLUMNS = [
    "image_url",
    "image_attribution",
    "image_license",
    "variant.market_regions",
    "variant.market_country",
    "variant.region",
    "variant.memory.ram_gb",
    "display.size",
    "source_urls",
    "verified",
    "base_model_slug",
    "market_countries",
    "market_regions",
    "_region_priority",
    "_canonical_model",
    "_model_no_cap"
]

df = df.drop(columns=REMOVE_COLUMNS, errors="ignore")

print("\n=== 所有欄位完整度一覽 ===")
for col, ratio in completeness.items():
    status = "保留" if (ratio >= MIN_COMPLETENESS or col in WHITELIST_COLUMNS) else "刪除 ❌"
    print(f"{col:<30} : {ratio:>6.1%}  [{status}]")
# ===== 8. 結果摘要 =====
print(f"保留資料：{len(df)} 筆")
print("\n各品牌保留筆數分佈：")
# print(df["brand"].value_counts().to_string())
print(f"\n保留欄位：{len(df.columns)} 個")

# ===== 9. 輸出中繼清理後資料 =====
OUTPUT_PATH = INTERIM_DIR / "phones.csv"
OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

df.to_csv(OUTPUT_PATH, index=False, encoding="utf-8-sig")

print(f"\n已輸出：{OUTPUT_PATH}")
