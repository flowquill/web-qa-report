"""HTTP contract checks. Only persist assertion readouts, never raw HTTP traffic."""

import json
import math
import os
import re
import time
from urllib.parse import unquote

import httpx
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from browser import equal, safe, url_parts
from plan import require, string

METHODS = ("GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE")
TYPES = ("object", "array", "null", "boolean", "integer", "number", "string")
PRIVATE = re.compile(
    r"password|passwd|token|cookie|authorization|secret|api.?key|phone|mobile|email|credential|身份证|手机号",
    re.I,
)
MISSING = object()


def check_path(path):
    require(
        string(path)
        and path.startswith("/")
        and not path.startswith("//")
        and not re.search(r"[\s?#\\{}]", path)
        and not re.search(r"[\s\\?#]", unquote(path))
        and safe(unquote(path)) == unquote(path)
        and not set(unquote(path).split("/")) & {".", ".."},
        "接口路径须为已填参的相对路径，查询参数写入 query",
    )


def check_base(base):
    u = url_parts(base)
    require(
        not u.query and not u.fragment and not re.search(r"[\s\\?#]", base), "API 地址不能包含参数或片段"
    )
    return u


def check_data(x):
    if isinstance(x, dict):
        for key, value in x.items():
            require(string(key) and not PRIVATE.search(key), "请求只使用非敏感测试字段")
            check_data(value)
    elif isinstance(x, list):
        for value in x:
            check_data(value)
    elif isinstance(x, str):
        require(x == safe(x) and not x.lower().startswith("bearer "), "请使用脱敏的测试数据")
    elif isinstance(x, float):
        require(math.isfinite(x), "无效数值")


def schema_for(node):
    # Fail closed on unsupported constraints instead of quietly deleting them.
    require(isinstance(node, dict), "需核对响应结构")
    result = {}
    for k, v in node.items():
        if k in (
            "title",
            "description",
            "default",
            "example",
            "examples",
            "externalDocs",
            "deprecated",
            "nullable",
            "readOnly",
        ) or k.startswith("x-"):
            continue
        if k in (
            "type",
            "required",
            "enum",
            "const",
            "minimum",
            "maximum",
            "minLength",
            "maxLength",
            "minItems",
            "maxItems",
            "uniqueItems",
            "minProperties",
            "maxProperties",
            "multipleOf",
        ):
            result[k] = v
        elif k == "properties":
            result[k] = {name: schema_for(child) for name, child in v.items()}
        elif k in ("items", "additionalProperties", "not"):
            result[k] = v if type(v) is bool else schema_for(v)
        elif k in ("allOf", "anyOf", "oneOf"):
            result[k] = [schema_for(child) for child in v]
        elif k == "format":
            # Keep the structural type. Formats are annotations in this subset.
            continue
        else:
            raise ValueError("响应约束需人工转换")
    if node.get("nullable"):
        require("type" in result, "nullable 需要类型")
        result = {"anyOf": [result, {"type": "null"}]}
    return result


def validator(schema):
    # Only fully expanded schemas. No network lookups, including nested dialect changes.
    def local(node):
        if isinstance(node, dict):
            require(not any(k.startswith("$") for k in node), "只接受已展开的本地响应结构")
            for v in node.values():
                local(v)
        elif isinstance(node, list):
            for v in node:
                local(v)

    local(schema)
    try:
        Draft202012Validator.check_schema(schema)
    except (SchemaError, TypeError, ValueError):
        raise ValueError("响应结构不符合 JSON Schema") from None
    return Draft202012Validator(schema)


def bind(value, available, values=None):
    if isinstance(value, dict):
        if "$var" in value:
            name = value["$var"]
            if set(value) != {"$var"} or not isinstance(name, str) or name not in available:
                raise ValueError("变量必须来自本用例前序步骤")
            return values[name] if values is not None else 0
        return {k: bind(v, available, values) for k, v in value.items()}
    if isinstance(value, list):
        return [bind(v, available, values) for v in value]
    return value


