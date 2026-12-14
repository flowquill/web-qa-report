"""Role-scoped browser sessions. No credentials in plans or report artifacts."""

import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from browser import Browser, url_parts


def origin(url):
    if not url:
        raise RuntimeError("请通过 QA_URL 指定角色登录页面。")
    u = url_parts(url)
    if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost"):
        raise RuntimeError("登录要求 HTTPS，只有本机演示可用 HTTP。")
    port = u.port
    return f"{u.scheme}://{u.hostname}" + (
        f":{port}" if port != {"http": 80, "https": 443}[u.scheme] and port is not None else ""
    )


STATUS = r"""(cfg => {
 const visible = sel => !!sel && Array.from(document.querySelectorAll(sel)).some(e =>
 e.getClientRects().length && (!e.checkVisibility || e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})));
 if (cfg.origin && location.origin !== cfg.origin) return 'away';
 if (visible(cfg.login) || visible('input[type="password"],input[autocomplete="one-time-code"]')
 || /(?:^|[\/#])(login|signin|sign-in|sso)(?:[\/?#]|$)/i.test(location.pathname+location.hash)) return 'login';
 if (document.readyState === 'loading') return 'pending';
 if (!cfg.ready) return 'anonymous';
 if (cfg.others.some(visible)) return 'wrong';
 return visible(cfg.ready) ? 'ready' : 'pending';
})"""


def detect(b, cfg=None):
    return b.batch(["eval", STATUS + "(" + json.dumps(cfg or {}) + ")"])[0]["result"]


def anonymous_check(b):
    if detect(b) == "login":
        raise RuntimeError("检测到登录页，请配置角色并通过 --interactive 人工登录。")


class Cache:
    """Persist only opted-in, first-party cookies. No IdP storage or profile replay."""

    def __init__(self, root, url, role, config, domains):
        self.origin = origin(url)
        self.names = set(config.get("cookies", []))
        tag = json.dumps(
            [str(root.resolve()), self.origin, role, config, domains], sort_keys=True
        ).encode()
        self.binding = hashlib.sha256(tag).digest()
        self.path = Path.home() / ".cache" / "web-qa-report-auth" / (self.binding.hex() + ".enc")
        self.active = bool(self.names and os.getenv("QA_STATE_KEY"))

    def cipher(self):
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        except ImportError:
            raise RuntimeError("缺少加密组件，请执行 setup。") from None

        key = os.getenv("QA_STATE_KEY", "")
        if not re.fullmatch("[a-fA-F0-9]{64}", key):
            raise RuntimeError("QA_STATE_KEY 需由本机密钥管理器提供 64 位十六进制密钥。")
        return AESGCM(bytes.fromhex(key))

    def clear(self):
        self.path.unlink(missing_ok=True)

    def accepted(self, c):
        return (
            c.get("name") in self.names
            and c.get("domain") == url_parts(self.origin).hostname
            and not c.get("partitionKey")
            and (c.get("secure") or self.origin.startswith("http://"))
            and c.get("path", "").startswith("/")
            and c.get("value")
            and not c["value"].startswith("--")
            and (c.get("session") or c.get("expires", 0) > time.time())
        )

    def save(self, b):
        if not self.active:
            return
        cookies = [c for c in b.batch(["cookies", "get"])[0]["cookies"] if self.accepted(c)]
        if {c["name"] for c in cookies} != self.names or len(cookies) != len(self.names):
            self.clear()
            print("指定 Cookie 缺失、重复或不符合安全条件，仅本轮复用。", flush=True)
            return
        nonce = secrets.token_bytes(12)
        data = json.dumps([time.time(), cookies]).encode()
        blob = nonce + self.cipher().encrypt(nonce, data, self.binding)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
            f.write(blob)
        try:
            os.replace(f.name, self.path)
        finally:
            Path(f.name).unlink(missing_ok=True)

    def restore(self, b):
        if not self.active or not self.path.is_file():
            return False
        cipher = self.cipher()
        from cryptography.exceptions import InvalidTag

        blob = self.path.read_bytes()
        try:
            created, cookies = json.loads(cipher.decrypt(blob[:12], blob[12:], self.binding))
        except (InvalidTag, ValueError):
            raise RuntimeError("登录缓存校验失败，请核对本机密钥或用 forget-login 清除缓存。") from None
        if not 0 <= time.time() - created < 8 * 3600 or not all(map(self.accepted, cookies)):
            self.clear()
            return False
        commands = []
        for c in cookies:
            cmd = [
                "cookies",
                "set",
                c["name"],
                c["value"],
                "--url",
                self.origin + "/",
                "--path",
                c["path"],
            ]
            for field, opt in (("secure", "--secure"), ("httpOnly", "--http-only")):
                if c.get(field):
                    cmd.append(opt)
            if c.get("sameSite"):
                cmd.extend(["--same-site", c["sameSite"]])
            if not c.get("session"):
                cmd.extend(["--expires", int(c["expires"])])
            commands.append(cmd)
        b.batch(*commands)
        return True


