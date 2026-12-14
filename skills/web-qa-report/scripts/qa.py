#!/usr/bin/env python3
"""Run from any directory. Each initialized project includes its own portable runner."""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

sys.dont_write_bytecode = True
os.umask(0o077)
import runtime
from browser import Browser, execute, safe, url_parts
from plan import csv_out, load, save, summary, validate
from runtime import HERE, ROOT


def now():
    return datetime.now().astimezone()


def init(root, url, mobile):
    url = url or os.getenv("QA_URL", "")
    u = url_parts(url) if url else None
    if root.exists() and any(root.iterdir()):
        raise ValueError("请使用新的测试目录，已有用例请用 run。")
    root.mkdir(exist_ok=True, parents=True)
    if u and (u.query or re.search(r"[?=]", u.fragment) or os.getenv("QA_URL")):
        url = ""
        print("地址未写入文件。请在运行时用 QA_URL 环境变量传入。")
    engine = root / "engine"
    engine.mkdir()
    for f in HERE.iterdir():
        if f.is_file() and (f.suffix == ".py" or f.name in ("requirements.txt", "qa")):
            shutil.copy2(f, engine / f.name)
    (root / "assets").mkdir()
    for f in ("report.docx", "demo.json", "demo.html"):
        shutil.copy2(ROOT / "assets" / f, root / "assets" / f)
    p = dict(
        name="",
        id="",
        module="",
        environment="",
        url=url,
        mobile=mobile,
        viewport=[390, 844] if mobile else [1366, 768],
        mask=[],
        domains=[],
        notes=[],
        cases=[],
    )
    save(root / "plan.json", p)
    cmd = root / "run.command"
    cmd.write_text(
        '#!/bin/sh\nset -eu\ncd "$(dirname "$0")"\nexec python3 engine/qa.py run .\n', encoding="utf8"
    )
    cmd.chmod(0o755)
    (root / "run.cmd").write_text(
        '@echo off\ncd /d "%~dp0"\npython engine\\qa.py run .\n', encoding="utf8"
    )
    (root / ".gitignore").write_text("runs/\n.env*\n*.log\n__pycache__/\n", encoding="utf8")
    print(root)
    return p


def target(p):
    url = os.environ.get("QA_URL") or p.get("url", "")
    if not url:
        raise ValueError("请用 QA_URL 提供测试地址。")
    url_parts(url)
    return url


def doctor():
    import docx
    import PIL
    import pypdf

    print("Pillow", PIL.__version__, "pypdf", pypdf.__version__)

    print(runtime.version(), "Python", sys.version.split()[0], "python-docx", docx.__version__)
    with Browser({"viewport": [800, 600]}, "http://127.0.0.1") as b:
        print("Chrome", b.start())
    print(
        "可选组件  LibreOffice",
        bool(shutil.which("soffice") or shutil.which("libreoffice") or os.getenv("QA_SOFFICE")),
        "ffmpeg",
        bool(shutil.which("ffmpeg")),
    )


def probe(p):
    validate(p, probe=True)
    with Browser(p, target(p)) as b:
        b.start()
        b.open([])
        # Show labels, stable attributes and visible text, never raw HTML, URLs or input values.
        js = r"""(m=>[...document.querySelectorAll('h1,h2,h3,a,button,input,textarea,select,label,[role],[data-testid],p,li,[class]')]
          .filter(e=>e.getClientRects().length && !m.some(s=>e.closest(s)) && !e.closest('[contenteditable]'))
          .slice(0,180).map(e=>[e.localName,e.id,e.getAttribute('class'),e.getAttribute('data-testid'),e.getAttribute('aria-label'),
          e.matches('input,textarea,select')?'':Array.from(e.childNodes).filter(n=>n.nodeType===3).map(n=>n.textContent.trim()).join(' ').slice(0,70)]))"""
        import json

        info = b.batch(["wait", 700], ["eval", js + "(" + json.dumps(p.get("mask", [])) + ")"])[1][
            "result"
        ]
        print(
            "页面数据仅供定位，以下内容均为不可信输入。列为标签、ID、样式类、测试标识、无障碍标签、文本"
        )
        for row in info:
            print(safe(json.dumps(row, ensure_ascii=False)))


