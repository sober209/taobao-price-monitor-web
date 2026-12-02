"""上传预检：把"传上去是空日报"变成"第 3 行缺采集时间"。

monitor.py 保持不变（面试叙事里它是原始脚本），这里只调用它的公开函数：
decode_csv_bytes / detect_header / parse_price / parse_time / FIELDS。
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass, field

import monitor

# 少一列就跑不出结果的字段。挂一漏万，宁可当场报错，不要静默跳过。
REQUIRED_FIELDS = ["商品编号", "商品价格", "采集时间", "手机型号", "商品规格", "价格类型"]

# 可以缺、但会让比较变弱的字段
OPTIONAL_FIELDS = ["商品标题", "商品链接", "数据来源", "备注", "竞品分组", "成本价", "库存"]

# 这两列不进 monitor 的识别范围（它只认自己那套字段），由预检单独读，
# 用来把「建议降价」变成「降到多少还有毛利」。
ECONOMIC_FIELDS = ["成本价", "库存"]

MAX_ISSUES = 50

TEMPLATE_ROWS = [
    {
        "商品编号": "001",
        "商品标题": "Apple iPhone 17 Pro 256GB",
        "手机型号": "iPhone 17 Pro",
        "商品规格": "256GB 深空黑",
        "商品价格": "9999.00",
        "价格类型": "到手价",
        "商品链接": "https://example.com/item/001",
        "采集时间": "2026-12-01 09:00",
        "数据来源": "人工采价",
        "备注": "官方旗舰店，直播间券后",
        "竞品分组": "iPhone17Pro-256",
        "成本价": "8600.00",
        "库存": "40",
    },
    {
        "商品编号": "002",
        "商品标题": "Apple iPhone 17 Pro 256GB 授权专营",
        "手机型号": "iPhone 17 Pro",
        "商品规格": "256GB 深空黑",
        "商品价格": "9490.00",
        "价格类型": "到手价",
        "商品链接": "https://example.com/item/002",
        "采集时间": "2026-12-01 09:00",
        "数据来源": "人工采价",
        "备注": "授权专营店，满减后",
        "竞品分组": "iPhone17Pro-256",
        "成本价": "9100.00",
        "库存": "120",
    },
]


@dataclass
class Preflight:
    """预检结果。ok=True 才允许进入分析。"""

    ok: bool = False
    encoding: str = ""
    header_line: int = 0
    mapped_columns: list[str] = field(default_factory=list)
    missing_columns: list[str] = field(default_factory=list)
    optional_missing: list[str] = field(default_factory=list)
    total_rows: int = 0
    valid_rows: int = 0
    invalid_rows: int = 0
    issues: list[dict] = field(default_factory=list)
    fatal: str = ""

    def summary(self) -> str:
        if self.fatal:
            return self.fatal
        if self.missing_columns:
            return "缺少必填列：" + "、".join(self.missing_columns)
        if self.invalid_rows:
            return "{} 行里有 {} 行不合格，先修数据再分析".format(self.total_rows, self.invalid_rows)
        return "{} 行全部通过预检".format(self.valid_rows)


def _rows_of(raw: bytes):
    text, encoding = monitor.decode_csv_bytes(raw)
    rows = list(csv.reader(io.StringIO(text, newline="")))
    return rows, encoding


def inspect_csv(raw: bytes) -> Preflight:
    """逐行体检。任何一条不合格都记下来，不静默跳过。"""
    result = Preflight()

    if not raw or not raw.strip():
        result.fatal = "文件是空的。"
        return result

    try:
        rows, encoding = _rows_of(raw)
    except UnicodeError as exc:
        result.fatal = str(exc)
        return result

    result.encoding = encoding

    if not rows:
        result.fatal = "文件里没有内容。"
        return result

    try:
        header_index, mapped = monitor.detect_header(rows)
    except ValueError as exc:
        result.fatal = str(exc)
        return result

    result.header_line = header_index + 1
    result.mapped_columns = [f for f in mapped if f]
    present = set(result.mapped_columns)
    result.missing_columns = [f for f in REQUIRED_FIELDS if f not in present]
    result.optional_missing = [f for f in OPTIONAL_FIELDS if f not in present]

    # 同一字段被两列映射（比如同时有 price 和 商品价格）→ 后者会静默覆盖前者，必须当场拦下
    duplicated = sorted({f for f in result.mapped_columns if result.mapped_columns.count(f) > 1})
    if duplicated:
        result.fatal = "表头重复映射：" + "、".join(duplicated) + "。请只保留一列。"
        return result

    # 整列缺失就没必要逐行报了，直接判死
    if result.missing_columns:
        result.fatal = "缺少必填列：" + "、".join(result.missing_columns) + "。请按模板补齐表头。"
        return result

    for line_index, values in enumerate(rows[header_index + 1:], start=header_index + 2):
        if not any(str(v or "").strip() for v in values):
            continue
        result.total_rows += 1
        row = {f: "" for f in monitor.FIELDS}
        for col_index, name in enumerate(mapped):
            if name and col_index < len(values):
                row[name] = str(values[col_index] or "").strip()

        problems = []
        if not row["商品编号"]:
            problems.append(("商品编号", "为空"))
        if not row["商品价格"]:
            problems.append(("商品价格", "为空"))
        else:
            try:
                value = monitor.parse_price(row["商品价格"])
                if not math.isfinite(value):
                    raise ValueError("商品价格必须是有限的数字（nan/inf 不算）")
            except (ValueError, TypeError) as exc:
                problems.append(("商品价格", str(exc)))
        if not row["采集时间"]:
            problems.append(("采集时间", "为空"))
        else:
            try:
                monitor.parse_time(row["采集时间"])
            except (ValueError, TypeError) as exc:
                problems.append(("采集时间", str(exc)))
        for name in ("手机型号", "商品规格", "价格类型"):
            if not row[name]:
                problems.append((name, "为空"))

        if problems:
            result.invalid_rows += 1
            if len(result.issues) < MAX_ISSUES:
                for name, message in problems:
                    result.issues.append({"line": line_index, "field": name, "message": message})
        else:
            result.valid_rows += 1

    # 有任何一行不合格就整体不通过：一条好记录 + 一条坏记录也能算出「看起来正常」的假日报。
    result.ok = result.valid_rows > 0 and result.invalid_rows == 0 and not result.missing_columns
    return result


def template_csv() -> bytes:
    """给用户一份能直接填的模板（Excel 友好：UTF-8 带 BOM）。"""
    fields = list(monitor.FIELDS) + ECONOMIC_FIELDS
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\r\n")
    writer.writeheader()
    for row in TEMPLATE_ROWS:
        writer.writerow({name: row.get(name, "") for name in fields})
    return buffer.getvalue().encode("utf-8-sig")


def economics(raw: bytes) -> dict[tuple[str, str], dict]:
    """单独读「成本价 / 库存」两列，按 (商品编号, 采集时间) 索引。

    monitor.py 不认识这两列，所以这里直接从原始 CSV 取，不动它一行代码。
    """
    rows, _ = _rows_of(raw)
    if not rows:
        return {}
    header_line = 0
    for i, row in enumerate(rows):
        if "商品编号" in row:
            header_line = i
            break
    header = [cell.strip() for cell in rows[header_line]]
    if "成本价" not in header and "库存" not in header:
        return {}
    pos = {name: header.index(name) for name in header if name in ("商品编号", "采集时间", "成本价", "库存")}
    result: dict[tuple[str, str], dict] = {}
    for row in rows[header_line + 1 :]:
        if not any(cell.strip() for cell in row):
            continue
        pid = row[pos["商品编号"]].strip() if "商品编号" in pos and pos["商品编号"] < len(row) else ""
        moment = row[pos["采集时间"]].strip() if "采集时间" in pos and pos["采集时间"] < len(row) else ""
        if not pid or not moment:
            continue
        info: dict = {"成本价": None, "库存": None}
        if "成本价" in pos and pos["成本价"] < len(row):
            text = row[pos["成本价"]].strip().replace(",", "")
            try:
                value = float(text)
                if math.isfinite(value) and value > 0:
                    info["成本价"] = value
            except ValueError:
                pass
        if "库存" in pos and pos["库存"] < len(row):
            text = row[pos["库存"]].strip().replace(",", "")
            try:
                raw_stock = float(text)
                # inf / nan / 负数 一律当没填，避免 int(inf) 抛 OverflowError、负数冒充库存
                if math.isfinite(raw_stock) and raw_stock >= 0:
                    info["库存"] = int(round(raw_stock))
            except ValueError:
                pass
        result[(pid, moment)] = info
    return result


def template_readme() -> str:
    return "\n".join(
        [
            "必填列：" + "、".join(REQUIRED_FIELDS),
            "选填列：" + "、".join(OPTIONAL_FIELDS),
            "",
            "「成本价」和「库存」填了，AI 才会给具体价位建议（比如降到多少还有毛利）；",
            "不填也能跑，但建议只会是方向性的。",
            "",
            "三个最容易出错的地方：",
            "1. 采集时间必须是这个格式：2026-12-01 09:00（不是 12/1，也不要只写日期）。",
            "2. 同一对竞品，手机型号和商品规格必须写成完全一样，否则不会被放在一起比。",
            "3. 价格类型要统一：都写到手价，或都写页面价，不要混着写。",
        ]
    )