def capture(s, body, variables):
    if not s.get("capture"):
        return
    try:
        doc = json.loads(body, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        raise RuntimeError("无法从响应提取业务编号。") from None
    for name, ptr in s["capture"].items():
        v = lookup(doc, ptr)
        if (
            type(v) not in (str, int)
            or not re.fullmatch("[A-Za-z0-9_-]{1,64}", str(v))
            or safe(str(v)) != str(v)
        ):
            raise RuntimeError("业务编号缺失或格式不符，已停止传参。")
        variables[name] = v


def validate_step(s, defined=None):
    defined = set() if defined is None else defined
    fields = s.get("capture", {})
    require(isinstance(fields, dict), "capture 应为变量与字段路径的映射")
    for name, ptr in fields.items():
        require(
            re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,31}", name)
            and name not in defined
            and isinstance(ptr, str)
            and re.fullmatch(r"(?:/[A-Za-z0-9_-]+)*/[A-Za-z0-9_-]*[Ii][Dd]", ptr)
            and not PRIVATE.search(name + " " + ptr)
            and not re.search(
                "session|auth|csrf|jwt|(?:^|/| )sid(?:$|/| )|openid|unionid", name + " " + ptr, re.I
            ),
            "仅提取非敏感业务 ID，变量名不得重复",
        )
    q = bind(s.get("query", {}), defined)
    if "json" in s:
        bind(s["json"], defined)
    defined.update(fields)

    require(
        set(s) <= {"action", "method", "path", "query", "json", "expect", "bearer", "capture"}
        and string(s.get("action"))
        and s.get("method") in METHODS,
        "非法 API 步骤",
    )
    check_path(s.get("path"))
    require(type(s.get("bearer", False)) is bool, "bearer 只能为布尔值")

    require(
        isinstance(q, dict) and all(type(x) in (str, int, bool, float) for x in q.values()),
        "query 使用简单键值对",
    )
    check_data(q)
    if "json" in s:
        require(s["method"] not in METHODS[:3], "GET、HEAD、OPTIONS 不携带 JSON")
        check_data(s["json"])
    spec = s.get("expect")
    require(
        isinstance(spec, dict)
        and set(spec) <= {"status", "values", "types", "schema"}
        and type(spec.get("status")) is int
        and 100 <= spec["status"] <= 599,
        "API 需要明确的 HTTP 状态码",
    )
    for group in ("types", "values"):
        rules = spec.get(group, {})
        require(isinstance(rules, dict), "字段校验需使用 JSON Pointer 映射")
        for ptr, v in rules.items():
            require(
                isinstance(ptr, str)
                and (ptr == "" or ptr.startswith("/"))
                and not re.search("~(?![01])", ptr)
                and not PRIVATE.search(ptr),
                "使用非敏感 JSON Pointer，如 /data/0/id",
            )
            if group == "types":
                require(v in TYPES, "未知 JSON 类型")
            else:
                require(v is None or type(v) in (str, bool, int, float), "仅比较标量字段")
                check_data(v)
    if "schema" in spec:
        require(isinstance(spec["schema"], dict) and spec["schema"], "需要有效响应结构")
        require(schema_for(spec["schema"]) == spec["schema"], "请使用支持的结构关键字")
        validator(spec["schema"])


def lookup(data, ptr):
    for token in ptr.split("/")[1:]:
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(data, dict) and key in data:
            data = data[key]
        elif isinstance(data, list) and re.fullmatch(r"0|[1-9][0-9]{0,8}", key) and int(key) < len(data):
            data = data[int(key)]
        else:
            return MISSING
    return data


def typename(v):
    if v is MISSING:
        return "缺失"
    return {
        int: "integer",
        float: "number",
        bool: "boolean",
        str: "string",
        list: "array",
        dict: "object",
        type(None): "null",
    }[type(v)]


def reject_constant(_):
    raise ValueError("无效的 JSON 数字")


def assertions(spec, status, body):
    expected = {"HTTP": spec["status"]}
    actual = {"HTTP": status}
    if len(spec) == 1:
        return expected, actual, ""
    try:
        doc = json.loads(body, parse_constant=reject_constant)
        # Reject overflows such as 1e999.
        json.dumps(doc, allow_nan=False)
    except (ValueError, RecursionError):
        expected["JSON"] = True
        actual["JSON"] = False
        return expected, actual, "响应不是合法 JSON"
    for ptr, typ in spec.get("types", {}).items():
        name = "类型 " + (ptr or "$")
        expected[name] = typ
        real = typename(lookup(doc, ptr))
        actual[name] = "number" if real == "integer" and typ == "number" else real
    for ptr, want in spec.get("values", {}).items():
        name = "值 " + (ptr or "$")
        expected[name] = want
        val = lookup(doc, ptr)
        if (
            equal(val, want)
            or val is None
            or type(val) is bool
            or (type(val) in (int, float) and abs(val) < 10**8)
            or (type(val) is str and val in ("true", "false"))
        ):
            actual[name] = val
        else:
            # A structured marker can never pass a scalar comparison, even with a missing null.
            actual[name] = {"读数": typename(val), "匹配": False}
    detail = ""
    if "schema" in spec:
        expected["JSON Schema"] = True
        err = next(validator(spec["schema"]).iter_errors(doc), None)
        actual["JSON Schema"] = err is None
        if err is not None:
            # Use the template path only. Messages and instance paths can contain personal data.
            detail = "结构不符 /" + "/".join(map(str, err.absolute_schema_path))[:120]
    return expected, actual, detail


