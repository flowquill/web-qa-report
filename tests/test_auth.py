"""Loopback-only authentication fixtures. No external accounts or secrets."""

import json
import os
import secrets
import sys
import threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1] / "skills/web-qa-report"
sys.path.insert(0, str(ROOT / "scripts"))
import api, qa, login
from plan import save, validate, load


@pytest.fixture
def site():
    state = {"logins": ["member", "staff"], "calls": [], "expired": False}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            cookie = self.headers.get("Cookie", "")
            who = next((r for r in ("member", "staff") if "session=mock-only-" + r in cookie), "")
            if state["expired"]:
                who = ""
            if self.path.startswith("/favicon"):
                self.send_error(404)
                return
            if self.path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                if not who and state["logins"]:
                    who = state["logins"].pop(0)
                    self.send_header(
                        "Set-Cookie", "session=mock-only-" + who + "; HttpOnly; Path=/; SameSite=Lax"
                    )
                self.end_headers()
                html = """<html lang="zh"><meta charset="utf-8"><style>body{background:#ecf2fa;color:#193354;font:18px system-ui;padding:60px}main{background:white;padding:40px;border-radius:20px;max-width:520px}small{color:#166c68}h1{font-size:30px}</style><main><small>LOCAL DEMO · 本机模拟数据</small>"""
                if who:
                    html += f"""<h1 id="{who}">{"会员" if who == "member" else "店员"}工作台</h1><p>本次登录的测试角色为 {who}</p><button onclick="document.body.innerHTML='<input type=password>'">模拟过期</button>"""
                else:
                    html += "<input type=password>"
                self.wfile.write(html.encode())
                return
            state["calls"].append((who, self.path))
            self.send_response(200 if who and self.path != "/expired" else 401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {"id": "sample-X12", "ok": who == "member" and self.path == "/detail?id=sample-X12"}
                ).encode()
            )

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        t = threading.Thread(target=http.serve_forever, daemon=True)
        t.start()
        try:
            yield "http://127.0.0.1:" + str(http.server_port), state
        finally:
            http.shutdown()
            t.join()


def project(root, url):
    p = qa.init(root, url, False)
    roles = {r: dict(ready="#" + r, cookies=["session"]) for r in ("member", "staff")}
    p.update(
        name="登录与角色隔离验收",
        module="用户工作台",
        environment="本机模拟服务",
        roles=roles,
        apiBase=url,
        viewport=[850, 500],
        notes=["本机模拟站点自动分配测试身份，未连接真实登录平台。"],
    )
    for i, (role, text) in enumerate([("member", "会员"), ("staff", "店员")], 1):
        p["cases"].append(
            dict(
                id="U0" + str(i),
                group="角色隔离",
                title=text + "登录后的页面",
                source="模拟角色规则",
                expected="只显示" + text + "工作台",
                role=role,
                mode="mock",
                steps=[
                    dict(
                        action="核对当前角色专属标题",
                        read={"标题": dict(selector="h1", expect=text + "工作台")},
                    )
                ],
            )
        )
    p["cases"].append(
        dict(
            id="A01",
            group="登录态共享",
            title="会员查询业务明细",
            source="模拟接口约定",
            expected="会员会话有效，按上一步返回的编号查到明细",
            driver="api",
            role="member",
            mode="mock",
            steps=[
                dict(
                    action="查询业务编号",
                    method="GET",
                    path="/list",
                    capture={"orderId": "/id"},
                    expect={"status": 200, "types": {"/id": "string"}},
                ),
                dict(
                    action="按编号查询会员明细",
                    method="GET",
                    path="/detail",
                    query={"id": {"$var": "orderId"}},
                    expect={"status": 200, "values": {"/ok": True}},
                ),
            ],
        )
    )
    save(root / "plan.json", p)
    validate(p)
    qa.check_lock(root, p, True)
    return p


def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("QA_STATE_KEY", secrets.token_hex(32))
    monkeypatch.setattr(login.Path, "home", classmethod(lambda cls: tmp_path))
    for k in ("QA_API_URL", "QA_URL"):
        monkeypatch.delenv(k, raising=False)
    # Use real Chrome, headless on CI. The fixture serves an automatic fake sign-in.
    if not os.environ.get("TEST_HEADED"):
        original = login.Browser.start

        def start(b):
            if "--headed" in b.cmd:
                b.cmd.remove("--headed")
            return original(b)

        monkeypatch.setattr(login.Browser, "start", start)
    original_check = login.Sessions.check
    monkeypatch.setattr(
        login.Sessions,
        "check",
        lambda self, b, role, seconds=3, manual=False: original_check(
            self, b, role, min(seconds, 5), manual
        ),
    )