class Sessions(ExitStack):
    def __init__(self, root, plan, url, interactive=False, share=False):
        super().__init__()
        self.root, self.plan, self.url = root, plan, url
        self.interactive, self.share = interactive, share
        self.live = {}
        self.failed = set()

    def cache(self, role):
        if role not in self.plan.get("roles", {}):
            raise RuntimeError("请指定计划中的角色别名。")
        return Cache(self.root, self.url, role, self.plan["roles"][role], self.plan.get("domains", []))

    def check(self, b, role, seconds=3, manual=False):
        cfg = self.plan["roles"][role]
        opts = dict(
            origin=origin(self.url),
            ready=cfg["ready"],
            login=cfg.get("login"),
            others=[v["ready"] for k, v in self.plan["roles"].items() if k != role],
        )
        end = time.monotonic() + seconds
        while True:
            try:
                state = detect(b, opts)
            except RuntimeError:
                state = "pending"
            if state == "ready":
                return True
            if time.monotonic() >= end or (not manual and state in ("login", "wrong", "away")):
                return False
            time.sleep(0.5 if manual else 0.2)

    def invalidate(self, role):
        self.live.pop(role, None)
        cache = self.cache(role)
        if cache.active:
            cache.clear()

    def guard(self, b, role):
        if not self.check(b, role):
            self.invalidate(role)
            raise RuntimeError("登录失效、角色不符或页面未就绪。已停止，请确认数据后单独复测。")

    def acquire(self, role):
        cache = self.cache(role)
        if role in self.failed:
            raise RuntimeError("本轮此角色登录未完成。")
        if role in self.live:
            b = self.live[role]
            b.open([])
            if self.check(b, role, 6):
                return b
            self.invalidate(role)
        if cache.active and cache.path.is_file():
            b = self.enter_context(Browser(self.plan, self.url))
            b.chrome = b.start()
            if cache.restore(b):
                b.open([])
                if self.check(b, role, 6):
                    self.live[role] = b
                    return b
                cache.clear()
        if not self.interactive:
            raise RuntimeError("无有效登录态，请用 --interactive 人工登录。")
        if cache.active:
            cache.cipher()
        self.failed.add(role)
        b = self.enter_context(Browser(self.plan, self.url))
        b.cmd.append("--headed")
        b.chrome = b.start()
        print(
            f"请在独立浏览器中以 {role} 登录并返回目标页面，等待最多 180 秒。请勿在聊天中输入凭证。",
            flush=True,
        )
        b.open([])
        if not self.check(b, role, 180, True):
            raise RuntimeError("人工登录超时或未找到对应角色标识。")
        cache.save(b)
        self.failed.remove(role)
        self.live[role] = b
        return b


FETCH = r"""(async cfg=>{
 if (location.origin!==cfg.origin || new URL(cfg.url).origin!==cfg.origin) return null;
 const start=performance.now();
 const res=await fetch(cfg.url,{mode:'same-origin',credentials:'same-origin',
 method:cfg.method,headers:{Accept:'application/json'},cache:'no-store',redirect:'error',signal:AbortSignal.timeout(15000)});
 const decoder=new TextDecoder();
 let body='',length=0;
 if (res.body){
   const reader=res.body.getReader();
   while(true){
    const {done,value}=await reader.read();
    if(done)break;
    length+=value.length;
    if(length>2000000){await reader.cancel();return null;}
    body+=decoder.decode(value,{stream:true});
   }
   body+=decoder.decode();
 }
 return {status:res.status,ms:Math.round(performance.now()-start),body,html:(res.headers.get('content-type')||'').includes('text/html')};
})"""


def shared_request(sessions, role, base, step, st):
    from urllib.parse import urlencode

    if not sessions or not sessions.share or not sessions.url:
        raise RuntimeError("角色接口需要页面地址和 --share-session，不会匿名重试。")
    if (
        origin(base) != origin(sessions.url)
        or step["method"] not in ("GET", "HEAD", "OPTIONS")
        or step.get("bearer")
    ):
        raise RuntimeError("浏览器会话仅可用于同源只读 API。")
    b = sessions.live.get(role) or sessions.acquire(role)
    url = base.rstrip("/") + step["path"]
    if step.get("query"):
        url += "?" + urlencode(
            {k: str(v).lower() if isinstance(v, bool) else v for k, v in step["query"].items()}
        )
    cfg = dict(origin=origin(base), url=url, method=step["method"])
    sessions.guard(b, role)
    result = b.batch(["eval", FETCH + "(" + json.dumps(cfg) + ")"])[0]["result"]
    if not result:
        raise RuntimeError("浏览器接口响应超限或来源不符。")
    st["http"].update(status=result["status"], ms=result["ms"])
    if result["status"] == 401 or result["html"]:
        sessions.invalidate(role)
        raise RuntimeError("登录状态失效或返回 HTML，已停止当前用例。")
    sessions.guard(b, role)
    return result["status"], result["body"]
