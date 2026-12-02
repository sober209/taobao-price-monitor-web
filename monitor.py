# -*- coding: utf-8 -*-
"""淘宝手机竞品价格监控 Agent：编码兼容、双层表头、历史跟踪和竞品横向比价。"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import getpass
import hashlib
import sqlite3
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime
from itertools import combinations
from pathlib import Path
import sys

BASE_DIR = Path(__file__).resolve().parent
PRICE_FILE = BASE_DIR / "taobao_prices.csv"
CHANGE_FILE = BASE_DIR / "taobao_price_changes.csv"
REPORT_FILE = BASE_DIR / "daily_report.md"
HISTORY_DB = BASE_DIR / "taobao_price_history.db"
HISTORY_EXPORT = BASE_DIR / "taobao_price_history.csv"
DEFAULT_THRESHOLD = 5.0
AI_CONFIG = {"api_key": "", "base_url": "https://api.openai.com/v1/chat/completions", "model": "gpt-4.1-mini"}

FIELDS = [
    "商品编号", "商品标题", "手机型号", "商品规格", "商品价格",
    "价格类型", "商品链接", "采集时间", "数据来源", "备注", "竞品分组"
]
RESULT_FIELDS = [
    "比较类型", "商品编号", "商品标题", "参考商品编号", "参考商品标题",
    "手机型号", "商品规格", "价格类型", "本商品价格", "参考价格",
    "价格差额(本商品-参考)", "差价比例(%)", "比较结果",
    "本次采集时间", "参考采集时间"
]
ALIASES = {
    "商品编号": ["商品编号", "product_id", "productid", "id"],
    "商品标题": ["商品标题", "product_title", "title", "商品名称"],
    "手机型号": ["手机型号", "model", "型号"],
    "商品规格": ["商品规格", "specs", "规格"],
    "商品价格": ["商品价格", "price", "价格"],
    "价格类型": ["价格类型", "price_type", "pricetype"],
    "商品链接": ["商品链接", "product_url", "url", "link"],
    "采集时间": ["采集时间", "collected_at", "collectedat", "时间"],
    "数据来源": ["数据来源", "source"],
    "备注": ["备注", "notes", "note"],
    "竞品分组": ["竞品分组", "group", "competitor_group"],
}
ALIAS_TO_FIELD = {
    alias.strip().lower(): field
    for field, aliases in ALIASES.items()
    for alias in aliases
}
CHINESE_HEADERS = set(FIELDS)


def parse_price(value: str) -> float:
    text = str(value or "").strip()
    for token in ("￥", "¥", "元", ",", "，", " "):
        text = text.replace(token, "")
    price = float(text)
    if price <= 0:
        raise ValueError("商品价格必须大于 0")
    return price


def parse_time(value: str) -> datetime:
    text = str(value or "").strip()
    formats = (
        "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
        "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%m/%d",
        "%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M", "%Y.%m.%d",
    )
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(
        "无法识别采集时间 {!r}。建议格式：2026-10-28 20:25 或 2026/10/28 20:25".format(text)
    )


def decode_csv_bytes(raw: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "cp936"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise UnicodeError(
        "无法识别 CSV 编码。请在 Excel 中选择“另存为”→“CSV UTF-8（逗号分隔）”。"
    )


def canonical_header(value: str) -> str | None:
    cleaned = str(value or "").replace("\ufeff", "").strip().lower()
    return ALIAS_TO_FIELD.get(cleaned)


def detect_header(rows: list[list[str]]) -> tuple[int, list[str]]:
    """前 8 行内找表头；中英双表头时优先选中文行。"""
    best = None
    for index, row in enumerate(rows[:8]):
        mapped = [canonical_header(cell) for cell in row]
        recognized = [field for field in mapped if field]
        score = len(set(recognized))
        chinese_score = sum(
            1 for cell in row if str(cell or "").replace("\ufeff", "").strip() in CHINESE_HEADERS
        )
        candidate = (score, chinese_score, -index, index, mapped)
        if best is None or candidate[:3] > best[:3]:
            best = candidate
    if best is None or best[0] < 3:
        raise ValueError("没有找到有效表头。请检查是否包含商品编号、商品价格、采集时间等列。")
    return best[3], best[4]


def read_records(csv_path: Path) -> tuple[list[dict], str, int, list[str]]:
    csv_path = Path(csv_path)
    if not csv_path.exists():
        raise FileNotFoundError("找不到采价表：{}".format(csv_path))
    text, encoding = decode_csv_bytes(csv_path.read_bytes())
    rows = list(csv.reader(io.StringIO(text, newline="")))
    header_index, mapped_headers = detect_header(rows)
    records, warnings = [], []
    for line_index, values in enumerate(rows[header_index + 1:], start=header_index + 2):
        if not any(str(value or "").strip() for value in values):
            continue
        row = {field: "" for field in FIELDS}
        for col_index, field in enumerate(mapped_headers):
            if field and col_index < len(values):
                row[field] = str(values[col_index] or "").strip()
        try:
            if not row["商品编号"]:
                raise ValueError("商品编号为空")
            if not row["商品价格"]:
                raise ValueError("商品价格为空")
            if not row["采集时间"]:
                raise ValueError("采集时间为空")
            for required in ("手机型号", "商品规格", "价格类型"):
                if not row[required]:
                    raise ValueError("{}为空".format(required))
            row["_price"] = parse_price(row["商品价格"])
            row["_time"] = parse_time(row["采集时间"])
            records.append(row)
        except (ValueError, TypeError) as exc:
            warnings.append("第 {} 行跳过：{}".format(line_index, exc))
    return records, encoding, header_index, warnings


def _result(kind, item, reference, price, reference_price, ratio, status, time_text, reference_time):
    return {
        "比较类型": kind,
        "商品编号": item.get("商品编号", ""),
        "商品标题": item.get("商品标题", ""),
        "参考商品编号": reference.get("商品编号", ""),
        "参考商品标题": reference.get("商品标题", ""),
        "手机型号": item.get("手机型号", ""),
        "商品规格": item.get("商品规格", ""),
        "价格类型": item.get("价格类型", ""),
        "本商品价格": "{:.2f}".format(price),
        "参考价格": "{:.2f}".format(reference_price),
        "价格差额(本商品-参考)": "{:+.2f}".format(price - reference_price),
        "差价比例(%)": "{:+.2f}".format(ratio),
        "比较结果": status,
        "本次采集时间": time_text,
        "参考采集时间": reference_time,
    }


def compare_records(records: list[dict], threshold: float = DEFAULT_THRESHOLD) -> list[dict]:
    """同时做两类分析：同一商品的历史价格变化、同规格商品的横向竞品比价。"""
    results = []

    # A. 历史追踪：同一商品编号按采集时间排序，比较相邻两次采价。
    by_product = defaultdict(list)
    for row in records:
        by_product[row["商品编号"]].append(row)

    for product_id, items in by_product.items():
        items.sort(key=lambda item: item["_time"])
        for old, new in zip(items, items[1:]):
            old_price, new_price = old["_price"], new["_price"]
            drop_pct = round((old_price - new_price) / old_price * 100, 2)
            same_basis = all(
                old[field].strip() == new[field].strip()
                for field in ("手机型号", "商品规格", "价格类型")
            )
            if not same_basis:
                status = "跳过历史比较：型号、规格或价格类型不一致"
            elif new_price < old_price and drop_pct >= threshold:
                status = "触发降价提醒"
            elif new_price < old_price:
                status = "价格下降（未达提醒阈值）"
            elif new_price > old_price:
                status = "价格上涨"
            else:
                status = "价格不变"
            results.append(_result(
                "同商品历史变化", new, old, new_price, old_price,
                drop_pct, status, new["采集时间"], old["采集时间"]
            ))

    # B. 横向比价：每个商品编号只取最新记录；型号、规格、价格类型和分组一致才比较。
    latest_by_product = {}
    for product_id, items in by_product.items():
        latest_by_product[product_id] = max(items, key=lambda item: item["_time"])

    groups = defaultdict(list)
    for row in latest_by_product.values():
        key = (
            row["手机型号"].strip().casefold(),
            row["商品规格"].strip().casefold(),
            row["价格类型"].strip().casefold(),
            row["竞品分组"].strip().casefold(),
        )
        groups[key].append(row)

    for group_rows in groups.values():
        if len(group_rows) < 2:
            continue
        group_rows.sort(key=lambda item: item["商品编号"])
        for first, second in combinations(group_rows, 2):
            first_price, second_price = first["_price"], second["_price"]
            if second_price == 0:
                ratio_first = 0.0
            else:
                ratio_first = round((second_price - first_price) / second_price * 100, 2)
            if first_price == second_price:
                status_first = "竞品价格相同"
            elif first_price < second_price:
                status_first = "本商品比参考竞品便宜 {:.2f} 元".format(second_price - first_price)
            else:
                status_first = "本商品比参考竞品贵 {:.2f} 元".format(first_price - second_price)
            results.append(_result(
                "竞品横向比价", first, second, first_price, second_price,
                ratio_first, status_first, first["采集时间"], second["采集时间"]
            ))

            if first_price == 0:
                ratio_second = 0.0
            else:
                ratio_second = round((first_price - second_price) / first_price * 100, 2)
            if first_price == second_price:
                status_second = "竞品价格相同"
            elif second_price < first_price:
                status_second = "本商品比参考竞品便宜 {:.2f} 元".format(first_price - second_price)
            else:
                status_second = "本商品比参考竞品贵 {:.2f} 元".format(second_price - first_price)
            results.append(_result(
                "竞品横向比价", second, first, second_price, first_price,
                ratio_second, status_second, second["采集时间"], first["采集时间"]
            ))
    return results




def _record_identity(row: dict) -> tuple:
    """稳定识别一次采价，重复导入同一 CSV 时不会重复累计。"""
    return (
        str(row.get("商品编号", "")).strip(),
        row["_time"].strftime("%Y-%m-%d %H:%M:%S"),
        round(float(row["_price"]), 2),
        str(row.get("手机型号", "")).strip().casefold(),
        str(row.get("商品规格", "")).strip().casefold(),
        str(row.get("价格类型", "")).strip().casefold(),
    )


def _record_fingerprint(row: dict) -> str:
    parts = [
        str(row.get("商品编号", "")).strip(),
        str(row.get("手机型号", "")).strip().casefold(),
        str(row.get("商品规格", "")).strip().casefold(),
        str(row.get("价格类型", "")).strip().casefold(),
        str(row.get("竞品分组", "")).strip().casefold(),
        row["_time"].strftime("%Y-%m-%d %H:%M:%S"),
        "{:.2f}".format(float(row["_price"])),
    ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _connect_history_db(db_path: Path = HISTORY_DB) -> sqlite3.Connection:
    """打开本地 SQLite 历史库；API Key 不会写入该数据库。"""
    db_path = Path(db_path).expanduser()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fingerprint TEXT NOT NULL UNIQUE,
            product_id TEXT NOT NULL,
            product_title TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            specs TEXT NOT NULL DEFAULT '',
            price REAL NOT NULL,
            price_type TEXT NOT NULL DEFAULT '',
            product_url TEXT NOT NULL DEFAULT '',
            collected_at TEXT NOT NULL,
            collected_at_iso TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            competitor_group TEXT NOT NULL DEFAULT ''
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_price_history_product_time "
        "ON price_history(product_id, collected_at_iso)"
    )
    conn.commit()
    return conn


def import_records_to_history(
    records: list[dict], db_path: Path = HISTORY_DB
) -> tuple[int, set[tuple]]:
    """将本次 CSV 记录追加到持久化历史库，并返回新增数量和新增样本标识。"""
    inserted = 0
    new_identities = set()
    conn = _connect_history_db(db_path)
    try:
        for row in records:
            fingerprint = _record_fingerprint(row)
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO price_history (
                    fingerprint, product_id, product_title, model, specs, price,
                    price_type, product_url, collected_at, collected_at_iso,
                    source, notes, competitor_group
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fingerprint,
                    str(row.get("商品编号", "")).strip(),
                    row.get("商品标题", ""),
                    row.get("手机型号", ""),
                    row.get("商品规格", ""),
                    float(row["_price"]),
                    row.get("价格类型", ""),
                    row.get("商品链接", ""),
                    row.get("采集时间", ""),
                    row["_time"].strftime("%Y-%m-%d %H:%M:%S"),
                    row.get("数据来源", ""),
                    row.get("备注", ""),
                    row.get("竞品分组", ""),
                ),
            )
            if cursor.rowcount:
                inserted += 1
                new_identities.add(_record_identity(row))
        conn.commit()
    finally:
        conn.close()
    return inserted, new_identities


def load_history_records(db_path: Path = HISTORY_DB) -> list[dict]:
    """读取跨运行周期累计的全部采价样本，转回分析引擎所需的数据结构。"""
    conn = _connect_history_db(db_path)
    try:
        rows = conn.execute(
            """
            SELECT product_id, product_title, model, specs, price, price_type,
                   product_url, collected_at, source, notes, competitor_group
            FROM price_history
            ORDER BY collected_at_iso ASC, id ASC
            """
        ).fetchall()
    finally:
        conn.close()

    records = []
    for values in rows:
        row = dict(zip(FIELDS, values))
        row["_price"] = float(row["商品价格"])
        row["_time"] = parse_time(row["采集时间"])
        records.append(row)
    return records


def get_history_stats(db_path: Path = HISTORY_DB) -> dict:
    conn = _connect_history_db(db_path)
    try:
        row = conn.execute(
            """
            SELECT COUNT(*), COUNT(DISTINCT product_id),
                   MIN(collected_at_iso), MAX(collected_at_iso)
            FROM price_history
            """
        ).fetchone()
    finally:
        conn.close()
    return {
        "采价记录数": int(row[0] or 0),
        "商品数量": int(row[1] or 0),
        "最早采集时间": row[2] or "",
        "最近采集时间": row[3] or "",
    }


def export_history_csv(
    db_path: Path = HISTORY_DB, export_path: Path = HISTORY_EXPORT
) -> Path:
    """将本地历史库导出为 Excel 可打开的 UTF-8 CSV。"""
    records = load_history_records(db_path)
    export_path = Path(export_path).expanduser()
    export_path.parent.mkdir(parents=True, exist_ok=True)
    with export_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in records:
            writer.writerow({field: row.get(field, "") for field in FIELDS})
    return export_path


def show_history_summary(db_path: Path = HISTORY_DB) -> None:
    stats = get_history_stats(db_path)
    print("\n本地历史价格库")
    print("- 数据库：{}".format(Path(db_path).resolve()))
    print("- 累计采价记录：{}".format(stats["采价记录数"]))
    print("- 已跟踪商品数：{}".format(stats["商品数量"]))
    print("- 最早采集时间：{}".format(stats["最早采集时间"] or "暂无"))
    print("- 最近采集时间：{}".format(stats["最近采集时间"] or "暂无"))
    records = load_history_records(db_path)
    if records:
        latest = {}
        for row in records:
            latest[row["商品编号"]] = row
        print("\n最新商品价格（最多显示 10 条）：")
        for row in list(latest.values())[-10:]:
            print("  {} | {} | {:.2f} 元 | {}".format(
                row["商品编号"], row["商品标题"] or row["手机型号"],
                row["_price"], row["采集时间"]
            ))


def configure_threshold(current: float) -> float:
    raw = input("降价提醒阈值百分比 [当前 {:.2f}%]：".format(current)).strip()
    if not raw:
        return current
    try:
        value = float(raw)
    except ValueError:
        print("阈值必须是数字，保持原设置。")
        return current
    if not 0 < value <= 100:
        print("阈值范围应为 0 到 100（不含 0），保持原设置。")
        return current
    print("已将本次运行的降价提醒阈值设为 {:.2f}%。".format(value))
    return value


def build_insights(results: list[dict]) -> list[str]:
    """基于规则生成可解释的本地摘要；大模型分析由独立 API 调用完成。"""
    historical = [r for r in results if r.get("比较类型") == "同商品历史变化"]
    alerts = [r for r in historical if r.get("比较结果") == "触发降价提醒"]
    horizontal = [r for r in results if r.get("比较类型") == "竞品横向比价"]
    skipped = [r for r in results if str(r.get("比较结果", "")).startswith("跳过")]

    insights = []
    if alerts:
        biggest = max(alerts, key=lambda r: float(r.get("差价比例(%)", "0").replace("+", "")))
        insights.append(
            "降价预警：{}（编号 {}）本次降价幅度为 {}%，达到提醒阈值；建议复核商品链接、促销条件和库存状态。".format(
                biggest.get("商品标题") or biggest.get("商品编号"),
                biggest.get("商品编号"), biggest.get("差价比例(%)", "0").replace("+", "")
            )
        )
    elif historical:
        insights.append("历史价格：本轮有 {} 条历史价格比较，但没有达到降价提醒阈值的记录。".format(len(historical)))
    else:
        insights.append("历史价格：目前没有同一商品的多次采价记录；持续使用相同商品编号记录新价格后，才能识别历史降价。")

    # 每对商品在比较结果里会有两个方向，只保留一个方向用于摘要。
    pairs = {}
    for row in horizontal:
        a = str(row.get("商品编号", ""))
        b = str(row.get("参考商品编号", ""))
        if not a or not b or a == b:
            continue
        key = tuple(sorted((a, b)))
        if key not in pairs:
            pairs[key] = row

    if pairs:
        comparisons = []
        for (a, b), row in pairs.items():
            price = float(row.get("本商品价格", 0))
            ref_price = float(row.get("参考价格", 0))
            title = row.get("商品标题") or a
            ref_title = row.get("参考商品标题") or b
            cheaper_title, expensive_title = (title, ref_title) if price < ref_price else (ref_title, title)
            gap = abs(price - ref_price)
            base_price = max(price, ref_price)
            pct = (gap / base_price * 100) if base_price else 0
            comparisons.append((gap, cheaper_title, expensive_title, pct, a, b, price, ref_price))
        comparisons.sort(reverse=True)
        largest = comparisons[0]
        if largest[0] == 0:
            insights.append("竞品横向比价：已比较 {} 对商品，当前比较价格相同。".format(len(comparisons)))
        else:
            insights.append(
                "竞品价差：{} 比 {} 便宜 {:.2f} 元，约为高价商品价格的 {:.2f}%；本轮共比较 {} 对商品。".format(
                    largest[1], largest[2], largest[0], largest[3], len(comparisons)
                )
            )
        insights.append("比较建议：确认两款商品的容量、版本、激活要求、发票/保修及优惠券条件一致后，再将价差作为采购或竞品判断依据。")
    else:
        insights.append("竞品横向比价：目前没有满足型号、规格、价格类型和竞品分组条件的商品对。")

    if skipped:
        insights.append("数据质量提醒：有 {} 条记录因型号、规格或价格类型不一致而跳过比较，请先核对采价口径。".format(len(skipped)))
    insights.append("说明：本段为本地规则摘要；如已配置大模型 API，会在后续单独生成 AI 分析。结果仍应结合商品页面和促销条件人工复核。")
    return insights


def build_ai_payload(records: list[dict], results: list[dict]) -> dict:
    """只构造必要的商品/比价摘要，不包含商品链接、备注等非必要字段。"""
    product_summary = []
    latest_by_id = {}
    for row in records:
        pid = row.get("商品编号", "")
        if pid not in latest_by_id or row["_time"] > latest_by_id[pid]["_time"]:
            latest_by_id[pid] = row
    for pid, row in latest_by_id.items():
        product_summary.append({
            "商品编号": pid,
            "商品标题": row.get("商品标题", ""),
            "手机型号": row.get("手机型号", ""),
            "商品规格": row.get("商品规格", ""),
            "价格类型": row.get("价格类型", ""),
            "最新价格": row.get("商品价格", ""),
            "采集时间": row.get("采集时间", ""),
            "竞品分组": row.get("竞品分组", ""),
        })
    compact_results = []
    for row in results[:100]:
        compact_results.append({
            "比较类型": row.get("比较类型", ""),
            "商品编号": row.get("商品编号", ""),
            "商品标题": row.get("商品标题", ""),
            "参考商品编号": row.get("参考商品编号", ""),
            "参考商品标题": row.get("参考商品标题", ""),
            "本商品价格": row.get("本商品价格", ""),
            "参考价格": row.get("参考价格", ""),
            "差价比例(%)": row.get("差价比例(%)", ""),
            "比较结果": row.get("比较结果", ""),
        })
    return {"商品摘要": product_summary[:100], "比价结果": compact_results}


class _NoPostRedirect(urllib.request.HTTPRedirectHandler):
    """避免 urllib 把 301/302/303 的 POST 静默转换为 GET，掩盖原始跳转原因。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.get_method() == "POST":
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _post_chat_completion(api_key: str, base_url: str, request_body: dict) -> str:
    """POST OpenAI-compatible Chat Completions，失败时打印可操作的接口诊断。"""
    url = base_url.strip()
    if not (url.startswith("https://") or url.startswith("http://")):
        raise RuntimeError("接口地址必须以 https:// 或 http:// 开头，且包含完整 API 路径。")
    if not url.rstrip("/").endswith("/chat/completions"):
        raise RuntimeError("当前程序使用 Chat Completions 协议。接口地址需为完整的 /v1/chat/completions 路径，而非只填 /v1；如果服务商仅支持 /v1/responses，需改为 Responses 协议客户端。")

    request = urllib.request.Request(
        url,
        data=json.dumps(request_body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    opener = urllib.request.build_opener(_NoPostRedirect())
    try:
        with opener.open(request, timeout=90) as response:
            raw = response.read(2_000_000)
            response_data = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(4096).decode("utf-8", errors="replace")
        except (OSError, ValueError):
            body = ""
        detail = ""
        if body:
            try:
                parsed = json.loads(body)
                error = parsed.get("error", parsed) if isinstance(parsed, dict) else parsed
                if isinstance(error, dict):
                    detail = str(error.get("message") or error.get("error") or error.get("detail") or error)
                else:
                    detail = str(error)
            except (json.JSONDecodeError, ValueError):
                import re
                detail = re.sub(r"<[^>]*>", " ", body)
        # 万一网关回显密钥，避免打印到控制台。
        detail = " ".join(detail.replace(api_key, "[API KEY 已隐藏]").split())[:500]
        location = (exc.headers.get("Location") or "").replace(api_key, "[API KEY 已隐藏]")
        method_allow = exc.headers.get("Allow", "")
        tips = {
            400: "请求参数或模型不支持；尝试选择平台显示的可用模型，且不要发送不兼容的模型参数。",
            401: "API Key 无效、未启用或属于其他服务商。",
            403: "令牌或模型访问权限不足。",
            404: "接口地址不存在，或模型 ID 不存在。",
            405: "服务器拒绝此路径的 POST；请核实提供商是否支持 /v1/chat/completions，或是否需要 /v1/responses。",
            429: "额度不足或触发速率限制。",
            500: "服务端内部错误，建议查看平台调用日志。",
            502: "上游网关异常，建议稍后重试并查看平台调用日志。",
            503: "服务暂时不可用。",
        }
        parts = ["HTTP {}：{}".format(exc.code, tips.get(exc.code, "模型接口请求失败。"))]
        if location:
            parts.append("服务器返回重定向 Location：{}（原请求是 POST；程序未自动改成 GET）".format(location))
        if method_allow:
            parts.append("服务器允许的方法 Allow：{}".format(method_allow))
        if detail:
            parts.append("服务器错误详情：{}".format(detail))
        parts.append("请求地址：{}".format(url.replace(api_key, "[API KEY 已隐藏]")))
        parts.append("请求模型：{}".format(request_body.get("model", "")))
        raise RuntimeError("\n".join(parts)) from None
    except urllib.error.URLError as exc:
        raise RuntimeError("无法连接模型 API：{}。请检查网络、DNS、代理和接口地址。".format(exc.reason)) from None
    except TimeoutError:
        raise RuntimeError("模型 API 请求超时（90 秒），请检查网络和服务端响应速度。") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise RuntimeError("模型 API 返回内容不是有效 JSON。请检查接口协议兼容性。") from None

    if isinstance(response_data, dict) and response_data.get("error"):
        raise RuntimeError("服务商返回错误：{}".format(str(response_data["error"])[:500]))
    try:
        content = response_data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("模型 API 返回结构不符合 Chat Completions 格式。若是 Responses 协议，请使用支持 /v1/responses 的客户端。") from None
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("模型 API 返回了空的分析内容。")
    return content.strip()


def call_ai_summary(records: list[dict], results: list[dict], api_key: str,
                    base_url: str, model: str) -> str:
    """构造分析内容并调用 OpenAI-compatible Chat Completions 接口。"""
    payload_data = build_ai_payload(records, results)
    system_prompt = (
        "你是一名严谨的电商竞品价格分析助手。请只根据用户提供的数据分析，不得编造销量、库存、"
        "历史行情、优惠券或原因。区分同商品历史价格变化与不同商品横向价差。"
        "请用简体中文输出：1)关键发现 2)需要人工核实的风险 3)下一步建议。"
        "如果数据不足，明确说数据不足。不要把横向价差说成历史降价。"
    )
    # 不传 temperature：一些推理模型或中转站会拒绝非默认温度参数。
    request_body = {
        "model": model,
        "stream": False,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(payload_data, ensure_ascii=False)},
        ],
    }
    return _post_chat_completion(api_key, base_url, request_body)