def test_roles_and_replay(site, tmp_path, monkeypatch):
    isolated(monkeypatch, tmp_path)
    url, state = site
    root = tmp_path / "suite"
    p = project(root, url)
    with login.Sessions(root, p, url, True, True) as sessions:
        assert qa.run(root, p, sessions=sessions) == 0
        assert sessions.live["member"].sid != sessions.live["staff"].sid
        assert state["calls"] == [("member", "/list"), ("member", "/detail?id=sample-X12")]
        cache = sessions.cache("member")
        assert cache.path != sessions.cache("staff").path
        assert (
            cache.path
            != login.Cache(
                root, url.replace("127.0.0.1", "localhost"), "member", p["roles"]["member"], []
            ).path
        )
        assert b"mock-only" not in cache.path.read_bytes()
        if os.name == "posix":
            assert cache.path.stat().st_mode & 0o077 == 0
    folder = next((root / "runs").iterdir())
    assert load(folder / "results.json")["summary"]["screenshots"] == 2
    for f in folder.rglob("*"):
        if f.is_file():
            data = f.read_bytes()
            if f.suffix == ".docx":
                with ZipFile(f) as z:
                    data = b"".join(z.read(i) for i in z.namelist())
            assert all(
                x not in data for x in [b"mock-only", b"sample-X12", os.environ["QA_STATE_KEY"].encode()]
            )
    with login.Sessions(root, p, url, False, True) as sessions:
        assert qa.run(root, p, sessions=sessions) == 0
        state["expired"] = True
        with pytest.raises(RuntimeError, match="interactive"):
            sessions.acquire("member")
        assert not cache.path.exists()
        assert sessions.cache("staff").path.exists()
    state.update(expired=False, logins=["member"])
    with login.Sessions(root, p, url, True, True) as sessions:
        c = dict(
            p["cases"][0],
            steps=[
                dict(
                    action="过期",
                    do=[["click", "button"]],
                    read={"标题": dict(selector="h1", expect="会员工作台")},
                )
            ],
        )
        (tmp_path / "screens").mkdir()
        item = qa.execute(p, c, url, tmp_path, sessions)
        assert item["status"] == "blocked" and not item["steps"][0]["image"]
        assert not cache.path.exists()
    # One evidence folder per run. A blocked case must never delete earlier proof.
    assert (folder / "screens/U01-01.png").exists()


def test_fail_closed(site, tmp_path, monkeypatch):
    isolated(monkeypatch, tmp_path)
    url, state = site
    root = tmp_path / "suite"
    p = project(root, url)
    case = p["cases"][2]
    assert api.execute(case, url)["status"] == "blocked"
    with login.Sessions(root, p, url, False, True) as sessions:
        assert (
            api.execute(case, url.replace("127.0.0.1", "localhost"), sessions=sessions)["status"]
            == "blocked"
        )
        assert qa.run(root, p, sessions=sessions) == 2
        assert state["calls"] == [] and len(state["logins"]) == 2
    state["logins"] = []
    with login.Browser(p, url) as b:
        b.start()
        b.open([])
        with pytest.raises(RuntimeError, match="登录页"):
            login.anonymous_check(b)


@pytest.mark.parametrize(
    "field", ["video", "duplicate", "unknown", "bearer", "write", "sensitive", "forward"]
)
def test_validation(field, tmp_path):
    p = project(tmp_path / "suite", "http://127.0.0.1")
    ui, _, a = p["cases"]
    step = a["steps"][0]
    if field == "video":
        ui.update(video=True)
    if field == "duplicate":
        p["roles"]["staff"]["ready"] = "#member"
    if field == "unknown":
        ui.update(role="other")
    if field == "bearer":
        step["bearer"] = True
    if field == "write":
        step["method"] = "POST"
    if field == "sensitive":
        step["capture"]["orderId"] = "/sessionId"
    if field == "forward":
        step["query"] = {"id": {"$var": "orderId"}}
    with pytest.raises(ValueError):
        validate(p)


def test_no_persistence_and_expired_api(site, tmp_path, monkeypatch):
    isolated(monkeypatch, tmp_path)
    monkeypatch.delenv("QA_STATE_KEY")
    url, state = site
    p = project(tmp_path / "suite", url)
    case = p["cases"][2]
    case["steps"][0]["path"] = "/expired"
    with login.Sessions(tmp_path, p, url, True, True) as sessions:
        item = api.execute(case, url, sessions=sessions)
        assert item["status"] == "blocked"
        assert state["calls"] == [("member", "/expired")]
        assert not sessions.live and not sessions.cache("member").path.exists()


def test_wrong_role_and_origin(tmp_path):
    p = project(tmp_path / "suite", "http://127.0.0.1")
    with login.Sessions(tmp_path, p, "https://demo.invalid") as sessions:

        class B:
            def batch(self, *args):
                return [{"result": "wrong"}]

        with pytest.raises(RuntimeError, match="角色不符"):
            sessions.guard(B(), "member")
    with pytest.raises(RuntimeError, match="HTTPS"):
        login.origin("http://demo.invalid")


def test_cache_tamper_and_ttl(tmp_path, monkeypatch):
    isolated(monkeypatch, tmp_path)
    cache = login.Cache(tmp_path, "https://demo.invalid", "member", {"cookies": ["session"]}, [])

    class B:
        def batch(self, *args):
            assert args[0][1] == "get"
            return [
                {
                    "cookies": [
                        dict(
                            domain="demo.invalid",
                            secure=True,
                            session=True,
                            name="session",
                            path="/",
                            value="dummy",
                        )
                    ]
                }
            ]

    cache.save(B())
    data = cache.path.read_bytes()
    cache.path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    with pytest.raises(RuntimeError, match="校验失败"):
        cache.restore(B())
    cache.path.write_bytes(data)
    later = login.time.time() + 8 * 3600 + 10
    monkeypatch.setattr(login.time, "time", lambda: later)
    assert not cache.restore(B()) and not cache.path.exists()


def test_capture_missing_and_nested():
    v = {}
    with pytest.raises(RuntimeError, match="业务编号"):
        api.capture({"capture": {"id": "/id"}}, "{}", v)
    api.capture({"capture": {"order": "/id"}}, '{"id":19}', v)
    assert api.bind({"items": [{"id": {"$var": "order"}}]}, v, v) == {"items": [{"id": 19}]}
