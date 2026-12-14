"""Rebuild the two reports from a completed run and its own template, offline."""

import json
import sys
from base64 import b64encode
from copy import deepcopy
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from api import evidence_ok
from browser import equal
from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement as OO
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.table import _Cell
from docx.text.paragraph import Paragraph
from PIL import Image
from plan import load, require, summary

folder = Path(sys.argv[1]).resolve()
data = load(folder / "results.json")
items = data["cases"]
stats = summary(items)
require(
    items and stats == data["summary"] and len(items) == len({c["id"] for c in items}),
    "结果与统计不一致",
)
for c in items:
    require(
        c["id"].isascii() and c["id"].replace("-", "").replace("_", "").isalnum(), "非法用例编号"
    )
    require(c["status"] in ("passed", "failed", "blocked"), "未知状态")
    is_api = c.get("driver") == "api"
    for n, s in enumerate(c["steps"], 1):
        if is_api and c["status"] != "blocked":
            require(evidence_ok(s), "接口缺少 HTTP 证据")
            matches = s["actual"].keys() == s["expected"].keys() and all(
                equal(s["actual"][k], v) for k, v in s["expected"].items()
            )
            require(matches == s["ok"], "接口断言与读数不符")
        if not is_api:
            require("http" not in s, "页面读数不能使用 API 证据")
        if s["image"]:
            img = folder / s["image"]
            require(
                s["image"] == f"screens/{c['id']}-{n:02}.png"
                and img.resolve().is_relative_to((folder / "screens").resolve())
                and img.is_file(),
                "截图不完整",
            )
            with Image.open(img) as test:
                test.verify()
        if c["status"] == "passed":
            require(
                s["ok"]
                and (evidence_ok(s) if is_api else s["image"])
                and s["expected"]
                and s["actual"].keys() == s["expected"].keys()
                and all(equal(s["actual"][k], v) for k, v in s["expected"].items()),
                "通过用例缺少证据或读数不一致",
            )
    if c["status"] == "passed":
        require(c["steps"] and len(c["steps"]) == c["plannedSteps"], "步骤不全")
    if is_api and c["status"] == "failed":
        require(any(not x["ok"] for x in c["steps"]), "缺少失败断言")
    if c.get("video"):
        require(
            c["video"] == "videos/" + c["id"] + ".mp4" and (folder / c["video"]).is_file(),
            "未找到录像",
        )
start, finish = (datetime.fromisoformat(data[k]) for k in ("started", "finished"))
total, passed, failed, blocked, screens, mock = (
    stats[k] for k in ("planned", "passed", "failed", "blocked", "screenshots", "mock")
)
done = passed + failed
ratio = f"{passed / done:.1%}" if done else "—"
status = {"passed": "通过", "failed": "失败", "blocked": "阻塞"}


apis = sum(c.get("driver") == "api" for c in items)
driver = "API" if apis == total else ("UI + API" if apis else "agent-browser")
proof = f"API 用例 {apis} 条，UI 用例 {total - apis} 条，截图 {screens} 张。"
if data.get("planDigest"):
    proof += (
        ("验收计划已锁定" if data["locked"] else "验收计划未锁定") + " · " + data["planDigest"][:12]
    )


def http_line(h):
    timing = f"HTTP {h['status']}　{h['ms']} ms" if "status" in h else "未取得响应"
    return f"{h['method']} {h['path']}　{timing}"


def checks(s):
    for key, want in s["expected"].items():
        got = s["actual"].get(key)
        ok = key in s["actual"] and equal(want, got)
        yield [
            key,
            show(want),
            show(got) if key in s["actual"] else "未取得",
            ("通过" if ok else "失败") if key in s["actual"] else "阻塞",
        ]


def label(c):
    return status[c["status"]]


def mode(c):
    return (
        c.get("driver", "ui").upper()
        + " · "
        + ("模拟" if c["mode"] == "mock" else "目标环境")
        + " · "
        + c.get("kind", "需求")
        + (" · " + c["role"] if c.get("role") else "")
    )


def show(val):
    if isinstance(val, str):
        return json.dumps(val, ensure_ascii=False)
    if isinstance(val, list):
        return "、".join(show(v) for v in val) or "空列表"
    return json.dumps(val, ensure_ascii=False)


def info(vals):
    return "，".join(f"{k} {show(v)}" for k, v in vals.items()) or "未取得读数"


def readings(step):
    # Keep matching fields in the same order, including partial reads on failure.
    actual = step["actual"]
    keys = dict.fromkeys([*step["expected"], *actual])
    return info({k: actual[k] for k in keys if k in actual})


