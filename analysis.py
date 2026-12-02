"""决策资格漏斗：把"算出来的差价"筛成"能拿去调价的结论"。

为什么要有这一层：monitor.compare_records 只保证"型号/规格/价格类型/分组一致"，
它不知道两条记录是不是同一天采的、促销条件是否一样、这一批数据是否已经过期。
如果不过滤，首页会拿一条两周前的、带券的价，建议你今天降价。

规则（全部可在页面上调）：
- 横向比价按无向商品对去重；涉及"我经营的商品"时，方向固定为「我 vs 竞品」。
- 两条记录采集时间相差超过窗口 → 不可比（时间不一致）。
- 记录距"数据截至时间"超过窗口 → 过期（不用来决策，只供查看）。
- 备注/价格类型/数据来源 三者：非空且不同 → 条件不同（不可比）；有空白 → 条件未知（仅供参考）。
- 历史比较同样过一遍，避免"普通价 vs 券后价"被当成降价。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

HISTORY = "同商品历史变化"
HORIZONTAL = "竞品横向比价"

CONFIRMED = "已确认可比"
DIFFERENT = "条件不同"
UNKNOWN = "条件未知"

ELIGIBLE = "可作为依据"
REFERENCE = "仅供参考"
EXCLUDED = "不参与决策"


@dataclass
class Options:
    my_id: str = ""
    window_hours: float = 24.0


def parse_dt(text: str) -> datetime | None:
    text = str(text or "").strip()
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y/%m/%d",
        "%Y.%m.%d %H:%M:%S",
        "%Y.%m.%d %H:%M",
        "%Y.%m.%d",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def index_records(records: list[dict]) -> dict[tuple[str, str], dict]:
    """按 (商品编号, 采集时间) 建索引，好回查备注、来源这些 compare_records 不返回的字段。"""
    index = {}
    for row in records:
        key = (str(row.get("商品编号", "")).strip(), str(row.get("采集时间", "")).strip())
        index[key] = row
    return index


def _record_of(result: dict, side: str, index: dict) -> dict:
    if side == "self":
        key = (str(result.get("商品编号", "")).strip(), str(result.get("本次采集时间", "")).strip())
    else:
        key = (str(result.get("参考商品编号", "")).strip(), str(result.get("参考采集时间", "")).strip())
    return index.get(key, {})


def comparability(a: dict, b: dict) -> tuple[str, str]:
    """只看「口径」：价格类型必须一致。备注/来源不同属于渠道差异，是信息不是障碍。"""
    type_a = a.get("价格类型", "").strip()
    type_b = b.get("价格类型", "").strip()
    if type_a and type_b and type_a != type_b:
        return DIFFERENT, "价格类型不同：{} vs {}（到手价和标价不能直接比）".format(type_a, type_b)
    if not type_a or not type_b:
        return UNKNOWN, "有一条没填价格类型，无法确认是到手价还是标价"
    return CONFIRMED, "价格类型一致"


def condition_note(a: dict, b: dict) -> str:
    """备注、来源的差异要展示给人看，但不作为排除理由。"""
    bits = []
    for field in ("备注", "数据来源"):
        left = a.get(field, "").strip()
        right = b.get(field, "").strip()
        if left and right and left != right:
            bits.append("{}：{} / {}".format(field, left, right))
        elif not left or not right:
            bits.append("{}未填".format(field))
    return "；".join(bits)


def pair_key(result: dict) -> tuple[str, str]:
    a = str(result.get("商品编号", "")).strip()
    b = str(result.get("参考商品编号", "")).strip()
    return tuple(sorted((a, b)))  # type: ignore[return-value]


def orient(result: dict, my_id: str) -> dict:
    """把方向摆正：涉及我的商品时，「本商品」必须是我。"""
    if not my_id:
        return result
    mine = str(result.get("商品编号", "")).strip()
    other = str(result.get("参考商品编号", "")).strip()
    if mine == my_id or other != my_id:
        return result
    # 反向：交换两侧，比例要按新分母重算，不能取负
    price = float(result.get("参考价格", 0) or 0)
    ref = float(result.get("本商品价格", 0) or 0)
    ratio = round((price - ref) / ref * 100, 2) if ref else 0.0
    if price == ref:
        status = "竞品价格相同"
    elif price < ref:
        status = "本商品比参考竞品便宜 {:,.0f} 元".format(ref - price)
    else:
        status = "本商品比参考竞品贵 {:,.0f} 元".format(price - ref)
    flipped = dict(result)
    flipped.update(
        {
            "商品编号": result.get("参考商品编号", ""),
            "商品标题": result.get("参考商品标题", ""),
            "参考商品编号": result.get("商品编号", ""),
            "参考商品标题": result.get("商品标题", ""),
            "本商品价格": result.get("参考价格", ""),
            "参考价格": result.get("本商品价格", ""),
            "价格差额(本商品-参考)": "{:+.2f}".format(price - ref),
            "差价比例(%)": "{:+.2f}".format(ratio),
            "比较结果": status,
            "本次采集时间": result.get("参考采集时间", ""),
            "参考采集时间": result.get("本次采集时间", ""),
        }
    )
    return flipped


def batch_time(records: list[dict]) -> datetime | None:
    times = [t for t in (parse_dt(r.get("采集时间", "")) for r in records) if t]
    return max(times) if times else None


def gate(results: list[dict], records: list[dict], options: Options, batch_keys: set | None = None) -> dict:
    """唯一入口：所有下游（我的位置卡、待办、摘要、AI）都用这里筛过的结果。

    身份分三个字段，别再混成一个「本轮新增」：
      本批包含     —— 这条比较的「新」那一侧，是本次上传的文件里的记录
      首次入库     —— 这个商品编号在全部历史里第一次出现
      关系首次产生 —— 这一对（我 vs 竞品）在全部历史里第一次被比较
    """
    index = index_records(records)
    basis = batch_time(records)

    # 预扫：每个编号最早出现的时刻、每一对比较最早出现的时刻
    first_seen: dict[str, datetime] = {}
    pair_first: dict[tuple[str, str], datetime] = {}
    for record in records:
        moment = parse_dt(record.get("采集时间", ""))
        pid = str(record.get("商品编号", "")).strip()
        if moment and pid and (pid not in first_seen or moment < first_seen[pid]):
            first_seen[pid] = moment
    for result in results:
        if result.get("比较类型") != HORIZONTAL:
            continue
        pair = tuple(sorted((str(result.get("商品编号", "")).strip(), str(result.get("参考商品编号", "")).strip())))
        points = [t for t in (parse_dt(result.get("本次采集时间", "")), parse_dt(result.get("参考采集时间", ""))) if t]
        if not points:
            continue
        earliest = min(points)
        if pair not in pair_first or earliest < pair_first[pair]:
            pair_first[pair] = earliest

    decisions: list[dict] = []
    excluded: list[dict] = []
    seen_pairs: set[tuple[str, str]] = set()

    for raw in results:
        kind = raw.get("比较类型")
        row = dict(raw)

        if kind == HORIZONTAL:
            key = pair_key(row)
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            row = orient(row, options.my_id)

        a = _record_of(row, "self", index)
        b = _record_of(row, "other", index)
        # 0) 上游自己已经判定「跳过」的比较（型号/规格不一致），不能再标成可用
        if "跳过" in str(row.get("比较结果", "")):
            row["可比性"] = DIFFERENT
            row["可比性说明"] = row.get("比较结果", "")
            row["条件说明"] = condition_note(a, b)
            row["时间差(小时)"] = "—"
            row["本轮新增"] = False
            row["本批包含"] = _in_batch(row, batch_keys)
            row["首次入库"] = False
            row["关系首次产生"] = False
            row["资格"] = EXCLUDED
            row["排除原因"] = str(row.get("比较结果", "")) or "上游判定不可比"
            excluded.append(row)
            continue

        status, reason = comparability(a, b)
        row["可比性"] = status
        row["可比性说明"] = reason
        row["条件说明"] = condition_note(a, b)

        t_self = parse_dt(row.get("本次采集时间", ""))
        t_other = parse_dt(row.get("参考采集时间", ""))
        gap = abs((t_self - t_other).total_seconds()) / 3600 if t_self and t_other else None
        row["时间差(小时)"] = "—" if gap is None else "{:.1f}".format(gap)
        row["本轮新增"] = _in_batch(row, batch_keys)
        row["本批包含"] = row["本轮新增"]
        pid_self = str(row.get("商品编号", "")).strip()
        pid_other = str(row.get("参考商品编号", "")).strip()
        # 任一侧是某个编号的第一次出现，这条比较就算「涉及首次入库」
        row["首次入库"] = bool(
            (t_self and pid_self and first_seen.get(pid_self) == t_self)
            or (t_other and pid_other and first_seen.get(pid_other) == t_other)
        )
        pair = tuple(sorted((str(row.get("商品编号", "")).strip(), str(row.get("参考商品编号", "")).strip())))
        row["关系首次产生"] = bool(
            pair in pair_first and t_self and t_other and pair_first[pair] == min(t_self, t_other)
        )

        # 1) 两条记录之间跨太久
        if gap is not None and gap > options.window_hours:
            row["资格"] = EXCLUDED
            row["排除原因"] = "两次采集相隔 {:.1f} 小时，超过 {:.0f} 小时窗口".format(gap, options.window_hours)
            excluded.append(row)
            continue

        # 2) 数据本身过期（相对本批最新的采集时间）
        if basis and t_self and (basis - t_self).total_seconds() / 3600 > options.window_hours:
            row["资格"] = EXCLUDED
            row["排除原因"] = "该记录比本批最新数据早 {:.1f} 小时，已过期".format(
                (basis - t_self).total_seconds() / 3600
            )
            excluded.append(row)
            continue

        # 3) 促销/口径不一致
        if status == DIFFERENT:
            row["资格"] = EXCLUDED
            row["排除原因"] = reason
            excluded.append(row)
            continue

        row["资格"] = REFERENCE if status == UNKNOWN else ELIGIBLE
        row["排除原因"] = "—" if status == CONFIRMED else reason
        decisions.append(row)

    return {
        "basis": basis.strftime("%Y-%m-%d %H:%M") if basis else "—",
        "decisions": decisions,
        "excluded": excluded,
        "stats": {
            "总比较条数": len(results),
            "可作为依据": sum(1 for r in decisions if r["资格"] == ELIGIBLE),
            "仅供参考": sum(1 for r in decisions if r["资格"] == REFERENCE),
            "被排除": len(excluded),
        },
    }


def _in_batch(row: dict, batch_keys: set | None) -> bool:
    """这条比较的「新」那一侧，是不是本次上传的文件里的记录。"""
    if batch_keys is None:
        return True
    newer = (str(row.get("商品编号", "")).strip(), str(row.get("本次采集时间", "")).strip())
    return newer in batch_keys


def my_position(decisions: list[dict], my_id: str) -> dict | None:
    """我永远在左边（orient 保证），所以"我的价"取本商品，"竞品价"取参考价。"""
    if not my_id:
        return None
    mine = [r for r in decisions if str(r.get("商品编号", "")) == my_id]
    if not mine:
        return None

    my_price = None
    # 只认同类型的比较：历史行是「我 vs 昨天的我」，拿它当竞品会得出反向结论。
    rivals = [
        r
        for r in mine
        if r["资格"] == ELIGIBLE and r.get("比较类型") == "竞品横向比价"
    ]
    if not rivals:
        fallback = next((float(r.get("本商品价格", 0) or 0) for r in mine if r.get("比较类型") == "竞品横向比价"), None)
        return {
            "我的价": fallback if fallback is not None else float(mine[0].get("本商品价格", 0) or 0),
            "最低可比竞品价": None,
            "差额": None,
            "差价比例": None,
            "候选数": 0,
        }

    best = min(rivals, key=lambda r: float(r.get("参考价格", 0) or 0))
    rival_price = float(best.get("参考价格", 0) or 0)
    # 我的价必须取自同一条比较行：用 mine[0] 会拿到更早那次采价的价，结论直接反了。
    my_price = float(best.get("本商品价格", 0) or 0)
    gap = my_price - rival_price
    ratio = gap / rival_price * 100 if rival_price else 0.0
    return {
        "我的价": my_price,
        "最低可比竞品价": rival_price,
        "差额": gap,
        "差价比例": ratio,
        "候选数": len(rivals),
        "竞品编号": best.get("参考商品编号", ""),
        "条件说明": best.get("条件说明", ""),
        "采集时间": best.get("本次采集时间", ""),
    }


def todo_items(decisions: list[dict], my_id: str) -> list[dict]:
    """今天真正要处理的：本轮新增且达到阈值的降价 + 我明显偏离可比竞品。"""
    items = []
    for row in decisions:
        if row["资格"] != ELIGIBLE or not row.get("本轮新增", True):
            continue
        if row.get("比较结果") == "触发降价提醒":
            items.append(
                {
                    "类型": "降价",
                    "对象": row.get("商品标题") or row.get("商品编号"),
                    "事实": "从 {} 降到 {}（{}%）".format(
                        row.get("参考价格"), row.get("本商品价格"), row.get("差价比例(%)")
                    ),
                    "依据": _basis_text(row),
                }
            )
    return items


def _basis_text(row: dict) -> str:
    """把「为什么这条值得今天处理」说清楚，用身份三字段而不是含糊的『本轮新增』。"""
    bits = []
    if row.get("首次入库"):
        bits.append("该商品首次入库")
    if row.get("关系首次产生"):
        bits.append("这一对首次比价")
    if row.get("本批包含"):
        bits.append("数据来自本次上传")
    bits.append("型号/规格/价格类型一致")
    gap = row.get("时间差(小时)")
    if gap not in (None, "", "—"):
        bits.append("相隔 {} 小时".format(gap))
    return "，".join(bits)


def cost_at(economics: dict, my_id: str, at: str) -> dict:
    """取「在 at 这个时点有效」的成本：≤ at 的最近一条，而不是文件里第一条。

    只上传竞品、不填自己成本时返回 {}，让上层明确说"不知道成本"。
    """
    if not economics or not my_id:
        return {}
    at = str(at or "").strip()
    candidates = [
        (key[1], value)
        for key, value in economics.items()
        if key[0] == my_id and value.get("成本价")
    ]
    if not candidates:
        return {}
    if at:
        valid = [item for item in candidates if item[0] <= at]
        if valid:
            return max(valid, key=lambda item: item[0])[1]
        return {}
    return max(candidates, key=lambda item: item[0])[1]


def decision_card(gate_result: dict, my_id: str, economics: dict | None = None, min_profit: float = 0.0) -> dict:
    """跟价决策卡：由程序算「跟不跟、建议价、底价、跟了每台还剩多少」。

    AI 只负责解释这张卡，不负责定价——这是它一直"不专业"的根因。
    """
    pos = my_position(gate_result.get("decisions") or [], my_id)
    card = {
        "可判定": False,
        "结论": "不能判定",
        "原因": "",
        "我的价": None,
        "竞品价": None,
        "成本": None,
        "底价": None,
        "建议价": None,
        "当前每台": None,
        "跟价后每台": None,
        "当前毛利率": None,
        "跟价后毛利率": None,
    }
    if not my_id:
        card["原因"] = "还没填「我经营的商品编号」。"
        return card
    if not pos or not pos.get("我的价"):
        card["原因"] = "本次没有可作为依据的可比竞品。"
        return card
    card["我的价"] = pos["我的价"]
    card["竞品价"] = pos.get("最低可比竞品价")
    info = cost_at(economics or {}, my_id, pos.get("采集时间", ""))
    cost = info.get("成本价")
    if not cost:
        card["原因"] = "没有成本价，算不出底价，也无法判断该不该跟。"
        return card
    floor = float(cost) + float(min_profit or 0)
    card.update({"可判定": True, "成本": float(cost), "底价": floor})
    now = pos["我的价"]
    card["当前每台"] = now - cost
    card["当前毛利率"] = (now - cost) / now * 100 if now else None
    rival = card["竞品价"]
    if rival is None:
        card["原因"] = "没有可比竞品价。"
        return card
    if rival >= floor:
        card["结论"] = "跟"
        card["建议价"] = rival
        card["跟价后每台"] = rival - cost
        card["跟价后毛利率"] = (rival - cost) / rival * 100 if rival else None
        card["原因"] = "跟到竞品价仍高于底价（成本 {} + 最低每台利润 {:,.0f}）。".format(
            "{:,.0f}".format(cost), float(min_profit or 0)
        )
    else:
        card["结论"] = "不跟"
        card["建议价"] = floor
        card["跟价后每台"] = floor - cost
        card["跟价后毛利率"] = (floor - cost) / floor * 100 if floor else None
        card["原因"] = "跟到竞品价会低于底价，最多只能降到 {:,.0f} 元。".format(floor)
    return card


def describe(gate_result: dict, my_id: str, economics: dict | None = None) -> str:
    """给 AI 的一段事实说明：只用可决策的数据，明确哪些被排除。"""
    stats = gate_result["stats"]
    lines = [
        "数据截至时间：{}（本批最新一次采价）".format(gate_result["basis"]),
        "可作为依据的比价 {} 条，仅供参考 {} 条，被排除 {} 条。".format(
            stats["可作为依据"], stats["仅供参考"], stats["被排除"]
        ),
    ]
    if my_id:
        pos = my_position(gate_result["decisions"], my_id)
        if pos and pos.get("最低可比竞品价") is not None:
            lines.append(
                "我经营的商品 {}：我的价 {} 元，最低可比竞品 {} 元（编号 {}），我{} {:.2f} 元（{:+.2f}%，以竞品价为分母）。".format(
                    my_id,
                    "{:.2f}".format(pos["我的价"]),
                    "{:.2f}".format(pos["最低可比竞品价"]),
                    pos.get("竞品编号", ""),
                    "贵" if pos["差额"] > 0 else "便宜",
                    abs(pos["差额"]),
                    pos["差价比例"],
                )
            )
        elif pos:
            lines.append("我经营的商品 {}：本次没有可作为依据的可比竞品。".format(my_id))

        # 成本与库存：有就给具体价位，没有就明确说「只能给方向」
        info = cost_at(economics or {}, my_id, pos.get("采集时间", "")) if pos else {}
        cost = (info or {}).get("成本价")
        stock = (info or {}).get("库存")
        if pos and pos.get("我的价"):
            if cost:
                margin = (pos["我的价"] - cost) / pos["我的价"] * 100
                lines.append(
                    "我的成本 {} 元，按当前价 {} 元算毛利 {:.1f}%（每台 {} 元）。".format(
                        "{:.2f}".format(cost), "{:.2f}".format(pos["我的价"]), margin,
                        "{:.2f}".format(pos["我的价"] - cost),
                    )
                )
                rival = pos.get("最低可比竞品价")
                if rival:
                    drop = pos["我的价"] - rival
                    floor_margin = (rival - cost) / rival * 100 if rival else 0.0
                    lines.append(
                        "如果跟到竞品价 {} 元（降 {:.2f} 元），毛利会变成 {:.1f}%；低于成本就不要再跟。".format(
                            "{:.2f}".format(rival), drop, floor_margin
                        )
                    )
                if stock is not None:
                    lines.append("我的库存 {} 台。".format(stock))
                card = decision_card(gate_result, my_id, economics)
                if card.get("可判定"):
                    lines.append(
                        "程序算出的跟价结论：{}。建议价 {} 元，底价 {} 元；跟价后每台毛利 {} 元（{}），"
                        "比现在每台少 {} 元。这个结论由代码算，你只负责解释它、不要自己另定一个价。".format(
                            card["结论"],
                            "{:.2f}".format(card["建议价"]),
                            "{:.2f}".format(card["底价"]),
                            "{:.2f}".format(card["跟价后每台"]),
                            "{:.1f}%".format(card["跟价后毛利率"]),
                            "{:.2f}".format(card["当前每台"] - card["跟价后每台"]),
                        )
                    )
            else:
                lines.append("我这次没有提供成本价和库存，所以只能给方向性建议，给不出具体降到多少、能撑几天。")
    if gate_result["excluded"]:
        reasons = {}
        for row in gate_result["excluded"]:
            reasons.setdefault(row.get("排除原因", "未知"), 0)
            reasons[row["排除原因"]] += 1
        top = "；".join("{}（{} 条）".format(k, v) for k, v in list(reasons.items())[:3])
        lines.append("被排除的主要原因是：{}。这些数据不能作为调价依据。".format(top))
    return "\n".join(lines)
