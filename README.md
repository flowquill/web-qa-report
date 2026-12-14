# Web QA Report

给编程助手一份需求和一个 Web / H5 测试地址，得到可复跑的用例、逐步截图，以及 Word 和离线 HTML 功能测试报告。

助手负责理解需求、查找元素和设计断言。[agent-browser](https://github.com/vercel-labs/agent-browser) 驱动浏览器，本地 Python 脚本比较实际读数、统计结果、生成报告。保存工程后，回归测试无需再次调用模型。

## 一行安装

先准备 Node.js 22.20+、npm、Git 和 Python 3.10+（需支持 venv 与 pip）。在终端执行以下命令，选择要使用的编程助手。

```bash
npx skills add wenbin2448/web-qa-report -g
```

也可以指定一个客户端直接安装。已有同名自定义版本时，请先备份，避免覆盖。

| 客户端 | 安装命令 |
| --- | --- |
| Codex | `npx skills add wenbin2448/web-qa-report -g -a codex -y` |
| Claude Code | `npx skills add wenbin2448/web-qa-report -g -a claude-code -y` |

安装后新开会话。首次运行时，助手会检查环境并按需执行 `setup`，通过 pip 和 npm 安装运行库，并在缺少浏览器时下载 Chrome。需要网络、文件和终端权限。无需额外视觉模型密钥。

## 第一次使用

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

**结果判定**　只有步骤读数符合预期且取得截图才算通过。断言不符记为失败，环境不可达、缺少测试账号或未能取证记为阻塞。模拟结果只说明模拟条件下的页面行为。

## 不调用模型复跑

进入生成的测试工程根目录，在新机器上先执行一次 `python3 engine/qa.py setup`。已有依赖时直接运行

```bash
python3 engine/qa.py run .
```

可追加 `--only F01,F02` 只测指定编号。退出码 0 表示通过，1 表示有失败，2 表示无失败但有阻塞，3 表示工具或环境错误。

只测试已获授权的页面。使用脱敏数据，在分享前复核截图和读数。不要把账号、密钥、私有地址或实际测试结果提交到公开仓库。涉及认证或真实写操作时，先确认测试权限和数据隔离。

[安装与运行环境](skills/web-qa-report/references/setup.md) · [用例与断言格式](skills/web-qa-report/references/plan.md) · [完整演示计划](skills/web-qa-report/assets/demo.json) · [Skills CLI](https://github.com/vercel-labs/skills)