def short(s, n=140):
    return s[:n] + "…（详见 HTML）" if len(s) > n else s


scope_text = (
    ("选定用例复测" if data["subset"] else "本轮测试")
    + f"共 {total} 条，通过 {passed} 条，失败 {failed} 条，阻塞 {blocked} 条。已判定的 {done} 条中有 {mock} 条使用模拟条件。"
)
env = data["environment"]
brand = data["name"]
d = Document(folder / "layout.docx")
props = d.core_properties
props.title = brand + "功能测试报告"
props.author = "Web QA"
props.subject = data["module"]
props.created = props.modified = finish.astimezone(timezone.utc).replace(tzinfo=None)
black = "111111"
blue = "0000CC"
red = "B42318"
grey = "454F5A"
body = d._element.body
title, scope, sep, spacer, gtitle, ctitle, desc, summ, blank, left = d.paragraphs
meta, grid, counts, issues = d.tables
center = WD_ALIGN_PARAGRAPH.CENTER
alignleft = WD_ALIGN_PARAGRAPH.LEFT


def setv(el, tag, **kw):
    sub = el.find(qn("w:" + tag))
    if sub is None:
        sub = OO("w:" + tag)
        el.append(sub)
    for k, v in kw.items():
        sub.set(qn("w:" + k), str(v))
    return sub


def fmt(p, line=14, pre=0, post=0, align=alignleft, br=False):
    pf = p.paragraph_format
    pf.space_before = Pt(pre)
    pf.space_after = Pt(post)
    pf.line_spacing = Pt(line) if line else 1.0
    pf.left_indent = pf.right_indent = pf.first_line_indent = Pt(0)
    pf.keep_together = True
    pf.keep_with_next = False
    pf.page_break_before = br
    pf.widow_control = False
    p.alignment = align
    pr = p._p.get_or_add_pPr()
    for s in ["snapToGrid", "autoSpaceDE", "autoSpaceDN"]:
        setv(pr, s, val=0)
    for node in pr.findall(qn("w:spacing")):
        for k in ["beforeLines", "afterLines", "beforeAutospacing", "afterAutospacing"]:
            node.attrib.pop(qn("w:" + k), None)
    return p


def text(p, content, size=10.5, bold=False, color=black, **kw):
    fmt(p, **kw)
    runs = p.runs
    r = runs[0] if runs else p.add_run()
    for other in runs[1:]:
        other.text = ""
    r.text = str(content)
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.color.rgb = RGBColor.from_string(color)
    r.font.name = "Times New Roman" if size < 13 else "Arial"
    r.font.italic = False
    setv(r._r.get_or_add_rPr(), "rFonts", eastAsia="宋体" if size < 13 else "黑体")
    return p


def widths(t, vals, pad=3):
    t.autofit = False
    pr = t._tbl.tblPr
    setv(pr, "tblW", w=round(sum(vals) * 20), type="dxa")
    setv(pr, "tblInd", w=0, type="dxa")
    mar = setv(pr, "tblCellMar")
    for edge in ["start", "end", "left", "right", "top", "bottom"]:
        setv(mar, edge, w=round(20 * pad) if edge not in ["top", "bottom"] else 0, type="dxa")
    for col, v in zip(t.columns, vals):
        col.width = Pt(v)
    for tr in t._tbl.tr_lst:
        pos = 0
        for tc in tr.tc_lst:
            tc.width = Pt(sum(vals[pos : pos + tc.grid_span]))
            pos += tc.grid_span
    t.alignment = WD_TABLE_ALIGNMENT.CENTER


def line(t, i, values, ht=19, sz=9.5, header=False, color=black, centers=(), label=(), bad=None):
    row = t.rows[i]
    tcs = row._tr.tc_lst
    assert len(tcs) == len(values)
    pr = row._tr.get_or_add_trPr()
    setv(pr, "trHeight", val=round(ht * 20), hRule="atLeast")
    setv(pr, "cantSplit", val=1)
    for j, (tc, v) in enumerate(zip(tcs, values)):
        cp = tc.get_or_add_tcPr()
        for sub in list(cp):
            if sub.tag in [qn("w:vMerge"), qn("w:noWrap"), qn("w:tcMar")]:
                cp.remove(sub)
        cell = _Cell(tc, t)
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        setv(cp, "shd", val="clear", fill="E0E0E0" if header or j in label else "FFFFFF")
        ps = cell.paragraphs
        for p in ps[1:]:
            tc.remove(p._p)
        ink = black if header or j in label else red if j == bad else color
        text(
            ps[0],
            v,
            sz,
            header or j == bad,
            ink,
            line=sz + 3.5,
            align=center if header or j in centers else alignleft,
        )