def configure_ai_api() -> None:
    """仅在当前进程中配置令牌，不写入文件。"""
    print("\nAI 接口配置（仅保存在本次程序运行期间，不写入文件）")
    print("提示：测试和调用模型可能产生 API 费用；价格数据会发送到指定服务商。")
    key = getpass.getpass("请输入 API Key（输入内容不会显示）：").strip()
    if not key:
        print("未输入 API Key，保持当前配置不变。")
        return
    provider_default = "https://api.openclawplan.com/v1/chat/completions"
    base_url = input("接口完整地址 [默认 {}]：".format(provider_default)).strip() or provider_default
    print("注意：请填写平台【查看可用模型】里真正可用的模型 ID。")
    model_default = "gemini-4-hydrogen"
    model = input("模型 ID [默认 {}]：".format(model_default)).strip() or model_default
    AI_CONFIG.update({"api_key": key, "base_url": base_url, "model": model})
    print("已在当前会话配置模型接口：{} | 模型：{}".format(base_url, model))
    print("建议先在主菜单选择 [V] 验证 API，再运行 [R] 分析。")


def verify_ai_api() -> None:
    """仅发送极短消息，方便判断网关、模型和令牌问题。可能产生少量费用。"""
    if not AI_CONFIG["api_key"]:
        print("请先选择 [A] 配置 API Key、完整接口地址和模型 ID。")
        return
    print("\nAPI 连通性测试（会发起一次可能产生费用的小请求）")
    print("完整地址：{}".format(AI_CONFIG["base_url"]))
    print("模型名称：{}".format(AI_CONFIG["model"]))
    try:
        answer = _post_chat_completion(
            AI_CONFIG["api_key"], AI_CONFIG["base_url"],
            {"model": AI_CONFIG["model"], "stream": False,
             "messages": [{"role": "user", "content": "请只回复：OK"}]},
        )
        print("API 测试成功，模型返回：{}".format(answer[:300]))
        print("现在可以选择 [R] 正式生成 AI 分析。")
    except RuntimeError as exc:
        print("API 测试失败：\n{}".format(exc))
        print("注意：若网页中的接口不能接受 POST，必须咨询服务商或改用其支持的 API 协议。")


