# HTTP JSON 接口验收

以下 qa 代表技能内的 `python3 scripts/qa.py`。仅 API 可用 `qa setup --api` 安装 Python 依赖，再用 `qa doctor --api` 核对环境。

## 从接口文档开始

1. 使用脱敏的本地 Swagger 2.0、OpenAPI 3.0 或 3.1 JSON / YAML（Apifox 可导出 OpenAPI）。执行 `qa import-api 新工程 接口文档.yaml`。导入不会发送请求。仅当目标是无参、无需认证的只读契约检查时，可加 `--ready-read` 生成符合条件的 GET / HEAD 步骤。没有标准文档时用 `qa init 新工程`，根据用户提供的 Markdown 或脱敏请求示例手写计划。
2. 按需求核对 plan.json。填写 name、module、environment、条件与依据，替换路径参数，核对版本前缀。检查 draft，补齐入参和期望后将它移入 steps 数组并删除 draft 和 blocked。没有把握时保留阻塞原因。不要把响应样例直接当唯一预期。为业务码、布尔类型、空值、边界和异常各补充适用的用例。
3. 每条 case 使用公共的 id、group、title、source、mode、expected，另设 driver 为 api。内置[演示计划](../assets/api-demo.json)展示完整格式。以下是静态步骤，可直接放进 steps 数组。

```json
{
  "action": "核对访客资格",
  "method": "GET",
  "path": "/eligibility/guest",
  "query": {"channel": "demo"},
  "expect": {
    "status": 200,
    "types": {"/eligible": "boolean"},
    "values": {"/code": 0, "/eligible": false},
    "schema": {"type":"object","required":["eligible"],"properties":{"eligible":{"type":"boolean"}}}
  }
}
```

4. 执行 `qa plan 新工程 --lock`。在当前环境将 QA_API_URL 设为用户指定的测试基址，包含必要路径前缀，无参数、片段或账号。也可在 plan.json 根节点填写非敏感 apiBase，环境变量优先。UI 的 QA_URL 独立生效。用 `qa run 新工程` 执行。不要将真实凭证写进命令、计划或聊天。
5. 不创建浏览器截图。查看报告的请求方法、路径、响应耗时、状态和断言明细。报告仅显示非敏感选定值，意外字符串等以类型和不匹配标志替代。仍须检查可分享性，包括接口路径、标题和预期。HTTP 状态或字段不符判失败。无法发起、缺权限、响应过大或网络异常判阻塞。locked 摘要用于识别意外更改，不能防止有写权限的人替换锁文件。环境变量不在摘要内。

## 规则和限制

- 路径以单个 / 开头，简单参数放 query，静态 JSON 请求体放 json。默认只允许 GET、HEAD、OPTIONS。POST、PUT、PATCH、DELETE 需显式开启，如已授权测试环境内的试算可用 `qa run 新工程 --only A03 --allow-write`。方法开关不保证业务无副作用。默认 HTTPX 每步独立，不共享会话，不跟随重定向，不继承系统代理。独立请求在 bearer 为 true 时从运行环境读取 QA_API_TOKEN，须显式提供 HTTPS 的 QA_API_URL。没有真实令牌时保留阻塞，不使用真实个人数据。
- status 必填。types 和 values 使用 JSON Pointer，如 /data/0/id，空字符串表示根。values 只比较标量，严格区分 false、0、"false" 和缺失值。types 支持 object、array、boolean、string、integer、number、null。需要 JSON 时解析失败判失败。无 JSON 的操作可只断言状态码。
- 支持常用 JSON Schema 结构约束、必填项、数组、枚举、数值上下界和组合条件。导入展开本文件内非循环引用。format 不做语义校验。外部引用、复杂约束、多成功状态、表单、文件、回调、跨用例传参需人工处理。不要把仅校验结构的用例当作完整业务验收。
- 测试工程内可用 `python3 engine/qa.py pytest . --junitxml ci.xml` 独立执行只读 API 用例，生成 JUnit XML。它会再次访问接口，跳过 UI。失败或阻塞都让 CI 不通过，沿用 pytest 退出码。需要 Word / HTML 时使用 run。复现演示故障使用 run --fault，pytest 默认运行正常版模拟服务。

## 同一个 API 用例内传递业务编号

前一步断言通过后按 capture 存入内存。下一步在 query 或 json 中用单独的对象引用，保留字符串或整数类型。以下数组放在 API 用例的 steps 中。

```json
[
  {"action":"查询列表","method":"GET","path":"/orders","expect":{"status":200,"types":{"/items/0/id":"string"}},"capture":{"orderId":"/items/0/id"}},
  {"action":"按编号核对详情","method":"GET","path":"/detail","query":{"id":{"$var":"orderId"}},"expect":{"status":200,"values":{"/available":true}}}
]
```

只选非敏感业务 ID。字段以 id 结尾，取值为 1 到 64 个英文字母、数字、下划线或连字符。不能引用未来步骤、跨用例使用或拼入 URL 路径。缺值会阻塞，自动提取的值不写入报告。query 会出现在服务端请求中，禁止传递令牌和个人标识。共享页面登录态按[角色验收](auth.md)操作。