def new(before, proto):
    e = deepcopy(proto._p)
    before.addprevious(e)
    return Paragraph(e, d)


def copyrow(t):
    t._tbl.append(deepcopy(t._tbl.tr_lst[1]))


text(title, "功 能 测 试 报 告", 19, True, align=center, line=24, post=4)
widths(meta, [59, 79, 68, 83, 87, 75, 66, 178])
line(
    meta,
    0,
    ["编号", data.get("id") or "—", "功能描述", brand, "涉及模块", data["module"]],
    ht=19,
    sz=10,
    label=(0, 2, 4),
    centers=range(6),
    color=blue,
)
line(
    meta,
    1,
    [
        "执行方式",
        driver,
        "测试日期",
        start.strftime("%Y/%m/%d"),
        "完成日期",
        finish.strftime("%Y/%m/%d"),
        "执行环境",
        env,
    ],
    ht=19,
    sz=9.5,
    label=(0, 2, 4, 6),
    centers=range(8),
    color=blue,
)
text(scope, scope_text, 10, line=15, pre=3, post=5)
for _ in items[1:]:
    copyrow(grid)
widths(grid, [78, 52, 136, 203, 53, 55, 118])
line(
    grid,
    0,
    ["目的", "编号", "用例", "预期结果", "测试结果", "复核结果", "备注"],
    ht=20,
    sz=9.5,
    header=True,
)
setv(grid.rows[0]._tr.get_or_add_trPr(), "tblHeader", val=1)
for i, c in enumerate(items, 1):
    line(
        grid,
        i,
        [
            c["group"],
            c["id"],
            c["title"],
            short(c["expected"], 100),
            label(c),
            "待复核" if c["status"] != "blocked" else "—",
            mode(c),
        ],
        ht=22,
        sz=9,
        color=blue,
        centers=(1, 4, 5),
        bad=None if c["status"] == "passed" else 4,
    )


def ui_evidence(case, steps, first):
    """Keep each screenshot in the same column as its action and readings."""
    text(new(summ._p, desc), "验收目标　" + short(case["expected"]), 10.5, line=16, post=7)
    count = len(steps)
    section = d.sections[-1]
    available = (section.page_width - section.left_margin - section.right_margin) / 12700
    column = min(available, 438) / count
    table = d.add_table(rows=3, cols=count)
    summ._p.addprevious(table._tbl)
    widths(table, [column] * count, pad=5)
    edges = setv(table._tbl.tblPr, "tblBorders")
    for edge in ("top", "bottom", "left", "right", "insideH", "insideV"):
        setv(edges, edge, val="single", sz=5, color="CED9E4")
    for row in table.rows:
        setv(row._tr.get_or_add_trPr(), "cantSplit", val=1)
    for col, step in enumerate(steps):
        n = first + col
        head, frame, note = (table.cell(r, col) for r in range(3))
        setv(head._tc.get_or_add_tcPr(), "shd", val="clear", fill="EFF4F9")
        head.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        heading = f"步骤 {n} / {case['plannedSteps']}　" + short(step["action"], 95)
        text(head.paragraphs[0], heading, 10, True, line=14, pre=5, post=5, align=center)
        frame.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        if step["image"]:
            img = folder / step["image"]
            with Image.open(img) as pic:
                w, h = pic.size
            para = fmt(frame.paragraphs[0], line=None, align=center, pre=4, post=4)
            para.add_run().add_picture(str(img), width=Pt(min(column - 22, 385 * w / h)))
        else:
            text(
                frame.paragraphs[0],
                "本步骤无可用截图。",
                10,
                False,
                red,
                align=center,
                pre=5,
                post=5,
            )
        note.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
        caption = f"图 {case['id']}-{n:02}" if step["image"] else f"步骤 {n}"
        caption += "　" + ("步骤通过" if step["ok"] else label(case))
        text(
            note.paragraphs[0],
            caption,
            9.5,
            True,
            grey if step["ok"] else red,
            align=center,
            line=14,
            pre=4,
            post=3,
        )
        text(
            note.add_paragraph(),
            "预期　" + short(info(step["expected"]), 100),
            9.5,
            line=13,
            post=3,
        )
        text(
            note.add_paragraph(),
            "实测　" + short(readings(step), 100),
            9.5,
            False,
            blue if step["ok"] else red,
            line=13,
            post=5,
        )
        if not step["ok"] and case["reason"]:
            text(note.add_paragraph(), short(case["reason"], 75), 9.5, True, red, line=13, post=5)