def safe_write_results(results: list[dict], ai_summary: str = "", run_meta: dict | None = None) -> tuple[Path | None, Path | None]:
    run_meta = run_meta or {}
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidates = [
        (CHANGE_FILE, BASE_DIR / "daily_report.md"),
        (BASE_DIR / "运行结果" / ("taobao_price_changes_" + stamp + ".csv"),
         BASE_DIR / "运行结果" / ("daily_report_" + stamp + ".md")),
        (Path.home() / "淘宝Agent运行结果" / ("taobao_price_changes_" + stamp + ".csv"),
         Path.home() / "淘宝Agent运行结果" / ("daily_report_" + stamp + ".md")),
    ]
    last_error = None
    for csv_path, report_path in candidates:
        try:
            csv_path.parent.mkdir(parents=True, exist_ok=True)
            with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=RESULT_FIELDS, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(results)
            historical_alerts = sum(1 for r in results if r["比较类型"] == "同商品历史变化" and r["比较结果"] == "触发降价提醒")
            lines = [
                "# 淘宝手机竞品价格监控日报", "",
                "- 生成时间：{}".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                "- 比价结果数：{}".format(len(results)),
                "- 历史降价提醒数：{}".format(historical_alerts),
                "- 本次 CSV 有效记录数：{}".format(run_meta.get("input_records", "未提供")),
                "- 本次新增入库记录数：{}".format(run_meta.get("new_records", "未提供")),
                "- 历史库累计采价记录数：{}".format(run_meta.get("total_records", "未提供")),
                "- 本轮新增降价预警数：{}".format(run_meta.get("new_alerts", "未提供")), "",
                "## 智能分析摘要（规则驱动版）", "",
            ]
            lines.extend(["- " + item for item in build_insights(results)])
            if ai_summary:
                lines.extend(["", "## 大模型分析", "", ai_summary, ""])
            lines.extend(["", "## 分析明细", ""])
            if not results:
                lines.append("当前没有可比较的结果。历史跟踪需要同一商品编号至少两次采价；横向比价需要至少两个商品具有一致的型号、规格、价格类型和竞品分组。")
            else:
                for row in results:
                    lines.append(
                        "- **{kind}**：{title}（{pid}） vs {ref_title}（{ref_pid}）："
                        "{price} 元 vs {ref_price} 元；{status}".format(
                            kind=row["比较类型"], title=row["商品标题"] or row["商品编号"],
                            pid=row["商品编号"], ref_title=row["参考商品标题"] or row["参考商品编号"],
                            ref_pid=row["参考商品编号"], price=row["本商品价格"],
                            ref_price=row["参考价格"], status=row["比较结果"]
                        )
                    )
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return csv_path, report_path
        except OSError as exc:
            last_error = exc
    print("结果保存失败：{}".format(last_error))
    print("请关闭 Excel 中打开的结果 CSV 后重试。")
    return None, None


