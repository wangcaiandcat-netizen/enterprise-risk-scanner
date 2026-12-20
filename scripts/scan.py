"""WorkBuddy search planner and offline evidence compiler. Standard library only."""
import argparse
import calendar
import ipaddress
import json
import re
from collections import Counter
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, getcontext
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from documents import check_pdf
from layout import TAGS, financial_gaps, tables
from render import write_reports

getcontext().prec = 60
ROUTES = {
    "ID": ("法人身份", "统一社会信用代码 登记信息"),
    "WEB": ("企业官网", "公司简介 经营动态 官网"),
    "GROUP": ("集团网站", "集团 成员企业 控股股东"),
    "STOCK": ("股票披露", "年度报告 股票代码 巨潮资讯"),
    "BOND": ("交易所债券", "公司债券 年度报告 受托管理"),
    "IB": ("银行间债券", "中国货币网 上海清算所 中期票据 募集说明书"),
    "RELATED": ("关联披露", "子公司 担保 关联交易 年报"),
    "D1": ("存续与治理", "经营异常 变更 移出 注销"),
    "D2": ("经营与交付", "投产 停工 复工 项目验收"),
    "D3": ("支付与偿债", "欠税 清偿 展期 兑付"),
    "D4": ("司法程序", "法院 诉讼 仲裁 执行 重整 终结"),
    "D5": ("用工事项", "人社 劳动保障 工资 支付"),
    "D6": ("监管与许可", "行政检查 处罚 许可 审批 整改"),
    "D7": ("客户与供应商", "采购 履约 解除合同 验收"),
    "D8": ("关联事项", "股权 担保 关联方 解除"),
}
SUCCESS = {"hit": "原文已读", "empty": "查询完成，范围内未命中",
           "index": "仅目录可读", "partial": "部分原文可读"}
FAILED = {"blocked": "访问受限", "error": "读取失败", "snippet": "仅搜索结果",
          "scope": "仅保留出处", "mismatch": "归属未核实或内容已变化"}
NOTICE = "互联网公开信息收集整理，仅供参考，不构成风险评价和投资建议。"
JUDGMENT = re.compile(r"天眼评分|高风险|低风险|中风险|风险(较高|较低|可控|等级|评分|偏高|偏低)|"
                       r"无风险|无任何风险|经营(稳健|良好|正常)|资信良好|值得信赖|"
                       r"建议(谨慎|合作|授信|投资|买入|卖出|关注|停止)|不建议|"
                       r"违约概率|综合评价|谨慎合作|投资建议|偿债能力(强|弱)|"
                       r"资金链(紧张|断裂)|风险很[高低]|未见显著异常|安全可靠")
UNITS = {"元": 1, "千元": 1000, "万元": 10000, "百万元": 1000000, "亿元": 100000000}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fields(row, required, optional=""):
    require(isinstance(row, dict), "记录须为对象")
    extra = set(row) - set((required + " " + optional).split())
    require(not extra, "不支持的字段 " + ", ".join(sorted(extra)))
    for key in required.split():
        require(key in row and row[key] not in (None, "", []), "请填写 " + key)
    for key, value in row.items():
        if key in ("routes", "refs", "inputs", "paths"):
            require(isinstance(value, list) and all(isinstance(s, str) for s in value),
                    key + " 应为字符串数组")
            require(len(set(value)) == len(value), key + " 不能重复")
        elif key == "demo":
            require(type(value) is bool, "demo 应为布尔值")
        else:
            require(isinstance(value, str) and value.strip() and
                    not re.search(r"[\x00-\x1f\u202a-\u202e\u2066-\u2069]", value),
                    key + " 应为单行非空文本")


def day(s):
    require(re.fullmatch(r"\d{4}-\d\d-\d\d", s), "日期应为 YYYY-MM-DD")
    return date.fromisoformat(s)