fmt(sep, line=2)
page = 0
for c in items:
    steps = c["steps"] or [None]
    stride = 1 if c.get("driver") == "api" else 2
    for offset in range(0, len(steps), stride):
        i, s = offset + 1, steps[offset]
        text(
            new(summ._p, gtitle),
            c["group"] + "　/　" + c["id"] + "　" + c["title"],
            15,
            True,
            line=22,
            br=page > 0,
            post=5,
        )
        page += 1
        heading = label(c) + "　" + mode(c) + "　依据 " + c["source"]
        if c.get("precondition"):
            heading += "　条件 " + c["precondition"]
        text(new(summ._p, ctitle), short(heading, 112), 10, False, grey, line=16, post=7)
        if not s:
            text(new(summ._p, desc), "预期　" + c["expected"], 11, line=17)
            text(new(summ._p, desc), "阻塞　" + c["reason"], 11, True, red, line=17, pre=5)
            continue
        if c.get("driver") != "api":
            ui_evidence(c, steps[offset : offset + stride], i)
            continue
        text(
            new(summ._p, desc),
            f"步骤 {i} / {c['plannedSteps']}　" + short(s["action"], 95),
            11,
            True,
            line=17,
            post=6,
        )
        text(new(summ._p, desc), short(http_line(s["http"])), 11, True, blue, line=18, post=10)
        text(new(summ._p, desc), "验收目标　" + short(c["expected"]), 10.5, line=17, post=7)
        rows = list(checks(s))
        t = d.add_table(rows=len(rows) + 1, cols=4)
        summ._p.addprevious(t._tbl)
        widths(t, [160, 100, 100, 54], pad=5)
        line(t, 0, ["断言", "预期", "实测", "判定"], header=True, ht=25, sz=11)
        setv(t.rows[0]._tr.get_or_add_trPr(), "tblHeader", val=1)
        for j, row in enumerate(rows, 1):
            line(
                t,
                j,
                [short(v, 85) for v in row],
                ht=27,
                sz=10,
                centers=(1, 2, 3),
                bad=3 if row[3] != "通过" else None,
            )
        if not s["ok"]:
            text(new(summ._p, desc), short(c["reason"]), 10.5, True, red, line=17, pre=10)
        text(
            new(summ._p, desc),
            "仅展示断言读数。未保存认证信息和原始响应。",
            9.5,
            False,
            grey,
            line=16,
            pre=9,
        )
for p in (spacer, gtitle, ctitle, desc):
    body.remove(p._p)
text(summ, "测试总结", 17, True, line=27, post=12, br=True)
widths(counts, [104, 78, 103, 129], pad=6)
line(counts, 0, ["测试结果"], header=True, sz=11, ht=25)
metrics = [
    ["计划用例数", total, "已判定数", done],
    ["通过用例数", passed, "失败用例数", failed],
    ["阻塞用例数", blocked, "已判定通过率", ratio],
    ["步骤截图数", screens, "执行耗时", f"{(finish - start).total_seconds():.1f} 秒"],
    ["模拟判定数", mock, "人工复核", "待复核"],
]
for i, row in enumerate(metrics, 1):
    line(counts, i, row, sz=10.5, ht=24, centers=(1, 3))
line(counts, 6, ["测试结论", scope_text], sz=10.5, ht=48)
text(blank, "执行范围", 13, True, line=21, pre=12, post=5)
for note in [
    f"{env}，{data['tool']}"
    + (f"，视口 {data['viewport'][0]} × {data['viewport'][1]}" if apis < total else ""),
    proof,
    *data["notes"],
]:
    text(new(left._p, blank), note, 10.5, line=17, post=4)
text(left, "异常与待核实项", 13, True, line=21, pre=10, post=6)
rows = [
    (
        c["id"] + " · " + label(c),
        c["reason"]
        + ("。" + short(info(c["steps"][-1]["actual"]), 85) if c["status"] == "failed" else ""),
    )
    for c in items
    if c["reason"]
]
rows.extend((c["id"] + " · 录像", c["warning"]) for c in items if c.get("warning"))
if not rows:
    rows = [("未发现断言异常", "结论仅限上列环境和已执行的用例。")]
for _ in rows[1:]:
    copyrow(issues)
widths(issues, [119, 295], pad=6)
line(issues, 0, ["用例", "说明"], header=True, sz=10.5, ht=23)
for i, row in enumerate(rows, 1):
    line(issues, i, row, sz=10, ht=30)
d.save(folder / "功能测试报告.docx")