def demo() -> None:
    demo_rows = []
    demo_specs = [
        ("DEMO001", "演示商品 A（虚构）", 5000, "2026-10-26 09:00"),
        ("DEMO001", "演示商品 A（虚构）", 4700, "2026-10-27 09:00"),
        ("DEMO002", "演示商品 B（虚构）", 4800, "2026-10-27 09:00"),
    ]
    for pid, title, price, time_text in demo_specs:
        demo_rows.append({
            "商品编号": pid, "商品标题": title, "手机型号": "演示型号",
            "商品规格": "256GB/国行", "商品价格": str(price),
            "价格类型": "页面标价", "竞品分组": "演示组",
            "采集时间": time_text, "_price": float(price), "_time": parse_time(time_text),
        })
    results = compare_records(demo_rows)
    print("\n演示数据（虚构，仅用于验证规则）：")
    print("同一商品：5000 元降至 4700 元，降幅 6%，触发降价提醒。")
    print("同时演示不同商品编号之间的横向比价。")
    saved_csv, saved_report = safe_write_results(results)
    if saved_csv:
        print("比价明细已保存到：{}".format(saved_csv))
    if saved_report:
        print("日报已保存到：{}".format(saved_report))
    print("真实淘宝价格仍需人工采集后导入 CSV。")


