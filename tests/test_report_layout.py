"""Document layout regressions using isolated local screenshot fixtures."""

import json
from pathlib import Path
import shutil
import subprocess
import sys

from docx import Document
from PIL import Image


def test_pairs_stay_with_case(tmp_path):
    skill = Path(__file__).resolve().parents[1] / "skills/web-qa-report"
    shutil.copyfile(skill / "assets/report.docx", tmp_path / "layout.docx")
    (tmp_path / "screens").mkdir()
    cases = []
    for case_id, count in (("A", 3), ("B", 1)):
        steps = []
        for n in range(1, count + 1):
            image = f"screens/{case_id}-{n:02}.png"
            Image.new("RGB", (100, 180), (n * 50, ord(case_id), 0)).save(tmp_path / image)
            steps.append(
                dict(
                    seq=n,
                    image=image,
                    action=f"{case_id} action {n}",
                    ok=True,
                    actual={"n": n},
                    expected={"n": n},
                )
            )
        cases.append(
            dict(
                id=case_id,
                group="layout",
                title=case_id,
                mode="mock",
                source="fixture",
                status="passed",
                expected="match",
                steps=steps,
                reason="",
                plannedSteps=count,
            )
        )
    data = dict(
        name="layout",
        id="local",
        module="test",
        environment="local",
        tool="test",
        viewport=[100, 180],
        subset=False,
        planSha256="0" * 64,
        notes=[],
        cases=cases,
        started="2026-01-01T12:00:00+00:00",
        finished="2026-01-01T12:01:00+00:00",
        summary=dict(planned=2, passed=2, failed=0, blocked=0, mock=2, screenshots=4),
    )
    (tmp_path / "results.json").write_text(json.dumps(data), encoding="utf-8")
    subprocess.run([sys.executable, str(skill / "scripts/report.py"), str(tmp_path)], check=True)
    doc = Document(tmp_path / "功能测试报告.docx")
    tables = [t for t in doc.tables if t._tbl.xpath(".//w:drawing")]
    assert len(doc.inline_shapes) == 4
    assert [len(t.columns) for t in tables] == [2, 1, 1]
    for table, names in zip(tables, (["A-01", "A-02"], ["A-03"], ["B-01"])):
        for col, label in enumerate(names):
            assert len(table.cell(1, col)._tc.xpath(".//w:drawing")) == 1
            assert label in table.cell(2, col).text
