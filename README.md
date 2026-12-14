# Web QA Report 2.1

把需求、测试页面或接口文档交给编程助手。先确定验收条件，再通过真实浏览器或 HTTP 请求采集证据。输出可复跑工程、Word、离线 HTML、CSV 和 JSON。复跑时不需要模型。

| 场景 | 执行与证据 |
| --- | --- |
| Web / H5 | agent-browser 操作页面，逐步截图、核对页面与请求读数 |
| HTTP JSON | HTTPX 发起请求，核对 HTTP 状态、字段值、类型和 JSON Schema，记录耗时 |
| 同批验收 | UI 和 API 汇总到一套报告，同一接口用例可串联非敏感业务编号 |
| 登录与角色 | 人工登录、分角色隔离，按需在同源只读接口复用浏览器登录态 |

## 一行安装

先准备 Node.js 22.20+、npm、Git 和 Python 3.10+（需支持 venv 与 pip）。在终端执行以下命令，选择要使用的编程助手。

```bash
npx skills add flowquill/web-qa-report -g
```

也可以指定一个客户端直接安装。已有同名自定义版本时，请先备份，避免覆盖。

| 客户端 | 安装命令 |
| --- | --- |
| Codex | `npx skills add flowquill/web-qa-report -g -a codex -y` |
| Claude Code | `npx skills add flowquill/web-qa-report -g -a claude-code -y` |

已用 Skills CLI 全局安装公开版的用户运行 `npx skills update web-qa-report -g`。本地修改过模板的用户请先备份，使用对应分发包升级。旧工程自带引擎保持不变。

安装后新开会话。首次运行时，助手会检查环境并按需执行 `setup`，通过 pip 和 npm 安装运行库，并在缺少浏览器时下载 Chrome。需要网络、文件和终端权限。无需额外视觉模型密钥。

## 需要登录的页面

> $web-qa-report 根据附件需求验收测试环境的会员和店员权限。让我在独立窗口分别登录。核对两个角色能看到的内容，并用同一角色检查同源只读接口。按步骤截图，给我 Word 和 HTML 报告。

先配置角色专属页面标识。执行 `python3 scripts/qa.py run 工程 --interactive`，需要同源只读接口时加 `--share-session`。每个角色单独开窗，登录过程不截图，步骤中途失效会停止当前用例。默认只在当轮复用。经授权可开启最长 8 小时的本机加密 Cookie 缓存。详见[登录与角色配置](skills/web-qa-report/references/auth.md)及[接口参数传递](skills/web-qa-report/references/api.md)。

## 三分钟演示：HTTP 200 为什么也会失败？

在 Codex 中直接发送以下提示，Claude Code 用户把开头改成 `/web-qa-report`。

> $web-qa-report 跑一次内置的 UI 和 API 联合演示，先注入访客资格类型故障，再用同一份锁定计划复跑正常服务。给我两轮报告，指出哪条断言发现了问题。

也可从源码目录 `skills/web-qa-report` 手动运行。第一条测试故意返回退出码 1，仍会生成报告。请逐条执行。

```bash
python3 scripts/qa.py setup
python3 scripts/qa.py demo ../qa-example --combined --fault
python3 scripts/qa.py run ../qa-example
```

两轮都只访问本机模拟服务。第一轮接口返回 HTTP 200 和字符串 `"false"`，与约定的布尔值 `false` 不符。预期 4 条通过、1 条失败。第二轮改回正常模拟响应，计划不变，预期 5 条通过。各有 4 张 UI 截图。

## 只测试接口

> $web-qa-report 根据附件需求和 OpenAPI 文件，针对我指定的测试环境设计接口用例。先列出业务规则和断言，锁定计划后只执行授权的只读请求。缺数据的用例标为阻塞，生成 Word 和 HTML。

支持本地 Swagger 2.0 和 OpenAPI 3.0 / 3.1 JSON、YAML，包括 Apifox 导出的 OpenAPI。助手补齐业务断言。CLI 最小示例只做契约检查，无需浏览器。先将 QA_API_URL 设为获授权的测试基址。

```bash
python3 scripts/qa.py setup --api
python3 scripts/qa.py import-api ../api-check ./openapi.yaml --ready-read
# 先审阅生成的 plan.json 和用例表，补齐数据、环境和业务预期
python3 scripts/qa.py plan ../api-check --lock
python3 scripts/qa.py run ../api-check
```

导入命令不发送请求。无参数、无需认证且响应结构可解析的 GET / HEAD 可直接生成步骤，其余保留草案。计划锁用于检测意外变更。CI 可另用 `python3 scripts/qa.py pytest ../api-check --junitxml ci.xml` 重跑只读接口。详见[接口与证据规则](skills/web-qa-report/references/api.md)。

## 只测试页面

在 Codex 中发送以下内容。Claude Code 用户将开头换成 `/web-qa-report`。

> $web-qa-report 请自检并运行内置运费演示，生成 Word 和 HTML 报告，告诉我每条用例的实测结果。

演示会在本地临时启动页面，结束后自动关闭。两条用例共包含四个截图步骤。

| 输入金额 | 验收预期 |
| --- | --- |
| 98.99 元 | 显示运费 8 元 |
| 99.00 元 | 显示免运费 |

## 测自己的页面

附上需求文档，替换下方的测试地址。支持 DOCX、文本型 PDF、Markdown 等格式，旧版 DOC 可通过 LibreOffice 转换。

> $web-qa-report 根据附件需求测试 http://localhost:5173 。请覆盖正例、反例和边界条件，逐步截图，区分实测、模拟与阻塞，生成 Word、HTML 和可复跑工程。不要改动业务代码或发起真实交易。

每个工程的 `plan.json` 保存操作与断言，每次执行在 `runs/` 内新建批次。检查 `cases.csv`、`screens/`、`results.json`、`index.html` 和 `功能测试报告.docx`。支持用例级录像，需安装 ffmpeg。

**结果判定**　UI 步骤须有截图，API 步骤须有 HTTP 证据。所有断言匹配才算通过。断言不符记为失败，环境不可达、缺少测试账号或未能取证记为阻塞。模拟结果只说明模拟条件下的页面行为。

## 不调用模型复跑

进入生成的测试工程根目录，在新机器上先执行一次 `python3 engine/qa.py setup`。已有依赖时直接运行

```bash
python3 engine/qa.py run .
```

可追加 `--only F01,F02` 只测指定编号。退出码 0 表示通过，1 表示有失败，2 表示无失败但有阻塞，3 表示工具或环境错误。

只测试已获授权的页面。使用脱敏数据，在分享前复核截图和读数。不要把账号、密钥、私有地址或实际测试结果提交到公开仓库。涉及认证或真实写操作时，先确认测试权限和数据隔离。

[安装与运行环境](skills/web-qa-report/references/setup.md) · [用例与断言格式](skills/web-qa-report/references/plan.md) · [完整演示计划](skills/web-qa-report/assets/demo.json) · [Skills CLI](https://github.com/vercel-labs/skills)