def analyze(csv_path: Path, threshold: float, history_db_path: Path = HISTORY_DB) -> None:
    records, encoding, header_index, warnings = read_records(csv_path)
    print("CSV 编码识别结果：{}".format(encoding))
    print("识别到的表头：第 {} 行".format(header_index + 1))
    if warnings:
        print("\n数据格式提示：")
        for warning in warnings:
            print(" - " + warning)
    print("\n本次 CSV 有效记录数：{}".format(len(records)))
    if not records:
        print("没有有效记录，未写入历史库。请检查商品编号、商品价格、采集时间、型号、规格和价格类型。")
        return

    inserted_count, new_identities = import_records_to_history(records, history_db_path)
    all_records = load_history_records(history_db_path)
    stats = get_history_stats(history_db_path)
    print("本次新增入库记录数：{}".format(inserted_count))
    print("历史库累计采价记录数：{}".format(stats["采价记录数"]))
    print("已跟踪商品数：{}".format(stats["商品数量"]))
    if inserted_count == 0:
        print("提示：本次导入记录均已存在，已自动去重；仍会基于历史库重新分析。")

    # 对累计历史数据分析，跨多次程序运行也能形成同商品价格序列。
    results = compare_records(all_records, threshold)
    historical_count = sum(1 for r in results if r["比较类型"] == "同商品历史变化")
    competitor_count = sum(1 for r in results if r["比较类型"] == "竞品横向比价")
    new_alerts = [
        row for row in results
        if row["比较类型"] == "同商品历史变化"
        and row["比较结果"] == "触发降价提醒"
        and (
            row["商品编号"],
            parse_time(row["本次采集时间"]).strftime("%Y-%m-%d %H:%M:%S"),
            round(float(row["本商品价格"]), 2),
            str(row.get("手机型号", "")).strip().casefold(),
            str(row.get("商品规格", "")).strip().casefold(),
            str(row.get("价格类型", "")).strip().casefold(),
        ) in new_identities
    ]
    print("累计历史价格比较结果：{}".format(historical_count))
    print("当前竞品横向比价结果：{}".format(competitor_count))
    print("本次新增降价预警：{}".format(len(new_alerts)))
    for row in new_alerts:
        print("[降价预警] {}（{}）从 {} 元降至 {} 元，降幅 {}%。".format(
            row["商品标题"] or row["商品编号"], row["商品编号"],
            row["参考价格"], row["本商品价格"],
            row["差价比例(%)"].replace("+", "")
        ))

    if results:
        for row in results:
            print("[{}] {}（{}） {} 元 vs {}（{}） {} 元 -> {}".format(
                row["比较类型"], row["商品标题"], row["商品编号"], row["本商品价格"],
                row["参考商品标题"], row["参考商品编号"], row["参考价格"], row["比较结果"]
            ))
    else:
        print("暂时没有可比较结果。")
        print("历史跟踪：同一商品编号至少需要两次采价。")
        print("横向比价：两个商品的型号、规格、价格类型及竞品分组需要一致。")

    print("\n智能分析摘要（规则驱动版）：")
    for insight in build_insights(results):
        print("- " + insight)

    ai_summary = ""
    if AI_CONFIG["api_key"]:
        print("\n正在调用已配置的大模型接口...")
        try:
            ai_summary = call_ai_summary(
                all_records, results, AI_CONFIG["api_key"],
                AI_CONFIG["base_url"], AI_CONFIG["model"]
            )
            print("\n大模型分析结果：")
            print(ai_summary)
        except RuntimeError as exc:
            print("大模型分析未成功：{}".format(exc))
            print("继续保留本地规则分析结果。")
    else:
        print("\n尚未配置大模型 API；当前使用本地规则分析。")
        print("如有 API Key，可返回菜单选择 [A] Configure AI API，再运行 [R]。")

    run_meta = {
        "input_records": len(records),
        "new_records": inserted_count,
        "total_records": stats["采价记录数"],
        "new_alerts": len(new_alerts),
    }
    saved_csv, saved_report = safe_write_results(results, ai_summary=ai_summary, run_meta=run_meta)
    if saved_csv:
        print("比价明细已保存到：{}".format(saved_csv))
    if saved_report:
        print("日报已保存到：{}".format(saved_report))
    print("历史数据库已保存到：{}".format(Path(history_db_path).resolve()))


