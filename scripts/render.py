"""Create one fact ledger in three formats. No network access or external assets."""
from base64 import b64encode
from html import escape as esc
from io import BytesIO
from pathlib import Path
import re
from string import Template
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
EMPTY = {"sources": "本次没有登记成功的数据源。", "identity": "未取得足以确认主体的公开原件。",
         "events": "本次没有可列示的经营事项原文记录。"}


def md(s):
    return re.sub(r"([\\*_\[\]|\x60#~])", r"\\\1", esc(s, quote=False))


COMPARISON = "增减额为本期减比较期。基数非正、跨零或基数过小时不列变动率。金额按原值计算后四舍五入。"


def markdown(title, meta, tables, sections, notice):
    lines = ["# " + md(title), "企业经营公开信息报告　" + meta]
    first = True
    for t in tables:
        lines.append("## " + md(t.title))
        if t.note:
            lines.append(md(t.note))
        if t.key.startswith("compare-") and first:
            lines.append(COMPARISON)
            first = False
        grid = ["| " + " | ".join(t.headers) + " |", "|" + "---|" * len(t.headers)]
        for row in t.rows:
            cells = list(map(md, row.cells))
            if row.flag and t.key != "focus":
                cells[1] = "**" + cells[1] + "**"
            if row.detail:
                cells[0 if row.amounts else -1] += "<br>" + md(row.detail)
            cells.append("、".join(md(ref) for ref in row.refs))
            grid.append("| " + " | ".join(cells) + " |")
        lines.append("\n".join(grid))
    for key, name, rows in sections:
        lines.append("## " + name + "（" + str(len(rows)) + "）")
        if not rows:
            lines.append(EMPTY[key])
        items = []
        for i, (head, value, note, refs, url) in enumerate(rows, 1):
            label = md(head)
            if url:
                label = "[" + label + "](" + quote(url, safe=":/?=#&%+;,@!$[]") + ")"
            citation = "〔" + "、".join(refs) + "〕" if refs else ""
            items.append(f"{i}. {label}　{md(value)}{citation}" + ("  \n    " + md(note) if note else ""))
        if items:
            lines.append("\n".join(items))
    return "\n\n".join(lines + [notice]) + "\n"


