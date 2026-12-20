"""Shared, evidence-preserving tables for Markdown, HTML and Word."""
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP


@dataclass
class Table:
    key: str
    title: str
    headers: tuple
    widths: tuple
    rows: list
    note: str = ""


@dataclass
class Row:
    cells: tuple
    refs: list
    detail: str = ""
    amounts: tuple = ()
    flag: str = ""


BALANCES = {"总资产", "资产总计", "资产总额", "归属于上市公司股东的净资产", "净资产",
            "归母净资产", "负债合计", "负债总额", "短期借款", "长期借款", "应付债券",
            "流动资产合计", "流动负债合计", "货币资金", "受限货币资金", "有息债务合计",
            "应收账款", "应付账款", "存货", "合同资产", "一年内到期的非流动负债"}
SCALE = {"元": 1, "千元": 1000, "万元": 10000, "百万元": 1000000, "亿元": 100000000}
TAGS = ("审计披露", "债务逾期", "司法程序", "监管措施", "立案调查", "行政处罚",
        "股票交易", "评级变动", "经营限制", "停工停产", "资金冻结", "欠税欠薪",
        "履约变更", "后续进展")


def period(m):
    """Return comparable periods only. A quarterly flow is never a year-end balance."""
    p = m["period"]
    balance = m.get("kind") == "balance" or ("kind" not in m and m["item"] in BALANCES)
    if m.get("kind") == "other" or m["unit"] not in SCALE:
        return
    if balance and re.fullmatch(r"\d{4}-\d\d-\d\d", p):
        return ("时点", date.fromisoformat(p).isoformat())
    match = re.fullmatch(r"(\d{4})(FY|Q[1-4]|H[12]|YTD(?:[1-9]|1[0-2])|M(?:0[1-9]|1[0-2]))", p)
    if not match:
        return
    year, span = match.groups()
    if balance:
        month = {"FY": 12, "H1": 6, "H2": 12, "Q1": 3, "Q2": 6, "Q3": 9, "Q4": 12}.get(span)
        if not month:
            return
        return ("时点", f'{year}-{month:02}-{31 if month in (3,12) else 30}')
    return (span, year)


def display_period(span, when):
    if span == "时点":
        return when
    suffix = {"FY": "全年", "H1": "上半年", "H2": "下半年"}.get(span)
    if span.startswith("YTD"):
        suffix = "1–" + span[3:] + "月"
    elif span.startswith("M"):
        suffix = span[1:] + "月"
    elif span.startswith("Q"):
        suffix = "第" + span[1] + "季度"
    return when + "年" + suffix


def number(x, signed=False):
    if not x:
        return "0"
    rounded = x.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    if not rounded:
        return "−0.01 至 0 之间" if x < 0 else "0 至 0.01 之间"
    return ("+" if signed and x > 0 else "") + f"{rounded:,.2f}"


def prior_period(span, latest, times):
    year = str(int(latest[:4]) - 1)
    if span != "时点":
        return year
    year_end = year + "-12-31"
    return year_end if year_end in times else year + latest[4:]


def financial_gaps(data):
    """Prompt for missing core comparisons, never assume they were disclosed."""
    groups = defaultdict(lambda: defaultdict(set))
    for m in data["metrics"]:
        key = period(m)
        if key and m["entity"] == data["request"]["target"]:
            span, when = key
            group = (m["scope"], m["basis"], m["currency"], span)
            groups[group][m["item"]].add(when)
    for (scope, _, currency, span), items in groups.items():
        if span == "时点":
            core = {"资产总计": r"资产总计|资产总额|总资产", "负债合计": r"负债合计|负债总额|总负债",
                    "货币资金": "货币资金", "应收账款": "应收账款"}
        elif span in ("FY", "H1", "Q1", "YTD9"):
            core = {"营业收入": "营业收入|营业总收入", "归母净利润": "归母净利润|归属于(?:上市公司|母公司)股东的?净利润",
                    "经营净现金流": "经营活动.*现金流量净额|经营净现金流"}
        else:
            continue
        latest = max(t for times in items.values() for t in times)
        missing = [label for label, pattern in core.items()
                   if not any(re.fullmatch(pattern, item) and latest in times
                              and prior_period(span, latest, times) in times for item, times in items.items())]
        if missing:
            yield f"{scope} {currency} {display_period(span, latest)} 未配齐" + "、".join(missing)


