# 安装、试跑与团队共享

进入包含 SKILL.md 的 web-qa-report 目录。通过 skills add 安装时，助手首次使用会检查本机依赖。准备 Python 3.10+、Node.js 22 和 npm，首次安装需能访问 Python、npm 及浏览器下载源。下列命令在 macOS、Linux 使用 python3，Windows 可用 python。无须额外视觉模型密钥。Chrome 运行环境和目标站点须在本机可达。

## 2.1 版本

在已通过 Skills CLI 全局安装公开版的机器执行 `npx skills update web-qa-report -g`。有同名自定义模板时请先备份并使用对应分发包，避免覆盖模板。旧工程自带的 engine 仍按原版本运行。新工程用新版创建。通过 `python3 scripts/qa.py --version` 确认版本。需要人工登录、角色隔离或同源会话时请阅读[登录说明](auth.md)。仅独立 HTTPX 接口可用 `python3 scripts/qa.py setup --api` 安装 Python 依赖，无需安装浏览器。详情见[接口验收](api.md)。

## 从源代码手动安装

已经用 `npx skills add` 安装的用户无需再次安装。如需手动补齐依赖，运行 `python3 scripts/qa.py setup`。

| 使用方式 | 在 web-qa-report 内执行 |
| --- | --- |
| Codex 本地版 | `python3 scripts/qa.py install codex` |
| Claude Code 本地版 | `python3 scripts/qa.py install claude` |
| 其他可执行终端命令的助手，或仅命令行 | `python3 scripts/qa.py setup` |

安装命令会先处理依赖和浏览器检查，再复制技能到用户的 `~/.agents/skills/web-qa-report` 或 `~/.claude/skills/web-qa-report`。不会覆盖已存在的同名目录。打开新会话后可分别用 `$web-qa-report` 或 `/web-qa-report`。其他助手可直接让它阅读解压目录的 SKILL.md 并按步骤执行。纯聊天环境无法代替本机的浏览器和终端。使用公司资料前请确认所选助手允许处理这些数据。

## 不接业务环境先试跑

```sh
python3 scripts/qa.py doctor
python3 scripts/qa.py demo ../web-qa-demo
```

首次演示使用一个空目录，启动临时的本地运费页面。检查 98.99 元收取 8 元、99 元免运费。预期 2 条通过、4 张截图。执行后服务自动关闭。打开输出批次的 index.html 和 功能测试报告.docx，再用下列命令复跑。

```sh
python3 ../web-qa-demo/engine/qa.py run ../web-qa-demo
```

## 交给助手做新需求

> 请使用 web-qa-report，按附件的需求说明书测试我提供的测试环境地址。逐步截图，导出用例表、Word 和 HTML 报告。区分模拟与真实联调，无法执行的标阻塞。不要发生真实交易。

换成自己的需求文件和测试地址。需要测试账号、角色或验证码时按实际环境补齐。首次设计由 AI 助手或测试人员完成，CLI 负责读取文档和执行确定的计划。CLI 不调用模型，也不直接把任意需求转换为可靠用例。

## 交给同事或 CI 复跑

分享经过审核的工程内的 plan.json、plan.lock（如有）、engine、assets 和 run.command 或 run.cmd。移除测试地址、个人信息和密钥，另一台机器用 QA_URL 指定测试地址。在该工程根目录执行

```sh
python3 engine/qa.py setup
python3 engine/qa.py run .
```

后续只需第二条命令。用 `--only F01,F02` 复测部分用例。用 `python3 engine/qa.py report runs/批次名` 从已有结果重建 Word 与 HTML，不会重测。模板须保留 assets/report.docx 内原有分节、表格和段落顺序。可以调整页眉、页脚与样式。换用其他结构的 Word 模板时需适配 scripts/report.py。

## 依赖与分发

- 运行库单独安装在用户缓存 `~/.cache/web-qa-report/v2`，可用 WEB_QA_HOME 设定缓存根目录。优先复用 agent-browser 0.45.0，缺少时在缓存内通过 npm 安装。本机未准备好 Chrome 时尝试下载。Linux 缺失系统库时参照 [agent-browser 安装说明](https://github.com/vercel-labs/agent-browser#installation)。
- 旧版 .doc 可安装 LibreOffice 并让 soffice 位于 PATH，或用 QA_SOFFICE 指定可执行文件。也可另存为 .docx。可选录像需要 ffmpeg。
- 建议在团队私有仓库维护 web-qa-report 源目录，按版本分发。不要把原始需求、账号、浏览器状态、运行结果或内部模板放入公开仓库。只安装来自可信来源且已审阅的技能与执行脚本。
- 目录格式参照 [Agent Skills](https://agentskills.io/specification)。官方说明见 [Codex](https://developers.openai.com/codex/skills/) 和 [Claude Code](https://code.claude.com/docs/en/skills)。