def public_url(url, demo):
    u = urlsplit(url)
    host = (u.hostname or "").lower().rstrip(".")
    require(u.scheme in ("http", "https") and u.username is None and "." in host
            and not re.search(r'[\s\\<>"' + "'" + r']', url)
            and not host.endswith((".local", ".localhost", ".internal", ".lan")),
            "请提供公开 http(s) 页面地址")
    require(host.endswith(".invalid") == demo, "示例与公开地址不可混用")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        require(not re.fullmatch(r"[0-9.]+", host), "不支持该地址")
    else:
        require(addr.is_global, "不允许内网地址")
    require(not re.search(r"(?i)(?:^|&)(token|access_token|api_key|password|signature|sessionid)=",
                          u.query), "不能保存凭据链接")


def years_before(end, years):
    year = end.year - years
    return end.replace(year=year, day=min(end.day, calendar.monthrange(year, end.month)[1]))


def plan(req):
    fields(req, "target", "mode as_of start focus paths demo")
    end = day(req.get("as_of", date.today().isoformat()))
    require(end <= date.today(), "截止日不能晚于今天")
    if "start" in req:
        require(day(req["start"]) <= end, "时间窗口错误")
    prev = years_before(end, 1)
    mode = req.get("mode", "标准")
    require(mode in ("快查", "标准", "专项"), "不支持的模式")
    if mode == "专项":
        require(req.get("paths") and req.get("focus"), "专项请指定 focus 和 paths")
    topics = req.get("paths", ["D1", "D3", "D4"])
    if mode == "快查":
        require(len(topics) == 3 and all(k.startswith("D") for k in topics), "快查选三个主题")
    keys = list(ROUTES) if mode == "标准" else (
        ["ID", "WEB", "STOCK", "BOND", "IB"] + topics if mode == "快查" else ["ID"] + topics)
    require(set(keys) <= ROUTES.keys(), "路径编号不正确")
    entries = [{"id": k, "query": '"%s" %s' % (req["target"], ROUTES[k][1])}
               for k in dict.fromkeys(keys)]
    return {"request": dict(req, as_of=end.isoformat(), mode=mode,
                            start=req.get("start", prev.isoformat())),
            "plan": entries, "sources": [], "facts": [], "metrics": [], "series": [], "calculations": []}


def identifier(row, used):
    key = row["id"]
    require(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,23}", key) and key not in used,
            "编号重复或格式错误 " + key)
    used.add(key)
    return key