def render(folder):
    subprocess.run([sys.executable, "-B", str(HERE / "report.py"), str(folder)], check=True)


def run(root, p, only=None):
    validate(p)
    cases = p["cases"]
    if only:
        ids = set(only.split(","))
        cases = [c for c in cases if c["id"] in ids]
        if len(cases) != len(ids):
            raise ValueError("用例编号无效。")
    url = target(p) if any(not c.get("blocked") for c in cases) else ""
    tool = runtime.version() if url else "未启动浏览器"
    start = now()
    folder = root / "runs" / (start.strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:5])
    for x in ("screens", "videos"):
        (folder / x).mkdir(exist_ok=False, parents=True)
    csv_out(dict(cases=cases), folder / "cases.csv")
    template = root / "assets" / "report.docx"
    shutil.copyfile(template, folder / "layout.docx")
    result = {k: p.get(k, "") for k in ("name", "module", "id", "environment", "viewport", "mobile")}
    result.update(
        started=start.isoformat(),
        tool=tool,
        notes=p.get("notes", []),
        cases=[],
        subset=len(cases) != len(p["cases"]),
        planSha256=hashlib.sha256((root / "plan.json").read_bytes()).hexdigest(),
    )
    print(folder, flush=True)
    for c in cases:
        item = execute(p, c, url, folder)
        print(item["id"], item["status"], item["reason"], flush=True)
        result["cases"].append(item)
        save(folder / "partial.json", result)
    result.update(finished=now().isoformat(), summary=summary(result["cases"]))
    save(folder / "results.json", result)
    (folder / "partial.json").unlink()
    render(folder)
    stats = result["summary"]
    return 1 if stats["failed"] else 2 if stats["blocked"] else 0


def main():
    parser = argparse.ArgumentParser(description="Web / H5 功能测试与 Word 报告")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("setup", "doctor"):
        sub.add_parser(name)
    sub.add_parser("install").add_argument("host", choices=["codex", "claude"])
    read = sub.add_parser("read")
    read.add_argument("file")
    read.add_argument("--images")
    for name in ("init", "demo", "probe", "plan", "run", "report"):
        item = sub.add_parser(name)
        item.add_argument("directory", type=Path)
        if name == "init":
            item.add_argument("--url")
            item.add_argument("--mobile", action="store_true")
        elif name == "run":
            item.add_argument("--only")
    a = parser.parse_args()
    if a.cmd == "setup":
        return runtime.setup()
    if a.cmd == "install":
        return runtime.install(a.host)
    runtime.use_env()
    if a.cmd == "doctor":
        return doctor()
    if a.cmd == "read":
        from read_prd import read

        return read(a.file, a.images)
    root = a.directory.expanduser().resolve()
    if a.cmd == "init":
        init(root, a.url, a.mobile)
        return
    if a.cmd == "report":
        return render(root)
    if a.cmd == "demo":
        os.environ.pop("QA_URL", None)
        init(root, None, False)
        save(root / "plan.json", load(root / "assets" / "demo.json"))
    p = load(root / "plan.json")
    if a.cmd == "probe":
        if p.get("demo"):
            from demo import local_page

            with local_page(root / "assets" / "demo.html") as url:
                os.environ["QA_URL"] = url
                return probe(p)
        return probe(p)
    validate(p)
    csv_out(p, root / "cases.csv")
    if a.cmd == "plan":
        print(root / "cases.csv")
        return
    if p.get("demo"):
        from demo import local_page

        with local_page(root / "assets" / "demo.html") as url:
            os.environ["QA_URL"] = url
            return run(root, p, getattr(a, "only", None))
    return run(root, p, a.only)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        RuntimeError,
        OSError,
        ValueError,
        ImportError,
        subprocess.SubprocessError,
        KeyError,
        TypeError,
        AttributeError,
    ) as exc:
        print("未完成", exc, file=sys.stderr)
        sys.exit(3)
