"""Local Swagger 2 / OpenAPI 3 draft generator. No server, sample values or credentials imported."""

import json
import re
import yaml

from api import METHODS, schema_for, check_path, validator
from plan import require


def parse(file):
    require(file.stat().st_size < 8_000_000, "接口文件过大，请按模块拆分")
    text = file.read_text(encoding="utf-8-sig")
    try:
        if text.lstrip().startswith("{"):
            spec = json.loads(text)
        else:
            require(
                not any(isinstance(x, yaml.tokens.AliasToken) for x in yaml.scan(text)),
                "请将 YAML 锚点展开后再导入",
            )
            spec = yaml.safe_load(text)
    except (yaml.YAMLError, json.JSONDecodeError, RecursionError):
        raise ValueError("无法读取 JSON / YAML") from None
    require(
        isinstance(spec, dict)
        and (
            str(spec.get("swagger")) == "2.0"
            or re.match(r"^3\.[01](?:\.|$)", str(spec.get("openapi", "")))
        )
        and isinstance(spec.get("paths"), dict),
        "需要 Swagger 2.0 或 OpenAPI 3.0/3.1",
    )
    return spec


def expand(spec, root):
    budget = 5000

    def visit(node, seen, depth=0):
        nonlocal budget
        budget -= 1
        require(budget > 0 and depth < 60, "结构过大或引用层级过深")
        if isinstance(node, list):
            return [visit(x, seen, depth + 1) for x in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            ref = node["$ref"]
            require(
                isinstance(ref, str)
                and ref.startswith("#/")
                and ref not in seen
                and not set(node) - {"$ref", "description", "summary"},
                "外部、循环或复合引用需人工处理",
            )
            obj = spec
            for token in ref[2:].split("/"):
                obj = obj[token.replace("~1", "/").replace("~0", "~")]
            return visit(obj, seen | {ref}, depth + 1)
        return {k: visit(v, seen, depth + 1) for k, v in node.items()}

    return visit(root, set())


def draft(spec, ready_read=False):
    cases = []
    for path, operations in spec["paths"].items():
        require(isinstance(operations, dict) and "$ref" not in operations, "请先展开路径引用")
        for method in METHODS:
            op = operations.get(method.lower())
            if not isinstance(op, dict):
                continue
            title = f"{method} {path}"
            c = dict(
                id=f"A{len(cases) + 1:03}",
                driver="api",
                group="接口契约",
                title=title,
                mode="live",
                source="接口文档 · " + title,
                expected="核对响应契约与需求",
                blocked="先核对测试数据、目标环境与业务预期，再移除 blocked",
            )
            cases.append(c)
            try:
                op = expand(spec, op)
                responses = {str(k): v for k, v in op["responses"].items()}
                codes = sorted(k for k in responses if re.fullmatch("2[0-9]{2}", k))
                require(len(codes) == 1, "需指定成功状态")
                code = codes[0]
                response = responses[code]
                expect = {"status": int(code)}
                if code not in ("204", "205") and method != "HEAD":
                    if "swagger" in spec:
                        source = response["schema"]
                    else:
                        content = response["content"]
                        source = next(
                            v["schema"]
                            for k, v in content.items()
                            if k.split(";")[0].strip() == "application/json"
                        )
                    schema = schema_for(source)
                    require(schema, "缺少响应约束")
                    validator(schema)
                    expect["schema"] = schema
                c["expected"] = f"HTTP {code}" + ("，响应符合文档结构" if "schema" in expect else "")
                # Keep candidates inert until the author supplies actual inputs and accepts expectations.
                c["draft"] = {"action": title, "method": method, "path": path, "expect": expect}
                check_path(path)
                params = operations.get("parameters", []) + op.get("parameters", [])
                if params or op.get("requestBody") or op.get("security", spec.get("security")):
                    c["blocked"] = "请按文档填写请求参数或认证配置并补充业务预期"
                elif ready_read and method in ("GET", "HEAD") and not op.get("deprecated"):
                    c["steps"] = [c.pop("draft")]
                    del c["blocked"]
            except (KeyError, IndexError, TypeError, ValueError, StopIteration, AttributeError):
                c["blocked"] = "请核对路径参数、文档引用、响应结构及业务规则"
    require(cases, "文档中未找到可识别的 HTTP 操作")
    return cases