def e(v):
    return escape(str(v), quote=True)


parts = [
    """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; media-src 'self' file:; style-src 'unsafe-inline'">
<style>body{font:16px/1.7 system-ui,sans-serif;color:#173146;max-width:960px;margin:3em auto;padding:0 18px;background:#f6f8fa}
h1{line-height:1.3}small,figcaption{color:#56657a}a{color:#075550}section{margin:22px 0;padding:18px 25px;border:1px solid #d9e2eb;background:#fff;border-radius:12px}figure{margin:14px 0 0;border-top:1px solid #e2e7ed}
img,video{max-width:100%;max-height:530px;display:block;margin:auto}figcaption{text-align:center}b{color:#066754}b.failed{color:#ae1d16}b.blocked{color:#855409}p,h3{overflow-wrap:anywhere}nav a{margin-right:15px}table{border-collapse:collapse;width:100%;table-layout:fixed}td,th{overflow-wrap:anywhere;text-align:left;padding:8px;border-bottom:1px solid #dde6ec}th{background:#edf4f5}td:last-child{font-weight:bold;color:#066754}td.warn:last-child{color:#ae1d16}summary{cursor:pointer}h2{font-size:21px}.steps{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.steps figure:last-child:nth-child(odd){grid-column:1/-1}
.steps figure{display:flex;flex-direction:column}
.steps figure img{margin:auto auto 0}
.steps figcaption{margin-top:6px}
@media(max-width:680px){.steps{grid-template-columns:minmax(0,1fr)}}
</style>""",
    f"<title>{e(brand)} · 功能测试报告</title><small>{e(data['id'])}　/　{e(env)}　/　{e(start.isoformat(timespec='seconds'))}</small><h1>{e(brand)}功能测试报告</h1><p>{e(scope_text)}已判定通过率 {ratio}。</p><p>{e(proof)}</p>",
]
parts.extend("<p>" + e(x) + "</p>" for x in data["notes"])
parts.append(
    "<nav>"
    + " ".join(f'<a href="#{e(c["id"])}">{e(c["id"])} · {label(c)}</a>' for c in items)
    + "</nav>"
)
for c in items:
    parts.append(
        f'<section id="{e(c["id"])}"><small>{e(c["group"])}　/　{e(mode(c))}　/　{e(c["source"])}</small><h2><b class="{e(c["status"])}">{label(c)}</b>　{e(c["id"])}　{e(c["title"])}</h2>'
    )
    if c.get("precondition"):
        parts.append("<p>前置条件　" + e(c["precondition"]) + "</p>")
    parts.append("<p>验收目标　" + e(c["expected"]) + "</p>")
    for note in (c["reason"], c.get("warning")):
        if note:
            parts.append("<p><strong>" + e(note) + "</strong></p>")
    if c.get("video"):
        parts.append(f'<video controls preload="none" src="{e(c["video"])}"></video>')
    is_ui = c.get("driver") != "api"
    if is_ui:
        parts.append('<div class="steps">')
    for s in c["steps"]:
        if not is_ui:
            parts.append(
                f"<figure><h3>步骤 {s['seq']}　{e(s['action'])}</h3><p>{e(http_line(s['http']))}</p><table><thead><tr><th>断言</th><th>预期</th><th>实测</th><th>判定</th></tr></thead><tbody>"
            )
            for row in checks(s):
                css = "" if row[-1] == "通过" else "warn"
                parts.append(
                    "<tr>" + "".join(f'<td class="{css}">{e(val)}</td>' for val in row) + "</tr>"
                )
            parts.append("</tbody></table></figure>")
            continue
        parts.append(
            f"<figure><h3>步骤 {s['seq']}　{e(s['action'])}</h3><p>预期　{e(info(s['expected']))}<br>实测　{e(readings(s))}</p>"
        )
        if s["image"]:
            img = b64encode((folder / s["image"]).read_bytes()).decode()
            parts.append(
                f'<img loading="lazy" alt="{e(s["action"])}" src="data:image/png;base64,{img}"><figcaption>图 {e(c["id"])}-{s["seq"]:02}</figcaption>'
            )
        parts.append("</figure>")
    if is_ui:
        parts.append("</div>")
    parts.append("</section>")
parts.append(
    f"<small>{e(data['tool'])}　·　{e(data['module'])}　·　计划文件 SHA-256 {e(data['planSha256'][:12])}</small></html>"
)
(folder / "index.html").write_text("\n".join(parts), encoding="utf-8")
print(scope_text, "截图", screens, folder / "功能测试报告.docx")