def run_tests() -> None:
    import tempfile
    tests = []

    def check(name, condition):
        if not condition:
            raise AssertionError("测试失败：" + name)
        tests.append(name)

    check("人民币符号价格解析", parse_price("￥9,999") == 9999)
    check("横杠日期时间解析", parse_time("2026-10-28 20:25").minute == 25)
    check("斜杠日期时间解析", parse_time("2026/10/28 20:25").minute == 25)

    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "bilingual_gbk.csv"
        content = (
            "product_id,product_title,model,specs,price,price_type,product_url,collected_at,source,notes\n"
            "商品编号,商品标题,手机型号,商品规格,商品价格,价格类型,商品链接,采集时间,数据来源,备注\n"
            "001,手机A,iPhone 17 Pro,256GB/国行,9999,页面标价,https://example.com/a,2026/10/27 09:00,淘宝人工采价,首次采集\n"
            "002,手机B,iPhone 17 Pro,256GB/国行,9499,页面标价,https://example.com/b,2026/10/28 09:00,淘宝人工采价,竞品采价\n"
        )
        path.write_bytes(content.encode("gbk"))
        records, encoding, header_index, warnings = read_records(path)
        check("GBK/ANSI 编码识别", encoding in ("gb18030", "cp936"))
        check("双层中英表头优先识别中文行", header_index == 1)
        check("双层表头下两条商品记录均被读取", len(records) == 2)
        check("CSV 行无数据格式警告", len(warnings) == 0)
        horizontal = [r for r in compare_records(records) if r["比较类型"] == "竞品横向比价"]
        check("不同商品编号的同规格商品可横向比价", len(horizontal) == 2)
        check("竞品横向比价识别低价商品", any("便宜 500.00 元" in r["比较结果"] for r in horizontal))
        insights = build_insights(horizontal)
        check("智能摘要指出竞品价差", any("500.00 元" in item for item in insights))
        check("智能摘要说明本地规则与 AI 分析分工", any("本段为本地规则摘要" in item for item in insights))
        ai_payload = build_ai_payload(records, horizontal)
        check("大模型数据包不包含商品链接", "商品链接" not in str(ai_payload))
        check("大模型数据包包含比较结果", len(ai_payload["比价结果"]) == 2)

        history_path = Path(temp) / "utf8_history.csv"
        history_content = (
            "商品编号,商品标题,手机型号,商品规格,商品价格,价格类型,商品链接,采集时间,数据来源,备注\n"
            "A1,手机A,iPhone 17 Pro,256GB/国行,5000,页面标价,,2026-10-26 09:00,人工采价,第一次\n"
            "A1,手机A,iPhone 17 Pro,256GB/国行,4700,页面标价,,2026-10-27 09:00,人工采价,第二次\n"
        )
        history_path.write_text(history_content, encoding="utf-8-sig")
        history_records, _, history_header, history_warnings = read_records(history_path)
        check("UTF-8 中文表头兼容", len(history_records) == 2 and history_header == 0 and not history_warnings)
        historical = [r for r in compare_records(history_records) if r["比较类型"] == "同商品历史变化"]
        check("同商品降价 6% 触发提醒", historical[0]["比较结果"] == "触发降价提醒")
        check("同商品降价幅度计算正确", historical[0]["差价比例(%)"] == "+6.00")

        # 验证跨两次导入的持久化历史：第一次只存档，第二次能识别降价；重复导入不重复计数。
        db_path = Path(temp) / "persistent_history.sqlite3"
        first_batch = [history_records[0]]
        second_batch = [history_records[1]]
        inserted_first, first_keys = import_records_to_history(first_batch, db_path)
        check("首次采价写入持久化数据库", inserted_first == 1)
        check("单次采价可从数据库重新读取", len(load_history_records(db_path)) == 1)
        inserted_duplicate, _ = import_records_to_history(first_batch, db_path)
        check("重复导入同一采价自动去重", inserted_duplicate == 0)
        inserted_second, second_keys = import_records_to_history(second_batch, db_path)
        persisted = load_history_records(db_path)
        check("第二次独立导入追加到历史库", inserted_second == 1 and len(persisted) == 2)
        persisted_history = [
            r for r in compare_records(persisted)
            if r["比较类型"] == "同商品历史变化"
        ]
        check("跨导入周期识别同商品降价预警",
              len(persisted_history) == 1 and persisted_history[0]["比较结果"] == "触发降价提醒")
        new_alert_keys = {
            (r["商品编号"], parse_time(r["本次采集时间"]).strftime("%Y-%m-%d %H:%M:%S"),
             round(float(r["本商品价格"]), 2), str(r.get("手机型号", "")).strip().casefold(),
             str(r.get("商品规格", "")).strip().casefold(), str(r.get("价格类型", "")).strip().casefold())
            for r in persisted_history if r["比较结果"] == "触发降价提醒"
        }
        check("新增预警可正确关联不同日期格式的 CSV 记录",
              any((r["商品编号"], r["_time"].strftime("%Y-%m-%d %H:%M:%S"),
                   round(r["_price"], 2), str(r.get("手机型号", "")).strip().casefold(),
                   str(r.get("商品规格", "")).strip().casefold(),
                   str(r.get("价格类型", "")).strip().casefold()) in new_alert_keys for r in second_batch))
        check("历史数据库统计商品和采价数量",
              get_history_stats(db_path)["采价记录数"] == 2
              and get_history_stats(db_path)["商品数量"] == 1)
        exported = export_history_csv(db_path, Path(temp) / "history_export.csv")
        check("历史价格库可导出为 CSV", exported.exists() and len(exported.read_text(encoding="utf-8-sig").splitlines()) == 3)

        mismatch_path = Path(temp) / "mismatch.csv"
        mismatch_content = (
            "商品编号,商品标题,手机型号,商品规格,商品价格,价格类型,采集时间\n"
            "A1,手机A,iPhone 17 Pro,256GB,5000,页面标价,2026-10-26 09:00\n"
            "A2,手机B,iPhone 17 Pro,512GB,4500,页面标价,2026-10-27 09:00\n"
        )
        mismatch_path.write_text(mismatch_content, encoding="utf-8-sig")
        mismatch_records, _, _, _ = read_records(mismatch_path)
        check("规格不同的商品不会错误横向比较", compare_records(mismatch_records) == [])

    print("自动化测试通过：{}/{} 项".format(len(tests), len(tests)))
    for index, name in enumerate(tests, 1):
        print("{:02d}. {}".format(index, name))