def word(title, meta, tables, sections, notice):
    rels = [f'<Relationship Id="styles" Type="{R}/styles" Target="styles.xml"/>']

    def run(text, url=None):
        props = '<w:rPr><w:color w:val="09675F"/><w:u w:val="single"/></w:rPr>' if url else ""
        value = f'<w:r>{props}<w:t xml:space="preserve">{esc(text)}</w:t></w:r>'
        if not url:
            return value
        rid = "link" + str(len(rels))
        rels.append(f'<Relationship Id="{rid}" Type="{R}/hyperlink" Target="{esc(url)}" TargetMode="External"/>')
        return f'<w:hyperlink r:id="{rid}">{value}</w:hyperlink>'

    def para(text, style="Normal", url=None, keep=False):
        props = f'<w:pStyle w:val="{style}"/>' + ("<w:keepNext/>" if keep else "")
        return f'<w:p><w:pPr>{props}</w:pPr>{run(text, url)}</w:p>'

    body = [para(title, "Title"), para("企业经营公开信息报告　" + meta, "Note", keep=True)]
    def table(t):
        widths = [n * 93 for n in t.widths]
        parts = ['<w:tbl><w:tblPr><w:tblW w:w="9300" w:type="dxa"/><w:tblBorders>']
        for side in ("top", "bottom", "insideH"):
            parts.append(f'<w:{side} w:val="single" w:sz="5" w:color="D8E3E6"/>')
        parts.append('</w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar>')
        for side in ("top", "left", "bottom", "right"):
            parts.append(f'<w:{side} w:w="85" w:type="dxa"/>')
        parts.append('</w:tblCellMar></w:tblPr><w:tblGrid>')
        parts.extend(f'<w:gridCol w:w="{width}"/>' for width in widths)
        parts.append("</w:tblGrid>")

        def add_row(cells, n, row=None):
            header = row is None
            status = row.flag if row else ""
            fill = "193E50" if header else (
                ("E5F5F1" if status == "后续进展" else "FFF1DE") if status else
                ("F2F6F8" if n % 2 == 0 else "FFFFFF"))
            props = "<w:tblHeader/>" if header else ("<w:cantSplit/>" if max(map(len, cells)) < 470 else "")
            parts.append(f'<w:tr><w:trPr>{props}</w:trPr>')
            for j, (cell, width) in enumerate(zip(cells, widths)):
                parts.append(f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/><w:shd w:fill="{fill}"/></w:tcPr>')
                style = "Column" if header else "Cell"
                paragraph = para(cell, style, keep=header)
                if t.key.startswith("compare-") and j in (1, 2, 3, 4):
                    paragraph = paragraph.replace("</w:pPr>", '<w:jc w:val="right"/></w:pPr>')
                parts.append(paragraph)
                if row and row.detail and j == (0 if row.amounts else len(cells) - 2):
                    parts.append(para(row.detail, "Detail"))
                parts.append("</w:tc>")
            parts.append("</w:tr>")

        add_row(t.headers, 0)
        for i, row in enumerate(t.rows):
            add_row(row.cells + ("、".join(row.refs),), i, row)
        return "".join(parts) + "</w:tbl>"

    first = True
    for t in tables:
        body.append(para(t.title, "Heading1"))
        if t.note:
            body.append(para(t.note, "Note", keep=True))
        if t.key.startswith("compare-") and first:
            body.append(para(COMPARISON, "Note", keep=True))
            first = False
        body.append(table(t))
    for key, name, rows in sections:
        body.append(para(name + f"（{len(rows)}）", "Heading1"))
        if not rows:
            body.append(para(EMPTY[key]))
        for i, (head, value, note, refs, url) in enumerate(rows, 1):
            body.append(para(f"{i}.  " + head, "Entry", url, True))
            body.append(para(value + ("  〔" + "、".join(refs) + "〕" if refs else ""), keep=bool(note)))
            if note:
                body.append(para(note, "Note"))
    body.append(para(notice, "Disclaimer"))
    page = '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1200" w:bottom="1200" w:left="1300" w:right="1300" w:header="650" w:footer="650" w:gutter="0"/></w:sectPr>'
    doc = f'<w:document xmlns:w="{W}" xmlns:r="{R}"><w:body>{"".join(body)}{page}</w:body></w:document>'
    styles = []
    for key, size, color, before, after, bold in [
        ("Normal", 24, "162734", 0, 70, False), ("Title", 36, "101C29", 0, 150, True),
        ("Heading1", 30, "12242D", 265, 110, True), ("Entry", 23, "145A59", 110, 45, True),
        ("Column", 19, "FFFFFF", 0, 0, True), ("Cell", 20, "183344", 0, 10, False),
        ("Detail", 18, "536D76", 25, 0, False), ("Note", 20, "465766", 0, 80, False), ("Disclaimer", 21, "344C54", 260, 0, False)
    ]:
        label = "heading 1" if key == "Heading1" else key
        spec = "<w:keepNext/>" if bold else ""
        level = '<w:outlineLvl w:val="0"/>' if key == "Heading1" else ""
        styles.append(f'<w:style w:type="paragraph" w:styleId="{key}"><w:name w:val="{label}"/>'
                      f'<w:pPr>{spec}<w:spacing w:before="{before}" w:after="{after}" w:line="285" w:lineRule="auto"/>{level}</w:pPr>'
                      '<w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="宋体"/>'
                      f'<w:b w:val="{int(bold)}"/><w:color w:val="{color}"/><w:sz w:val="{size}"/></w:rPr></w:style>')
    data = BytesIO()
    with ZipFile(data, "w", ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   f'<Override PartName="/word/document.xml" ContentType="{MIME}.main+xml"/>'
                   '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>')
        z.writestr("_rels/.rels", f'<Relationships xmlns="{PKG}"><Relationship Id="doc" Type="{R}/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", f'<w:styles xmlns:w="{W}">{"".join(styles)}</w:styles>')
        z.writestr("word/_rels/document.xml.rels", f'<Relationships xmlns="{PKG}">{"".join(rels)}</Relationships>')
    return data.getvalue()


def bars(row):
    a, b = row.amounts
    bound = max(abs(a), abs(b)) or 1
    items = []
    for i, val in enumerate((a, b)):
        width = float(abs(val) / bound) * 49
        side = "right" if val < 0 else "left"
        items.append(f'<i class="b{i}" style="{side}:50%;width:{width:.4f}%"></i>')
    return '<div class="plot" aria-hidden="true">' + "".join(items) + "</div>"


def grid(t):
    is_cmp = t.key.startswith("compare-")
    chunks = ['<table><thead><tr>']
    for title in t.headers:
        chunks.append(f'<th scope="col">{title}</th>')
    chunks.append("</tr></thead><tbody>")
    for row in t.rows:
        flag = "follow" if row.flag == "后续进展" else "mark" if row.flag else ""
        chunks.append(f'<tr class="{flag}">')
        for j, cell in enumerate(row.cells):
            value = esc(cell)
            if j == 0 and row.amounts:
                value += bars(row)
            if row.detail and j == (0 if row.amounts else len(row.cells) - 1):
                value += f'<small>{esc(row.detail)}</small>'
            if not is_cmp and len(cell) > 175 and t.key != "values":
                end = cell.find("。", 35)
                if 0 < end < len(cell) - 36:
                    value = '<details><summary>' + esc(cell[:end+1]) + ' 展开</summary>' + value + '</details>'
            chunks.append(f'<td data-th="{t.headers[j]}">{value}</td>')
        chunks.append('<td data-th="依据">' + "".join(
            f'<a class="cite" href="#src-{r}">{r}</a>' for r in row.refs) + "</td></tr>")
    return "".join(chunks) + "</tbody></table>"


def webpage(title, meta, tables, sections, notice, docx):
    nav, content = [], []
    groups = []
    for t in tables:
        key = ("compare" if t.key.startswith("compare-") else "topics" if t.key.startswith("topic-")
               else "values" if t.key == "calcs" else t.key)
        if not groups or groups[-1][0] != key:
            groups.append((key, []))
        groups[-1][1].append(t)
    def link(key, title, count):
        nav.append(f'<a href="#{key}">{esc(title)}<span>{count}</span></a>')

    titles = {"topics": "经营与披露记录", "compare": "财务指标对比", "values": "财务底表与计算"}
    for key, members in groups:
        title_text = titles.get(key, members[0].title)
        link(key, title_text, sum(len(t.rows) for t in members))
        content.append(f'<section id="{key}"><h2>{esc(title_text)}</h2>')
        if key == "compare":
            content.append('<p class="legend"><b>比较期</b><b>本期</b> 每行独立刻度，负值向左，正值向右。</p><p>' + COMPARISON + '</p>')
        for t in members:
            fold = key in ("topics", "values")
            if fold:
                opened = " open" if key == "topics" else ""
                content.append(f'<details class="group"{opened}><summary>{esc(t.title)}（{len(t.rows)}）</summary>')
            elif key == "compare":
                content.append(f'<h3>{esc(t.title)}</h3>')
            if t.note:
                content.append(f"<p>{esc(t.note)}</p>")
            content.append(grid(t))
            if fold:
                content.append("</details>")
        content.append("</section>")
    for key, name, rows in sections:
        link(key, name, len(rows))
        content.append(f'<section id="{key}"><h2>{name}</h2>')
        if not rows:
            content.append("<p>" + EMPTY[key] + "</p>")
        else:
            content.append("<ol>")
            for head, value, note, refs, url in rows:
                label = esc(head)
                anchor = ""
                if url:
                    label = f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{label} ↗</a>'
                if key == "sources":
                    anchor = ' id="src-' + head.split()[0] + '"'
                content.append(f'<li{anchor}><strong>{label}</strong><div>{esc(value)}</div>')
                if note:
                    content.append(f'<p>{esc(note)}</p>')
                content.append("</li>")
            content.append("</ol>")
        content.append("</section>")
    counts = [("披露记录", sum(len(t.rows) for t in tables if t.key.startswith("topic-"))),
              ("对比项目", sum(len(t.rows) for t in tables if t.key.startswith("compare-"))),
              ("读取及查询（含目录）", len(sections[0][2]))]
    stats = "".join(f"<span>{key} <b>{n}</b></span>" for key, n in counts)
    template = Path(__file__).resolve().parents[1] / "assets/report.html"
    return Template(template.read_text(encoding="utf-8")).substitute(
        title=esc(title), meta=esc(meta), stats=stats, notice=esc(notice), nav="".join(nav), content="".join(content),
        download=f"data:{MIME};base64," + b64encode(docx).decode("ascii"))


def write_reports(out, title, meta, tables, sections, notice):
    rows = [section for section in sections if section[2] or section[0] in EMPTY]
    args = title, meta, tables, rows, notice
    docx = word(*args)
    files = {"report.md": markdown(*args).encode(), "report.docx": docx,
             "report.html": webpage(*args, docx).encode()}
    out.mkdir(exist_ok=True, parents=True)
    if any((out / name).exists() for name in files):
        raise ValueError("报告已存在，请使用新的输出目录")
    for name, data in files.items():
        with (out / name).open("xb") as f:
            f.write(data)
