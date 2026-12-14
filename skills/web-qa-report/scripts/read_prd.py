"""Extract paragraphs and tables in reading order. Original files stay outside test packages."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile


def read_doc(path, scratch):
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(path)
    for i, p in enumerate(d.iter_inner_content(), 1):
        if isinstance(p, Paragraph):
            if p.text.strip():
                print(f"[块 {i}] {p.text.strip()}")
        elif isinstance(p, Table):
            for j, r in enumerate(p.rows, 1):
                print(
                    f"[表 {i} 行 {j}] "
                    + " | ".join(c.text.strip().replace("\n", " / ") for c in r.cells)
                )
    with ZipFile(path) as z:
        images = [p for p in z.namelist() if p.startswith("word/media/") and not p.endswith("/")]
        if images:
            print("内嵌图片或附件数量", len(images), "，请核对与验收相关的原图。", file=sys.stderr)
        if scratch:
            for i, p in enumerate(images, 1):
                suffix = Path(p).suffix.lower()
                if suffix not in {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}:
                    continue
                f = scratch / f"figure-{i:03}{suffix}"
                with f.open("xb") as out:
                    out.write(z.read(p))


def read(path, scratch=None):
    f = Path(path).expanduser().resolve(strict=True)
    scratch = Path(scratch).resolve() if scratch else None
    if scratch:
        scratch.mkdir(exist_ok=True, parents=True)
    ext = f.suffix.lower()
    if ext in [".docx", ".doc", ".rtf", ".wps", ".odt"]:
        with f.open("rb") as stream:
            signature = stream.read(4)
        if ext == ".docx" or (ext == ".doc" and signature == b"PK\x03\x04"):
            return read_doc(f, scratch)
        with tempfile.TemporaryDirectory() as tmp:
            app = os.getenv("QA_SOFFICE") or shutil.which("soffice") or shutil.which("libreoffice")
            if not app:
                app = next(
                    (
                        p
                        for p in [
                            Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
                            Path("C:/Program Files/LibreOffice/program/soffice.exe"),
                        ]
                        if p.exists()
                    ),
                    None,
                )
            if not app:
                raise RuntimeError(
                    "旧版 Word 需要 LibreOffice。可用 QA_SOFFICE 指定 soffice，或另存为 DOCX。"
                )
            subprocess.run(
                [
                    str(app),
                    "-env:UserInstallation=" + (Path(tmp) / "profile").as_uri(),
                    "--headless",
                    "--convert-to",
                    "docx",
                    "--outdir",
                    tmp,
                    str(f),
                ],
                stdout=subprocess.DEVNULL,
                timeout=90,
                check=True,
            )
            converted = next(Path(tmp).glob("*.docx"), None)
            if not converted:
                raise RuntimeError("LibreOffice 转换失败，请另存为 DOCX。")
            return read_doc(converted, scratch)
    if ext == ".pdf":
        from pypdf import PdfReader

        for i, p in enumerate(PdfReader(f).pages, 1):
            print(f"[第 {i} 页]", p.extract_text() or "无可提取文本，请查看原页图像。")
        return
    if ext in {".txt", ".md", ".csv", ".json", ".html"}:
        print(f.read_text(encoding="utf-8-sig"))
        return
    raise ValueError("请用文档对应的阅读工具或直接查看原图。")