def comparisons(data):
    series = defaultdict(lambda: defaultdict(list))
    for item in data["metrics"]:
        key = period(item)
        if key:
            scope = tuple(item[k] for k in ("entity", "scope", "basis", "currency", "item"))
            series[scope + (key[0],)][key[1]].append(item)
    pairs = defaultdict(list)
    for (entity, scope, basis, currency, item, span), times in series.items():
        for latest in sorted(times, reverse=True):
            prior = prior_period(span, latest, times)
            if len(times[latest]) != 1 or len(times.get(prior, [])) != 1:
                continue
            a, b = times[latest][0], times[prior][0]
            x, y = (Decimal(m["value"]) * SCALE[m["unit"]] for m in (a, b))
            unit = "亿元" if max(abs(x), abs(y)) >= 100000000 else (
                "万元" if max(abs(x), abs(y)) >= 10000 else "元")
            size = SCALE[unit]
            delta = x - y
            pct = "—"
            if y > 0 and x >= 0 and y / size >= Decimal(".01"):
                pct = number(delta * 100 / y, True) + "%"
            refs = list(dict.fromkeys(b["refs"] + a["refs"]))
            label = (entity, scope, basis, currency, span, prior, latest)
            cells = (item + "（" + unit + "）", number(y / size), number(x / size),
                     number(delta / size, True), pct)
            detail = f'{b["id"]} → {a["id"]}'
            pairs[label].append(Row(cells, refs, detail, (y, x)))
    tables = []
    for i, (label, rows) in enumerate(sorted(pairs.items(), key=lambda p: p[0][-1], reverse=True)):
        entity, scope, basis, currency, span, before, after = label
        start, end = display_period(span, before), display_period(span, after)
        kind = "期末对照" if span == "时点" else "同期对照"
        note = f"{entity}　{scope}　{basis}　{currency}"
        tables.append(Table(f"compare-{i}", f"{kind}　{start} → {end}",
                            ("指标", start, end, "增减额", "变动率", "依据"),
                            (26, 15, 15, 15, 15, 14), rows, note))
    return tables


def tables(data, routes, metrics):
    req = data["request"]
    start = max(date.fromisoformat(req["start"]), date.fromisoformat(req["as_of"]) - timedelta(days=89))
    focus, recent, identity, events = [], [], [], defaultdict(list)
    for f in data["facts"]:
        path = f["route"]
        if f.get("flag"):
            focus.append(Row((f["date"], f["flag"], f["brief"]), f["refs"], f["id"], flag=f["flag"]))
        if f.get("date", "") >= start.isoformat():
            summary = f.get("brief") or f["text"]
            if f["entity"] != req["target"]:
                summary = f["entity"] + "　" + summary
            recent.append(Row((f["date"], routes[path][0], summary), f["refs"], f["id"]))
        if path == "ID":
            identity.append(Row((f.get("label", "登记信息"), f["text"]), f["refs"],
                                f["id"] + "　" + f["position"]))
        else:
            label = f.get("event") or f.get("label") or f["role"]
            note = [f["id"], f.get("scope"), f["position"]]
            if f["entity"] != data["request"]["target"]:
                label = f["entity"] + "　" + label
            if label != f["role"]:
                note.insert(1, f["role"])
            events[path].append(Row((f.get("date", "未注明"), label, f["text"]), f["refs"],
                                    "　".join(filter(None, note)), flag=f.get("flag", "")))
    result = []
    if focus:
        focus.sort(key=lambda r: r.cells[0], reverse=True)
        result.append(Table("focus", "重点披露与后续进展", ("日期", "事项", "原文所述事实", "依据"),
                            (17, 16, 53, 14), focus, "按披露或发生日期列示。具体范围与后续进展见对应原件。"))
    if recent:
        recent.sort(key=lambda r: r.cells[0], reverse=True)
        result.append(Table("recent", "近90天经营动态", ("日期", "主题", "事项", "依据"),
                            (17, 22, 47, 14), recent, f'按已核实的事项日期列示，范围为 {start} 至 {req["as_of"]}。'))
    if identity:
        result.append(Table("identity", "主体信息", ("项目", "登记与披露内容", "依据"),
                            (20, 65, 15), identity))
    if "WEB" not in events and any(p["id"] == "WEB" for p in data["plan"]):
        # Unconfirmed domains and access failures stay in the source lists.
        note = next((p["skip"] for p in data["plan"] if p["id"] == "WEB" and p.get("skip")),
                    "未登记可核实的企业官网事实，详见来源及查询限制。")
        result.append(Table("website", "企业官网", ("核验范围", "依据"), (83, 17), [Row((note,), [])]))
    for k in routes:
        if k not in events:
            continue
        rows = events[k]
        rows.sort(key=lambda r: "" if r.cells[0] == "未注明" else r.cells[0], reverse=True)
        result.append(Table("topic-" + k, routes[k][0], ("日期", "事项", "公开记录", "依据"),
                            (17, 22, 47, 14), rows))
    result.extend(comparisons(data))
    if metrics:
        raw = []
        for m, line in zip(data["metrics"], metrics):
            title = m["item"] + "　" + m["scope"]
            if m["entity"] != data["request"]["target"]:
                title = m["entity"] + "　" + title
            raw.append(Row((m["id"], m["period"], title, line[1]), line[3], line[2]))
        result.append(Table("values", "财务原值", ("编号", "期间", "项目与范围", "原值", "依据"),
                            (10, 17, 31, 28, 14), raw))
        calc = [Row((line[0], line[1], line[2]), line[3]) for line in metrics[len(raw):]]
        if calc:
            result.append(Table("calcs", "计算明细", ("指标与范围", "结果", "算式", "依据"),
                                (43, 20, 23, 14), calc))
    return result
