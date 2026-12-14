"""Use only temporary projects and a loopback HTTP server."""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1] / "skills/web-qa-report"
sys.path.insert(0, str(ROOT / "scripts"))
import api
import openapi
from plan import load, save, validate
from qa import check_lock


def cli(*args, code=0, **env):
    args = [str(i) for i in args]
    clean = {k: v for k, v in os.environ.items() if not k.startswith("QA_")}
    p = subprocess.run(
        [sys.executable, str(ROOT / "scripts/qa.py"), *args],
        env={**clean, **env},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert p.returncode == code, (p.returncode, p.stdout, p.stderr)


@pytest.fixture
def server():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, obj):
            requests.append((self.command, self.path))
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/another")
            self.end_headers()
            self.wfile.write(json.dumps(obj).encode())

        def do_GET(self):
            if self.path == "/redirect":
                return self.reply(302, None)
            self.reply(200, {"eligible": False, "extra": "never-export-raw"})

        def do_POST(self):
            amount = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["amount"]
            self.reply(200, {"fee": 0 if amount >= 99 else 8})

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as srv:
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{srv.server_port}", requests
        finally:
            srv.shutdown()
            thread.join()


def test_demo_fault_and_replay(tmp_path):
    cli("demo", tmp_path, "--api", "--fault", code=1)
    cli("run", tmp_path)
    runs = [load(x) for x in (tmp_path / "runs").glob("*/results.json")]
    assert len(runs) == 2 and len({r["planDigest"] for r in runs}) == 1
    assert sorted(r["summary"]["passed"] for r in runs) == [2, 3]
    assert all(r["summary"]["mock"] == 3 and r["locked"] for r in runs)
    c = next(r for r in runs if r["summary"]["failed"])["cases"][1]
    assert c["steps"][0]["actual"]["值 /eligible"] == "false"
    assert c["steps"][0]["expected"]["值 /eligible"] is False
    assert "JSON Schema" in c["reason"]
    cli("pytest", tmp_path, "--junitxml", tmp_path / "ci.xml")
    assert 'tests="3"' in (tmp_path / "ci.xml").read_text()
    cli("run", tmp_path, "--only", "A02")
    assert any(load(x)["subset"] for x in (tmp_path / "runs").glob("*/results.json"))


def test_import_reports_and_evidence(tmp_path, server):
    base, requests = server
    src = tmp_path / "spec.yaml"
    src.write_text("""
openapi: 3.0.3
servers: [{url: "https://unused.invalid"}]
paths:
  /check:
    get:
      responses:
        200:
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Reply'
components:
  schemas:
    Reply:
      type: object
      required: [eligible]
      properties:
        eligible: {type: boolean, example: "omit-input-example"}
""")
    work = tmp_path / "work"
    cli("import-api", work, src, "--ready-read")
    text = (work / "plan.json").read_text()
    assert "unused.invalid" not in text and "omit-input-example" not in text
    cli("plan", work, "--lock")
    cli("run", work, QA_API_URL=base)
    folder = next((work / "runs").iterdir())
    assert requests == [("GET", "/check")]
    assert "never-export-raw" not in (folder / "results.json").read_text()
    assert "JSON Schema" in (folder / "index.html").read_text()
    with ZipFile(folder / "功能测试报告.docx") as doc:
        assert b"GET /check" in doc.read("word/document.xml")
    cli("report", folder)
    evidence = load(folder / "results.json")
    del evidence["cases"][0]["steps"][0]["http"]["ms"]
    save(folder / "results.json", evidence)
    cli("report", folder, code=3)


def test_swagger_pending(tmp_path):
    item = {"responses": {"200": {"schema": {"$ref": "#/definitions/Result"}}}}
    spec = {
        "swagger": "2.0",
        "paths": {
            "/check": {"get": item},
            "/orders/{id}": {"get": item},
            "/orders": {"post": item},
            "/profile": {"get": dict(item, security=[{"auth": []}])},
        },
        "definitions": {"Result": {"type": "boolean"}},
    }
    save(tmp_path / "s.json", spec)
    cli("import-api", tmp_path / "suite", tmp_path / "s.json")
    cases = load(tmp_path / "suite/plan.json")["cases"]
    assert len(cases) == 4 and all(c["blocked"] for c in cases)
    assert cases[0]["draft"]["expect"]["schema"] == {"type": "boolean"}
    assert ["steps" in c for c in openapi.draft(spec, True)] == [True, False, False, False]


@pytest.mark.parametrize("ref", ["https://unused.invalid/test", "#/definitions/Test"])
def test_unresolved_or_circular_ref(ref):
    ref_obj = {"$ref": ref}
    with pytest.raises(ValueError):
        openapi.expand({"definitions": {"Test": ref_obj}}, ref_obj)


def test_write_and_redirect(server):
    base, requests = server
    case = load(ROOT / "assets/api-demo.json")["cases"][0]
    s = {
        "method": "POST",
        "path": "/quote",
        "action": "试算",
        "json": {"amount": 99},
        "expect": {"status": 200, "values": {"/fee": 0}},
    }
    case["steps"] = [s]
    assert api.execute(case, base)["status"] == "blocked" and not requests
    assert api.execute(case, base, True)["status"] == "passed"
    case["steps"] = [dict(method="GET", path="/redirect", action="检查", expect={"status": 200})]
    assert api.execute(case, base)["status"] == "failed"
    assert requests == [("POST", "/quote"), ("GET", "/redirect")]


@pytest.mark.parametrize(
    "obj,expected",
    [({"v": 0}, False), ({"v": "false"}, False), ({}, None), ({"v": "not-captured"}, "expected")],
)
def test_strict_values(obj, expected):
    want, got, _ = api.assertions({"status": 200, "values": {"/v": expected}}, 200, json.dumps(obj))
    assert not api.equal(got["值 /v"], want["值 /v"])
    assert "not-captured" not in str(got)


def test_pointer_and_types():
    expected, actual, _ = api.assertions(
        {"status": 200, "values": {"/a~1b/0/~0": None}, "types": {"/a~1b/0": "object"}},
        200,
        b'{"a/b":[{"~":null}]}',
    )
    assert expected == actual
    assert api.assertions({"status": 200, "types": {"/v": "string"}}, 200, b"bad")[1]["JSON"] is False


@pytest.mark.parametrize(
    "change",
    [
        {"path": "https://unused.invalid"},
        {"path": "//unused.invalid"},
        {"query": {"token": "do-not-log"}},
        {"expect": {"values": {"/x": False}}},
        {"expect": {"status": 200, "types": {"/password": "string"}}},
        {"expect": {"status": 200, "schema": {"$ref": "other"}}},
        {"expect": {"status": 200, "schema": {"typo": "object"}}},
    ],
)
def test_invalid_plan(change):
    p = load(ROOT / "assets/api-demo.json")
    p["cases"][0]["steps"][0].update(change)
    with pytest.raises(ValueError):
        validate(p)


def test_lock_and_v1(tmp_path):
    p = load(ROOT / "assets/demo.json")
    validate(p)
    check_lock(tmp_path, p, True)
    p["cases"][0]["expected"] = "changed"
    with pytest.raises(ValueError):
        check_lock(tmp_path, p, True)
