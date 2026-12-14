# 人工登录与角色验收

下文 qa 指 `python3 scripts/qa.py`。只在获授权的测试环境用脱敏账号。让操作者在独立窗口内完成密码、验证码、扫码或单点登录。不要让用户把密码、Cookie、验证码或密钥发到聊天中。不要录制登录、保存登录截图、尝试规避认证或读取日常浏览器配置。

## 只在本次执行中复用

1. 在 plan.json 顶层配置 roles。在每个需要登录的用例中加 `"role":"member"` 或相应别名。报告和 CSV 会显示别名，请勿用姓名或账号。无 role 的用例仍独立运行。下面的选择器需要按实测站点替换。

```json
{
  "roles": {
    "member": {"ready":"[data-current-role=member]", "login":"#sign-in"},
    "staff": {"ready":"[data-current-role=staff]", "login":"#sign-in"}
  }
}
```

2. `ready` 必须是登录后独有、全程可见、能区分角色的 CSS 选择器。优先从源码、测试标识或脱敏页面结构确定。不可用 body、通用导航或待验收的功能按钮充当登录信号。没有可靠标识时向用户确认。可选 login 标识登录页。密码框、一次性验证码框及常见登录路径也会触发拦截。自动识别有局限，尤其是 iframe 和自绘组件。确认后配置 mask 遮盖个人信息。角色用例禁用录像和网络拦截。
3. 页面用 HTTPS，本机模拟可用 http://127.0.0.1 或 http://localhost。SSO 涉及的域名经核对后逐项加入 domains。若登录在别的标签完成，回到原测试标签和目标页面。多窗口、设备绑定或企业策略可能需要人工复核。角色标识只用于识别当前页面，权限仍需独立的业务断言。
4. 有需要可先用 `qa probe 工程 --role member --interactive` 探查脱敏页面。探查是单独进程，默认不会延续到正式执行。锁定计划后执行以下命令。

```sh
python3 scripts/qa.py plan 工程 --lock
python3 scripts/qa.py run 工程 --interactive
```

每个角色首次使用时弹出独立窗口，等待最长 180 秒。登录完成后停止人工操作。同一角色复用当前浏览器，每个 UI 用例从目标页开始，站点数据可能延续。每步核对角色与来源。用例开始前失效可重新登录，步骤中失效则停止当前用例，标记阻塞，不重放操作。核对业务状态后用 `--only U01` 单独复测。没有 --interactive 且无有效缓存时标阻塞。若站点同账号只允许一个会话，请用不同测试账号。

## 让只读接口使用同一角色

指定用户授权的页面地址和 API 基址，在对应 API 用例加 role。明确允许共享后运行 `qa run 工程 --interactive --share-session`。仅允许相同协议、主机和端口。通过页面内 fetch 发送 GET、HEAD 或 OPTIONS，依赖浏览器自动附带的 Cookie，拒绝重定向。401 或 HTML 会阻塞并丢弃该会话，403 按显式预期判断。响应可能受页面逻辑、Service Worker 或浏览器策略影响。角色接口不支持 pytest 独立复跑。

不自动读取本地存储里的令牌，不推断认证头，不向其他域发送登录态。若服务依赖独立 Bearer 令牌，请使用[接口验收](api.md)里的独立 HTTPX 模式，不填 role。业务 ID 串联也见该文档。

## 可选的跨轮缓存

默认不写入登录缓存。仅在站点允许且用户要求时，为角色增加 `"cookies":["session"]`，填写约定的 Cookie **名称**。先执行 qa setup 安装加密依赖。让本机密钥管理器给运行进程注入 QA_STATE_KEY，值为随机 32 字节的 64 位十六进制编码。不要打印或提交密钥。只想在同一终端的几次运行中试用，可在自己的终端执行以下命令，密钥随该 shell 结束丢失。

```sh
export QA_STATE_KEY="$(openssl rand -hex 32)"
python3 scripts/qa.py login 工程 --role member
python3 scripts/qa.py run 工程
python3 scripts/qa.py forget-login 工程 --role member
unset QA_STATE_KEY
```

login 会优先验证已有缓存。换账号时先 forget-login。仅缓存名称唯一且匹配目标主机的未分区 Cookie，HTTPS 要求 Secure。AES-GCM 密文位于用户目录 `~/.cache/web-qa-report-auth/`，绑定工程绝对路径、站点来源、角色及其配置和域名列表。最长复用 8 小时，过期在下次读取时清理。变更配置或移动工程前先清理旧缓存。清理本地文件不会撤销服务端登录。缓存不包含其他 SSO 站点、localStorage、sessionStorage 或浏览器配置。仅靠 Cookie 无法恢复时用 --interactive 重新登录。不要共享本地缓存或密钥。
