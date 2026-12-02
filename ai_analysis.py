"""把规则算出来的东西，交给大模型讲成人话。

为什么不用 monitor.py 里那个 call_ai_summary：
- 它只传「记录 + 比较结果」，不传阈值、不传两次采价的时间，所以模型只能说
  「未提供阈值」「无法核实」——这正是用户抱怨「没价值」的原因。
- 它把模型调用塞在 analyze() 里，规则与解释耦合，改一个就得动主流程。

这里的做法：monitor.py 一行不改，继续负责算；本模块只负责"解释"，
输入是规则算完之后的全部上下文（阈值、两次采价、变化明细、竞品价差）。
"""

from __future__ import annotations

import csv
import io
import json
import urllib.error
import urllib.request

TIMEOUT = 90

SYSTEM = (
    "你是手机品牌方的电商价格运营，每天要向上级交一份三句话的价格简报。"
    "你只依据给定的数字说话，不编造、不客套、不写总结性废话。"
)

PROMPT_TAIL = """
写作要求（必须全部满足）：
1. 全文不超过 380 字，中文，不用 Markdown 标题，只用「一、二、三」三个小节。
2. 一、今天发生了什么：只写最要紧的 1-2 件事，每件必须带具体数字（降了多少元、降幅几个点、比谁便宜多少）。
3. 二、今天要做什么：给 2-3 条动作，每条写成「谁 + 做什么 + 什么时候」。必须是今天能执行的（调价、盯链接、查券、找采购），不要写「加强监控」这类空话。
4. 三、哪一点最可能看错：只写一条，指出这组数据里最容易导致误判的地方（口径、时间、券、规格差异等），并说明怎么一句话确认。
5. 禁止出现：「建议核实」「需要进一步分析」「赋能」「闭环」「综上」「希望对你有帮助」。
6. 数字后面不要再解释一遍业务含义，直接给判断。
"""


def _endpoint(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    if url.endswith("/v1"):
        return url + "/chat/completions"
    return url + "/v1/chat/completions"


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "cp936"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_rows(csv_bytes: bytes) -> list[dict]:
    """把上传的 CSV 读成 dict 列表，字段名按表头走。"""
    text = _decode(csv_bytes)
    return [dict(r) for r in csv.DictReader(io.StringIO(text))]


def _price(row: dict) -> str:
    for key in ("商品价格", "价格", "price"):
        if key in row and str(row[key]).strip():
            return str(row[key]).strip()
    return "?"


def _brief(rows: list[dict], label: str) -> str:
    lines = [f"【{label} 采价】"]
    for r in rows:
        name = r.get("商品标题") or r.get("商品名称") or r.get("商品编号") or "?"
        shop = r.get("备注") or r.get("店铺") or ""
        spec = " ".join(x for x in (r.get("手机型号", ""), r.get("商品规格", "")) if x)
        lines.append(
            f"- {r.get('商品编号','?')} | {name} | {spec} | {_price(r)} 元 | "
            f"{r.get('价格类型','')} | {shop}"
        )
    return "\n".join(lines)


def build_prompt(threshold: float, days: list[tuple[str, list[dict]]], report: str, extra: str = "") -> str:
    blocks = [_brief(rows, label) for label, rows in days if rows]
    return (
        "下面是同一天里两家店的采价，以及规则引擎算出来的变化与价差。\n\n"
        f"降价提醒阈值：{threshold:g}%（超过这个幅度才算「触发提醒」）\n\n"
        + "\n\n".join(blocks)
        + ("\n\n【已确认的事实（程序筛过，只能用这些下结论）】\n" + extra if extra else "")
        + "\n\n【规则引擎的输出（可信，不要重算）】\n"
        + (report or "（无）")
        + PROMPT_TAIL
    )


def generate(
    api_key: str,
    base_url: str,
    model: str,
    threshold: float,
    days: list[tuple[str, list[dict]]],
    report: str,
    extra: str = "",
) -> tuple[str, str]:
    """返回 (正文, 错误)。错误为空表示成功。"""
    if not api_key.strip():
        return "", ""
    prompt = build_prompt(threshold, days, report, extra)
    body = json.dumps(
        {
            "model": model or "gpt-4.1-mini",
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.3,
            "max_tokens": 900,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        _endpoint(base_url),
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key.strip()}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        return "", f"接口返回 HTTP {exc.code}：{detail}"
    except Exception as exc:  # noqa: BLE001 - 要把原因显示给用户
        return "", f"{type(exc).__name__}: {exc}"
    try:
        return payload["choices"][0]["message"]["content"].strip(), ""
    except Exception:  # noqa: BLE001
        return "", f"返回格式不认识：{str(payload)[:200]}"