def save(path, **batch):
    """Save one batch in the existing ledger. Use one writer after parallel reads."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    sources = {s["id"]: s for s in data["sources"]}
    for name, rows in batch.items():
        require(name in ("sources", "facts", "metrics", "series", "calculations")
                and isinstance(rows, list), "按底稿数组保存本批记录")
        for row in rows:
            if name == "sources":
                if row.get("url"):
                    public_url(row["url"], data["request"].get("demo", False))
                old = sources.get(row["id"])
                if old:
                    require(old["status"] in ("index", "partial") and
                            all(k not in old or row.get(k, old[k]) == old[k] for k in ("url", "channel", "file")),
                            row["id"] + " 请保留原记录，其他地址或渠道另用编号")
                    old.update(row)
                    continue
                sources[row["id"]] = row
            data[name].append(row)
    used = set()
    for group in (data["sources"], data["facts"], expand_series(data), data["calculations"]):
        for row in group:
            identifier(row, used)
    tmp = NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    staging = Path(tmp.name)
    try:
        with tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2)
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def metric_lines(data, cite, used):
    values, lines = {}, []
    for m in data["metrics"]:
        fields(m, "id entity scope item period basis currency unit value position refs", "note kind")
        require(m.get("kind", "flow") in ("flow", "balance", "other"), "kind 只能为 flow、balance 或 other")
        key = identifier(m, used)
        require(re.fullmatch(r"-?\d{1,20}(?:\.\d{1,10})?", m["value"]), key + " 数值格式错误")
        value, unit = Decimal(m["value"]), m["unit"]
        values[key] = (m, value)
        normalized = ""
        if unit in UNITS and unit != "亿元":
            normalized = "（折合 " + fmt(value * UNITS[unit] / 10**8, 8) + " 亿元）"
        lines.append((key + "  " + "  ".join(m[k] for k in ("entity", "scope", "period", "item")),
                      m["currency"] + " " + m["value"] + unit + normalized,
                      "  ".join(filter(None, [m["basis"], m["position"], m.get("note")])),
                      cite(m, True)))
    for calc in data["calculations"]:
        fields(calc, "id op inputs")
        key = identifier(calc, used)
        ids = calc["inputs"]
        op = calc["op"]
        require(len(ids) == 2 and all(i in values for i in ids), key + " 需要两项原表数据")
        (a, x), (b, y) = (values[i] for i in ids)
        period = op in ("同比", "差额")
        same = ["entity", "scope", "basis", "unit", "currency"]
        require(all(a[k] == b[k] for k in same), key + " 主体或口径不一致")
        require(op in ("同比", "差额", "一年内到期占比", "资产负债率", "扣除受限资金", "分档合计"),
                key + " 不支持的公式")
        require(a["unit"] in UNITS, key + " 只计算同单位金额")
        if period:
            require(a["item"] == b["item"] and a["period"] != b["period"], key + " 科目或期间不符")
        else:
            require(a["period"] == b["period"] and a["item"] != b["item"] and min(x, y) >= 0,
                    key + " 期间或分项不符")
        if op == "同比":
            require(y > 0 and x >= 0 and comparable(a["period"], b["period"]), key + " 需同期间正基数")
            val, formula = fmt((x / y - 1) * 100) + "%", "(A ÷ B − 1) × 100%"
        elif op == "资产负债率":
            require(a["item"] in ("负债合计", "负债总额", "总负债") and b["item"] in
                    ("资产总计", "资产总额", "总资产") and y > 0
                    and all(m.get("kind") == "balance" for m in (a, b)), key + " 请用同口径负债和资产期末合计")
            val, formula = fmt(x / y * 100) + "%", "A ÷ B × 100%"
        elif op == "一年内到期占比":
            require(0 <= x <= y and y > 0, key + " 期限或分母错误")
            val, formula = fmt(x / y * 100) + "%", "A ÷ B × 100%"
        elif op == "分档合计":
            val, formula = fmt(x + y, 10) + a["unit"], "A + B"
        else:
            require(period or x >= y, key + " 受限金额超过总额")
            val, formula = fmt(x - y, 10) + a["unit"], "A − B"
        formula = re.sub("[AB]", lambda t: ids[0 if t[0] == "A" else 1], formula)
        refs = list(dict.fromkeys(a["refs"] + b["refs"]))
        label = a["item"] if period or op == "一年内到期占比" else a["item"] + "、" + b["item"]
        lines.append(("  ".join((key, a["entity"], a["scope"], a["period"], label, op)),
                      val, formula, refs))
    return lines


def comparable(a, b):
    return bool(re.fullmatch(r"\d{4}(?:FY|H[12]|Q[1-4]|M(?:0[1-9]|1[0-2])|YTD(?:[1-9]|1[0-2]))", a)
                and a[4:] == b[4:] and b[:4].isdigit() and int(a[:4]) == int(b[:4]) + 1)


def fmt(val, places=2):
    rounded = val.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    return format(rounded, "f").rstrip("0").rstrip(".") if rounded else "0"


def check_catalog(folder, sources):
    """Compare with saved disclosure metadata only. Never guess or rewrite a URL."""
    paths = {}
    for file in folder.rglob("cninfo*.json"):
        if file.is_symlink() or not file.is_file():
            continue
        try:
            index = json.loads(file.read_text(encoding="utf-8-sig"))
        except ValueError:
            continue  # Failed downloads may be HTML or empty.
        entries = index.get("announcements") if isinstance(index, dict) else None
        if not isinstance(entries, list):
            continue
        for entry in entries:
            value = entry.get("adjunctUrl") if isinstance(entry, dict) else None
            if not isinstance(value, str):
                continue
            try:
                path = urlsplit(value).path.lstrip("/")
            except ValueError:
                continue
            if path.lower().endswith(".pdf"):
                paths.setdefault(path.rsplit("/", 1)[-1], set()).add(path)
    wrong = []
    for src in sources:
        if src["status"] not in SUCCESS:
            continue
        link = urlsplit(src["url"])
        if link.hostname == "static.cninfo.com.cn":
            expected = paths.get(link.path.rsplit("/", 1)[-1])
            if expected and link.path.lstrip("/") not in expected:
                wrong.append(src["id"])
    require(not wrong, "、".join(wrong) + " 附件路径与本地公告目录 adjunctUrl 不符，请核对下载原址，勿重拼")


def check_attachments(folder, sources):
    """Check the current scan directory only. Match by source ID or explicit relative path."""
    check_catalog(folder, sources)
    known, named = {}, {}
    for source in sources:
        known[source["id"]] = source
        if "file" in source:
            path = Path(source["file"])
            require(not path.is_absolute() and ".." not in path.parts and
                    (folder / path).resolve().is_relative_to(folder.resolve()) and
                    (folder / path).is_file(), source["id"] + " 请核对附件相对路径")
            named[path] = source
    missing = []
    for path in folder.rglob("*"):
        rel = path.relative_to(folder)
        if not path.is_file() or path.is_symlink():
            continue
        if path.suffix.lower() not in (".pdf", ".docx", ".doc", ".xlsx", ".xls", ".ofd", ".zip",
                                       ".html", ".htm", ".raw", ".txt", ".csv", ".rtf", ".xml",
                                       ".png", ".jpg", ".jpeg"):
            continue
        if path.name in ("report.docx", "report.html") and all(
                (path.parent / name).is_file() for name in ("report.md", "report.docx", "report.html")):
            continue
        source = named.get(rel) or known.get(path.stem)
        if not source:
            missing.append(str(rel))
        elif source["status"] in SUCCESS:
            require(path.stat().st_size, str(rel) + " 为空，不能登记成功")
            if path.suffix.lower() == ".pdf":
                check_pdf(path)
    require(not missing, "请给已下载附件补登记来源或 file 字段：" + "、".join(sorted(missing)))


def expand_series(data):
    values = list(data["metrics"])
    for group in data["series"]:
        require(isinstance(group, dict), "series 中每组须为对象")
        shared = {k: v for k, v in group.items() if k != "rows"}
        fields(shared, "entity scope basis currency unit position refs", "kind note")
        require(isinstance(group.get("rows"), list) and group["rows"], "series.rows 应为非空数组")
        for row in group["rows"]:
            fields(row, "id item period value", "kind note position")
            values.append({**shared, **row})
    return values


def review(data):
    """Hints for the investigator only. Missing data is never evidence of absence."""
    facts, sources = data["facts"], data["sources"]
    cited = {ref for row in facts + data["metrics"] for ref in row["refs"]}
    latest = {}
    for f in facts:
        if f.get("event") and f.get("date"):
            key = f["entity"], f["event"]
            latest[key] = max(latest.get(key, ""), f["date"])
    pending = [f["id"] for f in facts
               if re.search(r"尚需|尚待|待审议|拟提交|申请重整|尚未清偿|尚未开庭|拟于|将于", f["text"])
               and f.get("date", "") >= latest.get((f["entity"], f.get("event")), "")]
    later = [s["id"] for s in sources if s["id"] not in cited
             and s["status"] in ("index", "hit", "partial")
             and re.search(r"决议|进展|实施|裁定|清偿|兑付|摘牌|解除|终止|更正|批复|验收", s["title"])]
    if pending:
        print("复核这些事实截至调查日的后续进展", "、".join(pending))
    if later:
        print("以下材料未引用，请核对是否含后续结果", "、".join(later))
    if data["request"]["mode"] != "标准":
        return
    covered = {f["route"] for f in facts}
    covered.update(k for s in sources if s["status"] == "empty" for k in s["routes"])
    gaps = [ROUTES[p["id"]][0] for p in data["plan"] if p["id"] not in covered or p.get("skip")]
    if gaps:
        print("请回看未列事实或存在缺口的方向，能补则补", "、".join(gaps))
    if not any(m["entity"] == data["request"]["target"] for m in data["metrics"]) and any(
            s["status"] in ("index", "hit", "partial") and re.search(r"年度报告|季度报告|季报|年报|中期报告", s["title"])
            for s in sources):
        print("已登记定期报告，尚无本体财务原值。请核对披露主体，不能以集团数据代填。")
    for gap in financial_gaps(data):
        print("请回看原表与比较列，缺少可比数据时说明限制", gap)


def compile_record(data):
    req = data["request"]
    expected = plan(req)
    data = {"series": [], **data}
    require(set(data) == set(expected), "请保留计划文件的字段，不添加分析结论")
    for k in ("plan", "sources", "facts", "metrics", "series", "calculations"):
        require(isinstance(data[k], list), k + " 必须是数组")
    for k in ("as_of", "mode", "start"):
        require(k in req, "缺少 " + k)
    data["metrics"] = expand_series(data)
    end = day(req["as_of"])
    cutoff = years_before(end, 2)
    require(day(req["start"]) <= end, "时间窗口错误")
    demo = req.get("demo", False)
    paths = {}
    for p in data["plan"]:
        fields(p, "id query", "skip")
        require(p["id"] in ROUTES and p["id"] not in paths, "计划路径不正确")
        paths[p["id"]] = p
    require({p["id"] for p in expected["plan"]} <= paths.keys(), "不可删除原计划路径")
    sources, used, seen, attempts = {}, set(), set(), set()
    ok, lost, events, identity, limits = [], [], [], [], []
    for src in data["sources"]:
        fields(src, "id routes status publisher title accessed query result channel",
               "url published origin issue file")
        key = identifier(src, used)
        status = src["status"]
        require(status in SUCCESS or status in FAILED, key + " 未识别状态")
        require(set(src["routes"]) <= paths.keys(), key + " 路径未在计划中")
        attempts.update(src["routes"])
        channel = src["channel"]
        issue = src.get("issue")
        require(channel in ("本机浏览器", "本机直连", "WebFetch", "WebSearch", "公开附件", "其他"),
                key + " 访问方式不正确")
        require(not issue or issue in ("地域提示", "登录", "验证码", "维护", "超时", "动态页面",
                                       "访问拒绝", "未获授权", "其他"), key + " 受限原因不正确")
        require(channel != "WebSearch" or status in FAILED,
                key + " 搜索结果仅作线索，请登记 snippet 并另记原件访问")
        url = src.get("url")
        if url:
            public_url(url, demo)
        require(day(src["accessed"]) <= date.today(), key + " 访问日期在未来")
        if "published" in src:
            require(day(src["published"]) <= day(src["accessed"]), key + " 发布晚于访问")
        if status in ("hit", "partial"):
            title = re.sub(r"\s+", "", src["title"])
            if (re.search(r"年报|年度报告|季度报告|季报|中期报告|财务报[表告]|审计报告|募集说明书|"
                          r"发行审核问询|问询回复|资产评估报告|annualreport|interimreport", title, re.I)
                    and not re.search(r"工商年报|企业年报公示|社会责任报告|环境报告", title)):
                require(src.get("published") and cutoff <= day(src["published"]) <= end,
                        key + " 财务材料须在截止日前两年内披露，超窗或日期未知请用 scope")
        if status in SUCCESS:
            require(url and (url, src["query"], channel) not in seen, key + " 成功来源缺链接或重复")
            seen.add((url, src["query"], channel))
            if status in ("hit", "partial"):
                require(src.get("origin"), key + " 需同源标识 origin")
            sources[key] = src
        label = (SUCCESS if status in SUCCESS else FAILED)[status]
        heading = key + "  " + src["publisher"] + " / " + src["title"]
        meta = "  ".join(filter(None, [channel, issue, "发布 " + src["published"] if src.get("published") else None,
                            "访问 " + src["accessed"], "检索 " + src["query"],
                            "、".join(src["routes"]), src.get("origin")]))
        row = (heading, label + "。" + src["result"], meta, [], url)
        (ok if status in SUCCESS else lost).append(row)
        if status in ("partial", "index"):
            limits.append((key, src["result"], "", [], None))
    for k, p in paths.items():
        if k not in attempts or p.get("skip"):
            lost.append((k + "  " + ROUTES[k][0], p.get("skip", "未登记查询，覆盖情况无法确认。"), "", [], None))

    def cite(row, numeric=False):
        for ref in row["refs"]:
            src = sources.get(ref)
            require(src and src["status"] in ("hit", "partial"), "未读正文或无对应来源 " + ref)
            if "published" in src:
                published = day(src["published"])
                require(published <= end, ref + " 披露晚于截止日")
                if numeric:
                    require(published >= cutoff, ref + " 财务原值仅可引用近两年披露的原件")
            else:
                require(day(src["accessed"]) <= end and not numeric, ref + " 历史事实和指标需发布日期")
        return row["refs"]

    for fact in data["facts"]:
        fields(fact, "id route entity role text position refs", "date event scope label flag brief")
        key = identifier(fact, used)
        k = fact["route"]
        require(k in paths, key + " 未列入计划")
        # Historical event amounts may be cited, but do not import old financial statements as prose.
        financial = re.search(r"(?:资产总[额计]|总资产|负债[总合][额计]|所有者权益|营业收入|净利润|"
                              r"利润总额|现金流量净额)[^\d。；]{0,12}\d[\d,.，]*\s*[亿万千]?元",
                              fact["text"])
        refs = cite(fact, numeric=bool(financial))
        require(any(k in sources[ref]["routes"] for ref in refs), key + " 引用与路径不符")
        if "date" in fact:
            require(day(fact["date"]) <= end, key + " 发生日晚于截止日")
        if "flag" in fact or "brief" in fact:
            require(fact.get("flag") in TAGS and 0 < len(fact.get("brief", "")) <= 100
                    and "date" in fact and k != "ID" and fact["entity"] == req["target"],
                    key + " 标注需要本体、日期、分类和不超 100 字的事实短句")
            require(any(sources[r].get("published") for r in refs), key + " 标注须有带日期的公开原文")
            require(not JUDGMENT.search(fact["brief"]), key + " 重点事项只能陈述事实")
        require(not JUDGMENT.search(fact.get("label", "")), key + " 字段名不得包含评价")
        if k == "ID":
            require(fact["entity"] == req["target"], "先按确认的全称更新 request.target")
        head = "  ".join(filter(None, [fact.get("date"), ROUTES[k][0], fact["entity"]]))
        meta = "  ".join(filter(None, [fact["role"], fact.get("scope"), fact.get("event"), fact["position"]]))
        (identity if k == "ID" else events).append((head, fact["text"], meta, refs, None))
    require(identity or not (events or data["metrics"]), "未确认身份，不能输出企业事实或财务数据")
    metrics = [(*line, None) for line in metric_lines(data, cite, used)]
    require(identity or lost or ok, "没有查询记录")
    for group in [ok, lost, identity, events, metrics, limits]:
        for head, body, meta, _, _ in group:
            require(not JUDGMENT.search(head + body + meta), "请删除评价或建议，仅保留原文事实 " + head)
    review(data)
    sections = [("sources", "成功读取与完成查询的来源", ok),
                ("limits", "可读范围限制", limits), ("missing", "查询限制、待核线索与未查项", lost)]
    title = ("【虚构样例】" if demo else "") + req["target"]
    require(not JUDGMENT.search(title), "名称中不得包含评价")
    counts = Counter(s["status"] for s in sources.values())
    meta = (f'{req["mode"]}扫描　{req["start"]} 至 {req["as_of"]}　整理日 {date.today()}'
            f'　财报披露起点 {cutoff}　已读原文 {counts["hit"]}　部分原文 {counts["partial"]}'
            f'　仅目录 {counts["index"]}　查询未命中 {counts["empty"]}')
    return title, meta, tables(data, ROUTES, metrics), sections, NOTICE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "report"])
    parser.add_argument("input", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    try:
        raw = json.loads(args.input.read_text(encoding="utf-8-sig"))
        if args.action == "plan":
            planned = plan(raw)
            print("财报披露起点（含）", years_before(day(planned["request"]["as_of"]), 2))
            print("每批读完即保存原网址、事实和同表两期数。交付前核对后续公告及未查方向。")
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as f:
                json.dump(planned, f, ensure_ascii=False, indent=2)
        else:
            compiled = compile_record(raw)
            check_attachments(args.input.parent, raw["sources"])
            write_reports(args.out, *compiled)
        print(args.out.resolve())
    except (ValueError, KeyError, OSError, TypeError, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