def evidence_ok(s):
    http = s.get("http") or {}
    return (
        not s.get("image")
        and http.get("method") in METHODS
        and string(http.get("path"))
        and http["path"].startswith("/")
        and type(http.get("ms")) is int
        and http["ms"] >= 0
        and type(http.get("status")) is int
        and 100 <= http["status"] <= 599
        and http["status"] == s["actual"].get("HTTP")
        and "HTTP" in s["expected"]
    )


def request(base, step, allow_write, st, demo=False, sessions=None, role=None):
    method = step["method"]
    if not base:
        raise RuntimeError("缺少 QA_API_URL 或 apiBase")
    u = check_base(base)
    if method not in METHODS[:3] and not allow_write:
        raise RuntimeError("未启用写请求，请确认隔离环境和授权后使用 --allow-write")
    if role:
        from login import shared_request

        return shared_request(sessions, role, base, step, st)
    headers = {"Accept": "application/json"}
    if step.get("bearer"):
        token = os.getenv("QA_API_TOKEN")
        if demo or not token or u.scheme != "https" or base != os.getenv("QA_API_URL"):
            raise RuntimeError("认证需要环境变量 QA_API_TOKEN 和显式 HTTPS QA_API_URL，演示禁用")
        headers["Authorization"] = "Bearer " + token
    kwargs = {"json": step["json"]} if "json" in step else {}
    start = time.monotonic()
    try:
        with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
            with client.stream(
                method,
                base.rstrip("/") + step["path"],
                params=step.get("query"),
                headers=headers,
                **kwargs,
            ) as response:
                body = bytearray()
                for block in response.iter_bytes():
                    body.extend(block)
                    if len(body) > 2_000_000 or time.monotonic() - start > 20:
                        raise RuntimeError("响应超过 2 MB 或读取超时")
                st["http"].update(
                    status=response.status_code, ms=round((time.monotonic() - start) * 1000)
                )
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError, ValueError, OSError):
        raise RuntimeError("请求未完成，请核对地址、网络、证书和超时") from None
    return response.status_code, body


def execute(c, base, allow_write=False, demo=False, sessions=None):
    variables = {}
    item = {
        k: c[k]
        for k in (
            "id",
            "group",
            "title",
            "source",
            "expected",
            "mode",
            "precondition",
            "kind",
            "driver",
            "role",
        )
        if k in c
    }
    item.update(
        status="blocked", steps=[], plannedSteps=len(c.get("steps", [])), reason=c.get("blocked", "")
    )
    for n, step in enumerate(c.get("steps", []), 1):
        st = dict(
            action=step["action"],
            seq=n,
            image=None,
            ok=False,
            expected={"HTTP": step["expect"]["status"]},
            actual={},
            http={"method": step["method"], "path": step["path"]},
        )
        item["steps"].append(st)
        try:
            resolved = dict(step)
            for field in ("query", "json"):
                if field in step:
                    resolved[field] = bind(step[field], variables, variables)
            status, body = request(base, resolved, allow_write, st, demo, sessions, c.get("role"))
            expected, actual, note = assertions(step["expect"], status, body)
        except (ValueError, KeyError, TypeError, OSError, ImportError):
            item["reason"] = "请核对接口地址、变量和登录配置。"
            break
        except RuntimeError as e:
            item["reason"] = str(e)
            break
        st.update(expected=expected, actual=actual)
        bad = [k for k, v in expected.items() if not equal(v, actual[k])]
        if bad:
            item.update(
                status="failed",
                reason=f"步骤 {n} 未通过：" + "、".join(bad) + ("，" + note if note else ""),
            )
            break
        try:
            capture(step, body, variables)
        except RuntimeError as exc:
            item["reason"] = str(exc)
            break
        st["ok"] = True
    else:
        if item["steps"]:
            item["status"] = "passed"
    return item
