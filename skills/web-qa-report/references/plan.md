# 设计可复跑的页面测试计划

页面用例的 driver 可省略或写 ui。需要 API 时参考[接口验收](api.md)，不同用例可放在同一 cases 列表内。

从 `init` 写出的 `plan.json` 开始，保留根字段。`assets/demo.json` 是完整演示，只有演示工程才使用 `demo: true`。

| 字段 | 如何填写 |
| --- | --- |
| name、id、module、environment | 功能名称、需求编号、模块、明确的环境名称。无编号可留空 |
| url、domains | http 或 https 测试页。带参数的链接用 QA_URL。默认只放行目标主机。检查 CDN 和接口域名后逐项填入 domains，不带协议、路径、端口或通配符 |
| mobile、viewport | H5 设备模拟与宽高，例如 `[390,844]`。匿名用例各用独立会话，同一登录角色复用浏览器 |
| mask、notes | CSS 遮盖选择器列表和报告范围说明列表。默认遮盖密码和一次性验证码框。遮盖只作用于截图，无法保证覆盖 iframe、画布和动态内容，使用脱敏测试数据 |
| roles | 可选。每个角色使用独有的就绪选择器，在对应的用例中指定 role。详见[登录说明](auth.md) |
| cases | 用例数组。严格 JSON，不支持注释或脚本。仅运行自己设计或已审阅的计划 |

## 可执行用例

```json
{
  "id": "F01",
  "title": "满额时免运费",
  "group": "运费计算",
  "source": "结算规则第 2 条",
  "precondition": "本机演示环境",
  "kind": "需求",
  "mode": "mock",
  "expected": "商品金额为 99 元时显示免运费",
  "steps": [
    {
      "action": "填写商品金额 99 元",
      "do": [["wait", "#amount"], ["fill", "#amount", "99"]],
      "read": {"输入金额": {"selector": "#amount", "get": "value", "expect": "99"}}
    },
    {
      "action": "点击计算运费，检查运费提示",
      "do": [["click", "#calculate"]],
      "read": {"结果": {"selector": "#shipping", "expect": "免运费"}}
    }
  ]
}
```

- `id` 唯一，以字母或数字开头，最长 32 字符，可含横线和下划线。`mode` 必填，`live` 表示实际目标环境，`mock` 表示使用了模拟页面、模拟数据或接口。`kind` 取需求、补充、待确认。阻塞用例保留元数据，用 `"blocked":"缺少该角色的测试账号"` 替换整个 steps，待确认项同样处理。
- `do` 默认为空，首步自动打开页面。填命令数组，每项形如 `["click","#search"]`。支持 click、tap、fill、type、press、check、uncheck、hover、select、scroll、scrollintoview、keyboard type、wait、reload、back、forward。不要放 shell、JS、CLI 选项或会话引用。优先等待独立的就绪信号，如 `["wait","[data-state=ready]"]`，不要等待目标预期文本以免把缺陷误判为超时。
- `read` 的键使用简短业务名称。每项必须给出 `expect`，比较严格区分数字、字符串和布尔值，列表按顺序比较。单元素默认读可见的 text。可选 value、checked、enabled、attr、css、visible、visibleCount、texts（可见文本数组）、count（包含隐藏元素）。attr 和 css 配 name。验证“不出现”使用 visible 与 false，先验证页面已加载。找不到单个目标或匹配多项会阻塞，避免误判。
- 也可用 `{"request":"/api/quote","method":"POST","get":"count","expect":1}`。自打开页面起累计，精确匹配 URL 的路径部分，包含同路径的不同来源请求。status 读最后一次状态码，field 额外配 name 读取最后一次请求的非敏感顶层 JSON 字段。请求完成后再检查。无需保存请求体或 Cookie。
- `routes` 位于用例上，如 `[{"pattern":"**/api/quote","body":{"fee":0}}]` 或 `[{"pattern":"**/api/submit","abort":true}]`。仅在 mock 下使用。匹配规则并不能保证拦截所有写操作，涉及资金优先用完全隔离的本地环境。
- 用户明确需要且页面全程无敏感信息时，可在用例加 `"video":true`。需要 ffmpeg，不能与 mask 并用。录像不会套用截图遮盖。若失败在报告中提示。
- 计划无法表达的验证项写清原因，归入阻塞。严禁根据假设补造证据。

## 复核

运行结果在工程 `runs/时间-批次号/`。退出码 0 表示全部通过，1 表示存在失败，2 表示无失败但有阻塞，3 表示环境或工具错误。首个失败步骤后停止该条，后续用例继续执行。已判定通过率只以通过与失败之和为分母。`results.json` 保存实际取值、步骤编号、计划摘要和截图相对路径。`index.html` 已嵌入截图，视频随 videos 目录分发。Word 采用该批次的 layout.docx，可从结果重建，无需访问页面。

同一用例内的页面步骤按执行顺序两两并排，最后单独一步居中。Word 每组另起一页，网页在窄屏上改为单列。接口步骤保留断言表。
