import csv
import json
import re

from browser import url_parts


def save(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def string(v):
    return isinstance(v, str) and v.strip()


def strings(v):
    return isinstance(v, list) and all(string(s) for s in v)


def scalar(v):
    return v is None or type(v) in (int, str, bool, float)


def validate(p, probe=False):
    require(
        set(p)
        <= {
            "name",
            "id",
            "module",
            "environment",
            "url",
            "viewport",
            "mobile",
            "notes",
            "mask",
            "domains",
            "cases",
            "demo",
            "apiBase",
            "roles",
        },
        "计划有未知字段",
    )
    require(
        type(p.get("demo", False)) == bool and not (p.get("demo") and p.get("url")),
        "仅演示计划可以启用 demo，且不能设置 url",
    )
    for k in ["domains", "mask", "notes"]:
        require(strings(p.get(k, [])), k + " 应为文本数组")
    require(type(p.get("mobile", False)) == bool, "mobile 使用布尔值")
    vp = p.get("viewport")
    require(
        isinstance(vp, list) and len(vp) == 2 and all(type(i) == int and 240 <= i <= 4096 for i in vp),
        "viewport 需要宽、高两个整数",
    )
    if p.get("url"):
        u = url_parts(p["url"])
        require(not u.query and not re.search("[?=]", u.fragment), "带参数的地址请通过 QA_URL 传入。")
    if "apiBase" in p:
        from api import check_base

        require(not p.get("demo"), "演示禁止设置外部地址")
        check_base(p["apiBase"])
    roles = p.get("roles", {})
    require(isinstance(roles, dict) and not (p.get("demo") and roles), "演示禁用角色，roles 需要对象")
    markers = set()
    for role, cfg in roles.items():
        require(
            re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,31}", role)
            and isinstance(cfg, dict)
            and set(cfg) <= {"ready", "login", "cookies"},
            "角色配置无效",
        )
        require(
            string(cfg.get("ready"))
            and cfg["ready"].strip() not in markers
            and ("login" not in cfg or string(cfg["login"])),
            "每个角色需要独有的 ready 选择器",
        )
        markers.add(cfg["ready"].strip())
        cookies = cfg.get("cookies", [])
        require(
            strings(cookies) and all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,99}", k) for k in cookies),
            "cookies 仅填本站 Cookie 名称",
        )
    if probe:
        return
    for k in ("name", "module", "environment"):
        require(string(p.get(k)), "请填写 " + k)
    require(isinstance(p.get("cases"), list) and p["cases"], "请添加用例。")
    ids = set()
    for c in p["cases"]:
        for k in ("id", "group", "title", "source", "expected", "mode"):
            require(string(c.get(k)), "用例缺少 " + k)
        cid = c["id"]
        require(
            set(c)
            <= {
                "id",
                "group",
                "title",
                "source",
                "expected",
                "precondition",
                "kind",
                "mode",
                "steps",
                "video",
                "routes",
                "driver",
                "draft",
                "role",
                "blocked",
            },
            cid + " 存在未知字段，请核对计划格式",
        )
        require(isinstance(c.get("routes", []), list), cid + " routes 需为数组")
        require(isinstance(c.get("precondition", ""), str), cid + " precondition 需为文本")
        require(
            re.fullmatch(r"[A-Za-z0-9][\w-]{0,31}", cid, re.ASCII) and cid.lower() not in ids,
            "无效或重复的编号 " + cid,
        )
        ids.add(cid.lower())
        require(c["mode"] in ("live", "mock"), cid + " 请指定 live 或 mock")
        require(c.get("kind", "需求") in ("需求", "补充", "待确认"), cid + " 分类错误")
        require(
            not c.get("video") or (c.get("video") is True and not p.get("mask")),
            cid + " 遮盖字段时禁止录像",
        )
        driver = c.get("driver", "ui")
        require(driver in ("api", "ui"), cid + " 未知执行方式")
        require(not p.get("demo") or c["mode"] == "mock", "演示必须标记为模拟")
        require("draft" not in c or (driver == "api" and c.get("blocked")), "请核对并移除草案")
        require(
            driver == "ui" or not (c.get("routes") or c.get("video")), "API 用例不使用页面拦截或录像"
        )
        if "role" in c:
            require(
                c["role"] in roles and not c.get("video") and not c.get("routes"),
                cid + " 请指定已定义角色，登录用例禁用录像与拦截",
            )
        if c.get("blocked"):
            require(string(c["blocked"]), cid + " 缺少阻塞说明")
            require(not c.get("steps"), cid + " 阻塞用例仅填写 blocked，移除 steps")
            continue
        require(c.get("kind") != "待确认", cid + " 请使用 blocked 标记待确认项")
        for rule in c.get("routes", []):
            require(
                c["mode"] == "mock"
                and string(rule.get("pattern"))
                and (("body" in rule) != bool(rule.get("abort"))),
                cid + " 拦截必须标 mock，指定 body 或 abort",
            )
        require(isinstance(c.get("steps"), list) and c["steps"], cid + " 缺少步骤")
        defined = set()
        for s in c["steps"]:
            if driver == "api":
                from api import validate_step

                validate_step(s, defined)
                if "role" in c:
                    require(
                        not s.get("bearer") and s["method"] in ("GET", "HEAD", "OPTIONS"),
                        "共享浏览器登录态仅支持只读接口，不能混用 bearer",
                    )
                continue
            require(
                string(s.get("action")) and isinstance(s.get("read"), dict) and s["read"],
                cid + " 每步需包含 action 和 read",
            )
            require(set(s) <= {"action", "do", "read"}, cid + " 步骤有未识别的字段")
            require(isinstance(s.get("do", []), list), cid + " do 必须是动作数组")
            for cmd in s.get("do", []):
                require(
                    isinstance(cmd, list)
                    and cmd
                    and cmd[0]
                    in {
                        "click",
                        "tap",
                        "press",
                        "check",
                        "uncheck",
                        "hover",
                        "select",
                        "scroll",
                        "scrollintoview",
                        "fill",
                        "type",
                        "keyboard",
                        "wait",
                        "reload",
                        "back",
                        "forward",
                    },
                    cid + " 不支持的操作",
                )
                require(
                    all(type(x) in (str, int) and not str(x).startswith("--") for x in cmd),
                    cid + " 禁止自由命令选项",
                )
                if cmd[0] == "wait":
                    require(
                        len(cmd) == 2 and (type(cmd[1]) == str or 0 <= cmd[1] <= 15000),
                        cid + " wait 需指定一个条件",
                    )
                if cmd[0] == "keyboard":
                    require(len(cmd) == 3 and cmd[1] == "type", cid + " 键盘仅支持 type")
            for key, f in s["read"].items():
                require(string(key) and isinstance(f, dict) and "expect" in f, cid + " 缺少预期")
                require(
                    set(f) <= {"selector", "request", "method", "get", "name", "expect"},
                    cid + " 未知读数字段",
                )
                exp = f["expect"]
                require(
                    scalar(exp) or (isinstance(exp, list) and all(scalar(i) for i in exp)),
                    cid + " expect 使用标量或数组",
                )
                op = f.get("get", "text")
                if "request" in f:
                    require(
                        "selector" not in f
                        and f["request"].startswith("/")
                        and op in ("count", "status", "field"),
                        cid + " 无效的请求条件",
                    )
                else:
                    require(
                        string(f.get("selector"))
                        and op
                        in (
                            "count",
                            "texts",
                            "text",
                            "visible",
                            "visibleCount",
                            "checked",
                            "enabled",
                            "css",
                            "attr",
                            "value",
                        ),
                        cid + " 无效的 DOM 条件",
                    )
                if op in ("attr", "css", "field"):
                    require(
                        string(f.get("name"))
                        and not re.search(
                            "passw|auth|token|cookie|secret|mobile|phone|email|^value$", f["name"], re.I
                        ),
                        cid + " 需要非敏感字段名",
                    )


def csv_out(p, path):
    def cell(s):
        s = str(s)
        return "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s

    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "编号",
                "模块",
                "用例",
                "执行方式",
                "角色",
                "分类",
                "依据",
                "环境",
                "前置条件",
                "操作步骤",
                "预期结果",
                "阻塞原因",
            ]
        )
        for c in p["cases"]:
            steps = "\n".join(f"{i}. {s['action']}" for i, s in enumerate(c.get("steps", []), 1))
            w.writerow(
                list(
                    map(
                        cell,
                        [
                            c["id"],
                            c["group"],
                            c["title"],
                            c.get("driver", "ui").upper(),
                            c.get("role", ""),
                            c.get("kind", "需求"),
                            c["source"],
                            "模拟" if c["mode"] == "mock" else "实测",
                            c.get("precondition", ""),
                            steps,
                            c["expected"],
                            c.get("blocked", ""),
                        ],
                    )
                )
            )


def summary(items):
    return {
        "planned": len(items),
        **{k: sum(c["status"] == k for c in items) for k in ("passed", "failed", "blocked")},
        "mock": sum(c["mode"] == "mock" and c["status"] != "blocked" for c in items),
        "screenshots": sum(bool(s.get("image")) for c in items for s in c["steps"]),
    }
