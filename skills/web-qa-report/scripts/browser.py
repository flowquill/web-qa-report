"""Session-scoped agent-browser adapter. Only built-in page probes may evaluate JS."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from runtime import cli


def url_parts(value):
    u = urlsplit(value)
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username is not None
        or u.password is not None
        or re.search(r"[\s,\\*]", u.netloc)
    ):
        raise ValueError("需要一个不含账号密码的 HTTP(S) 测试地址。")
    return u


def equal(a, b):
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
    return type(a) == type(b) and a == b


def safe(s):
    s = re.sub(r"https?://\S+", "[链接]", str(s))
    s = re.sub(r"(?<!\d)1\d{10}(?!\d)|[\w.+-]+@[\w.-]+\.[\w-]+", "[已遮盖]", s)
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)


def clean(x):
    if isinstance(x, list):
        return [clean(i) for i in x]
    if isinstance(x, str):
        return safe(x)[:450]
    if x is None or type(x) in (int, bool, float):
        return x
    raise ValueError("请只采集标量或标量列表。")


# No JS in plans. Filter hidden UI when checking what a user can see.
PROBE = r"""(fields => {
 const shown=e=>e.getClientRects().length>0 && (e.checkVisibility ?
    e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) : getComputedStyle(e).visibility!=='hidden');
 return Object.fromEntries(Object.entries(fields).map(([key,f])=>{
    const all=Array.from(document.querySelectorAll(f.selector)), vis=all.filter(shown), el=vis[0];
    const v=()=>{
       switch(f.get||'text'){
         case 'count': return all.length;
         case 'visible':return !!vis.length;
         case 'texts': return vis.map(e=>e.innerText.trim());
         case 'visibleCount':return vis.length;
       }
       if (!el) throw Error('No visible element');
       if (vis.length!==1) throw Error('Ambiguous selector');
       switch(f.get||'text'){
         case 'text':return el.innerText.trim();
         case 'value':if(el.type==='password')throw Error('Protected field');return el.value;
         case 'enabled':return !el.matches(':disabled,[aria-disabled="true"]');
         case 'checked':return el.checked;
         case 'attr':return el.getAttribute(f.name);
         case 'css':return getComputedStyle(el).getPropertyValue(f.name);
       }
       throw Error('Unknown property');
    };
    const result=v();if(result===undefined)throw Error('Missing reading');
    return [key,result];
 }));
})"""
MASK = r"""(sels=>{
 const style=document.createElement('style');
 style.id='__webqa_private__';
 style.textContent=sels.map(s=>s+','+s+' * { visibility:hidden!important; opacity:0!important }').join('\n');
 document.documentElement.append(style);
 return sels.every(s=>Array.from(document.querySelectorAll(s)).every(e=>getComputedStyle(e).visibility==='hidden' && getComputedStyle(e).opacity==='0'));
})"""


class Browser:
    def __init__(self, plan, url):
        self.p = plan
        self.url = url
        self.sid = "qa-" + uuid4().hex[:12]
        domains = [url_parts(url).hostname] + plan.get("domains", [])
        if not all(re.fullmatch(r"[A-Za-z0-9.-]+", d) for d in domains):
            raise ValueError("域名请逐项填写，禁止通配符。")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENT_BROWSER_", "QA_"))}
        self.env.update(
            AGENT_BROWSER_SESSION=self.sid,
            AGENT_BROWSER_ALLOWED_DOMAINS=",".join(domains),
            AGENT_BROWSER_DEFAULT_TIMEOUT="6500",
            AGENT_BROWSER_NO_COLOR="1",
        )
        if not cli():
            raise RuntimeError("缺少 agent-browser。请执行 setup。")
        # Darwin limits socket paths to 103 bytes. Isolate sessions even with a long home path.
        short_dir = "/tmp" if os.name == "posix" and os.access("/tmp", os.W_OK) else None
        self.temp = tempfile.TemporaryDirectory(prefix="wqa-", dir=short_dir)
        if os.name == "posix":
            self.env["AGENT_BROWSER_SOCKET_DIR"] = self.temp.name
        self.env["AGENT_BROWSER_IDLE_TIMEOUT_MS"] = "120000"
        self.config = Path(self.temp.name) / "settings.json"
        self.config.write_text("{}", encoding="utf-8")
        self.cmd = [cli(), "--config", str(self.config), "--session", self.sid]

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        try:
            subprocess.run(
                self.cmd + ["close"], env=self.env, cwd=self.temp.name, timeout=15, capture_output=True
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            self.temp.cleanup()

    def batch(self, *cmds):
        if not cmds:
            return []
        args = [[str(x) for x in c] for c in cmds]
        try:
            r = subprocess.run(
                self.cmd + ["--json", "batch", "--bail", "--omit-command"],
                env=self.env,
                cwd=self.temp.name,
                input=json.dumps(args),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            rows = json.loads(r.stdout)
        except (ValueError, subprocess.TimeoutExpired, OSError) as e:
            raise RuntimeError("浏览器超时或未返回有效数据。请用 doctor 检查依赖和浏览器。") from e
        if not isinstance(rows, list):
            raise RuntimeError("agent-browser 未完成。请核对版本、域名和浏览器安装。")
        for i, row in enumerate(rows):
            if not row.get("success"):
                cmd = args[i][0]
                raise RuntimeError(f"第 {i + 1} 条 {cmd} 未完成，请检查元素、页面状态或环境。")
        if r.returncode or len(rows) != len(cmds):
            raise RuntimeError("浏览器批处理未完成。")
        return [x.get("result", {}) for x in rows]

    def start(self):
        seq = [["open", "about:blank"], ["eval", "navigator.userAgent"]]
        if self.p.get("mobile"):
            seq.append(["set", "device", "iPhone 12"])
        seq.append(["set", "viewport", *self.p["viewport"], 1])
        return self.batch(*seq)[1]["result"].split("Chrome/")[-1].split(" ")[0]

    def open(self, routes):
        rows = []
        for rule in routes:
            action = (
                ["--abort"]
                if rule.get("abort")
                else ["--body", json.dumps(rule["body"], ensure_ascii=False)]
            )
            rows.append(["network", "route", rule["pattern"], *action])
        self.batch(*rows, ["network", "requests", "--clear"], ["open", self.url])

    def screenshot(self, path):
        sels = ['input[type="password"]', 'input[autocomplete="one-time-code"]', *self.p.get("mask", [])]
        try:
            ok = self.batch(["eval", MASK + "(" + json.dumps(sels) + ")"])[0]["result"]
            if ok is not True:
                raise RuntimeError("页面不允许遮盖敏感字段，已取消截图。")
            self.batch(["screenshot", path])
            from PIL import Image

            with Image.open(path) as im:
                im.verify()
        finally:
            self.batch(["eval", "document.getElementById('__webqa_private__')?.remove();true"])

    def observe(self, read):
        fields = {
            k: {a: v for a, v in f.items() if a in ("selector", "get", "name")}
            for k, f in read.items()
            if "selector" in f
        }
        vals = (
            self.batch(["eval", PROBE + "(" + json.dumps(fields) + ")"])[0]["result"] if fields else {}
        )
        for key, f in read.items():
            if "request" not in f:
                continue
            path = f["request"]
            net = self.batch(["network", "requests", "--filter", path])[0]["requests"]
            matched = [
                r
                for r in net
                if urlsplit(r["url"]).path == path
                and (not f.get("method") or f["method"] == r["method"])
            ]
            if f["get"] == "count":
                vals[key] = len(matched)
            elif not matched:
                raise RuntimeError("未观测到要求的请求。")
            elif f["get"] == "status":
                vals[key] = matched[-1].get("status")
            else:
                try:
                    vals[key] = json.loads(matched[-1]["postData"])[f["name"]]
                except (KeyError, TypeError, ValueError):
                    raise RuntimeError("请求缺少指定 JSON 字段。")
        if set(vals) != set(read):
            raise RuntimeError("未获取所有读数。")
        return vals


def execute(plan, c, url, folder, sessions=None):
    from contextlib import nullcontext
    from login import anonymous_check

    role = c.get("role")
    item = {
        k: c[k]
        for k in ("id", "group", "title", "source", "expected", "mode", "precondition", "kind", "role")
        if k in c
    }
    item.update(
        status="blocked", steps=[], plannedSteps=len(c.get("steps", [])), reason=c.get("blocked", "")
    )
    if item["reason"]:
        return item
    recording = False
    try:
        if role and not sessions:
            raise RuntimeError("需要角色会话")
        with nullcontext(sessions.acquire(role)) if role else Browser(plan, url) as b:
            item["chrome"] = b.chrome if role else b.start()

            def verify():
                if role:
                    sessions.guard(b, role)
                elif not plan.get("demo"):
                    anonymous_check(b)

            if c.get("video"):
                vid = "videos/" + c["id"] + ".mp4"
                if shutil.which("ffmpeg") and not plan.get("mask"):
                    try:
                        b.batch(["record", "start", folder / vid, "--fps", "12", "--cursor"])
                        recording = True
                    except RuntimeError:
                        pass
                if not recording:
                    item["warning"] = "录像未启动，请检查 ffmpeg、浏览器及遮盖配置。"
            try:
                for n, s in enumerate(c["steps"], 1):
                    st = dict(
                        action=s["action"],
                        seq=n,
                        expected={k: f["expect"] for k, f in s["read"].items()},
                        actual={},
                        image=None,
                        ok=False,
                    )
                    item["steps"].append(st)
                    rel = f"screens/{c['id']}-{n:02}.png"
                    path = folder / rel
                    if path.exists():
                        raise RuntimeError("截图已存在，请使用新批次目录。")
                    try:
                        if n == 1 and not role:
                            b.open(c.get("routes", []))
                        verify()
                        for action in s.get("do", []):
                            b.batch(action)
                            verify()
                        values = b.observe(s["read"])
                        verify()
                        st["actual"] = {k: clean(v) for k, v in values.items()}
                        if any(not equal(v, st["actual"][k]) for k, v in values.items()):
                            raise RuntimeError("读数过长或触发隐私遮盖。请改用短小的非敏感字段。")
                        bad = [k for k, v in values.items() if not equal(v, st["expected"][k])]
                    finally:
                        try:
                            verify()
                            b.screenshot(folder / rel)
                            verify()
                            st["image"] = rel
                        except Exception:
                            (folder / rel).unlink(missing_ok=True)
                            if role:
                                st["actual"] = {}
                                raise
                    if not st["image"]:
                        raise RuntimeError("未得到有效的步骤截图。")
                    if bad:
                        item.update(
                            status="failed", reason=f"步骤 {n} 与预期不符，涉及" + "、".join(bad)
                        )
                        break
                    st["ok"] = True
                else:
                    item["status"] = "passed"
            finally:
                if recording:
                    try:
                        b.batch(["record", "stop"])
                        if (folder / vid).stat().st_size < 128:
                            raise ValueError()
                        item["video"] = vid
                    except Exception:
                        item["warning"] = "未取得有效录像。"
    except (RuntimeError, ValueError, KeyError, TypeError, OSError, ImportError) as e:
        item.update(
            status="blocked",
            reason=str(e) if isinstance(e, RuntimeError) else "无法执行，检查页面、依赖和用例配置。",
        )
    return item