def main() -> int:
    parser = argparse.ArgumentParser(description="淘宝手机竞品价格监控 Agent")
    parser.add_argument("--csv", default=str(PRICE_FILE), help="采价表路径")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD, help="降价提醒阈值百分比")
    parser.add_argument("--history-db", default=str(HISTORY_DB), help="本地历史价格数据库路径")
    parser.add_argument("--test", action="store_true", help="运行内置测试")
    args = parser.parse_args()

    if args.test:
        run_tests()
        return 0

    history_db_path = Path(args.history_db).expanduser().resolve()
    threshold = args.threshold
    while True:
        print("\n================================================")
        print("TAOBAO PHONE COMPETITOR MONITOR")
        print("================================================")
        print("[D] Run demo data")
        print("[R] Import CSV and analyze all accumulated history")
        print("[A] Configure AI API for this session")
        print("[V] Verify/test AI API connection")
        print("[H] View local price history")
        print("[X] Export accumulated price history to CSV")
        print("[T] Configure price-drop alert threshold")
        print("[Q] Quit")
        choice = input("Choose D, R, A, V, H, X, T, or Q: ").strip().upper()
        if choice == "D":
            try:
                demo()
            except Exception as exc:
                print("演示失败：{}".format(exc))
            input("\nPress Enter to return to the menu...")
        elif choice == "R":
            try:
                analyze(Path(args.csv).expanduser().resolve(), threshold, history_db_path)
            except Exception as exc:
                print("分析失败：{}".format(exc))
                print("请检查 CSV 文件、历史数据库路径和文件权限。")
            input("\nPress Enter to return to the menu...")
        elif choice == "A":
            try:
                configure_ai_api()
            except (KeyboardInterrupt, EOFError):
                print("\n已取消 API 配置。")
        elif choice == "V":
            verify_ai_api()
            input("\nPress Enter to return to the menu...")
        elif choice == "H":
            try:
                show_history_summary(history_db_path)
            except Exception as exc:
                print("读取历史库失败：{}".format(exc))
            input("\nPress Enter to return to the menu...")
        elif choice == "X":
            try:
                exported = export_history_csv(history_db_path)
                print("历史价格数据已导出到：{}".format(exported))
            except Exception as exc:
                print("导出失败：{}".format(exc))
            input("\nPress Enter to return to the menu...")
        elif choice == "T":
            threshold = configure_threshold(threshold)
        elif choice == "Q":
            print("Goodbye.")
            break
        else:
            print("请输入 D、R、A、V、H、X、T 或 Q。")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
