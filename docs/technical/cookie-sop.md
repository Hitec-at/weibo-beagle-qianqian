# Cookie 写入、保活与自动续期 SOP

> Cookie 等同于微博登录凭证。它和账号密码都只在本机使用，不要发到对话里，不要截图外传，不要提交到 Git。
> 本工具走 weibo.com PC 端接口，Cookie 必须来自 **weibo.com（PC 网页版）已登录** 的状态。

## 一、首次配置

### 1. 安装浏览器依赖

```bash
.venv/bin/python -m pip install -r requirements-cookie-refresh.txt
```

macOS 会自动使用已安装的 Chrome 或 Edge。机器上没有这两个浏览器时，再安装
Playwright 自带的 Chromium：

```bash
.venv/bin/python -m playwright install chromium
```

需要指定浏览器时，可以给 `browser`、`keepalive`、`preflight`、`renew` 加
`--browser-channel chrome` 或 `--browser-channel msedge`。

### 2. 把登录凭据交给 macOS 钥匙串

支持两种登录方式，按账号实际情况二选一。

**账号密码登录（默认）：**

```bash
.venv/bin/python weibo_cookie_refresh.py credentials set
```

**手机号加短信验证码登录（没有登录密码时使用）：**

```bash
.venv/bin/python weibo_cookie_refresh.py credentials set --mode sms
```

账号密码模式下，密码使用隐藏输入。短信模式下只保存手机号，不保存短信验证码。
登录方式、账号和密码作为一个通用密码项保存在 macOS 钥匙串，不写入项目文件，
不进入命令行参数、日志或错误信息。查看是否已保存以及保存的是哪种方式：

```bash
.venv/bin/python weibo_cookie_refresh.py credentials status
```

再次执行 `credentials set` 会覆盖同一个钥匙串项，因此可以随时在账号密码和短信登录
之间切换。

删除已保存凭据：

```bash
.venv/bin/python weibo_cookie_refresh.py credentials delete
```

这一能力依赖 macOS 自带的 `security` 命令；其他系统仍可使用原有的 Cookie 导入和
人工浏览器登录。

### 3. 建立固定浏览器登录目录

保存凭据后直接执行：

```bash
.venv/bin/python weibo_cookie_refresh.py renew
```

`renew` 按以下顺序处理：

1. 当前 `.env` 中的 Cookie 仍有效时，直接验证并刷新会话。
2. 当前 Cookie 失效时，用固定目录 `.weibo-browser-profile/` 静默打开 `weibo.com`，
   等待网页处理会话，导出 Cookie，验证成功后更新 `.env`。
3. 固定目录不存在或登录态也已失效时，读取 macOS 钥匙串凭据。账号密码模式会自动
   填写账号密码；短信模式会自动选择“验证码登录”、填写手机号并点击“获取验证码”。
   首次自动登录会创建固定浏览器目录。
4. 没有可用钥匙串凭据时，退回人工浏览器登录。

如果当前 Cookie 仍有效、尚未建立固定浏览器目录，可以先用 `browser` 完成一次登录来
建立目录；也可以在之后 Cookie 失效、`renew` 自动登录时建立。

短信模式请求验证码后，终端会提示隐藏输入收到的短信验证码，脚本再自动填写并点击
“登录/注册”。验证码只在该次进程内短暂使用，不写入钥匙串、`.env`、项目文件或日志。

微博要求图形验证码、双因素验证、异常确认或风控时，脚本不会循环请求短信或重复提交
凭据；它会保留打开的浏览器并提示人工完成一次验证。若“获取验证码”后先出现安全验证，
请在浏览器内完成验证并按页面提示再次点击“获取验证码”，然后回终端输入收到的短信
验证码。提交验证码后默认最多等待 300 秒，可用 `--timeout 600` 延长；超时会以退出码
2 结束，且不会用失败结果覆盖原 Cookie。

### 4. 人工浏览器登录

没有保存钥匙串凭据，或自动填写后仍需扫码时，可自行打开官方登录页：

```bash
.venv/bin/python weibo_cookie_refresh.py browser
```

你可以选择二维码、账号密码或手机验证码。脚本只等待登录成功，随后从浏览器读取
包括 HttpOnly 字段在内的 Cookie，验证后更新 `.env`。登录状态继续保存在
`.weibo-browser-profile/`；该目录已被 Git 忽略，并应视为登录凭证。

## 二、日常保活

只使用已有固定浏览器目录做无界面续期：

```bash
.venv/bin/python weibo_cookie_refresh.py keepalive
```

命令由 Playwright 启动固定目录，打开 `https://weibo.com/`，等待网页处理会话，
然后验证导出的 Cookie。只有验证成功才原子替换 `.env` 中的 `WEIBO_COOKIE`，并把文件
权限保持为 `0600`。目录不存在、为空或没有有效登录态时以退出码 2 结束。

排查问题时可显示浏览器窗口并调整首页等待时间：

```bash
.venv/bin/python weibo_cookie_refresh.py keepalive --headed --settle-seconds 8
```

### 每日运营自动预检

固定入口 `scripts/run-daily-ops.sh` 会先自动运行以下无交互预检，通过后才启动
`daily_ops.py`：

```bash
.venv/bin/python weibo_cookie_refresh.py preflight \
  --profile-dir .weibo-browser-profile
```

`preflight` 先验证 `.env` 中的当前 Cookie；仍有效时保存刷新后的 Cookie。当前 Cookie
已失效或缺失时，只用 `.weibo-browser-profile/` 无界面打开 `weibo.com` 续期，验证
成功后原子更新 `.env`。它不读取钥匙串、不打开可见浏览器、不请求短信验证码，也不
等待终端输入。需要短信或人工验证、固定目录失效、网络异常或达到每日请求额度时，
预检以退出码 2 停止，每日抓取和 MySQL 写入不会启动。

此时在本机执行一次人工可介入的续期命令，再重新运行每日运营固定入口：

```bash
.venv/bin/python weibo_cookie_refresh.py renew --timeout 600
```

需要完全独立于每日运营的 Cookie 定时任务时，也可以调用 `renew`，让固定目录失效后
继续回退到钥匙串自动登录。

### macOS 定时示例

以下示例每天 08:30 在用户图形会话中运行一次。把 `/ABSOLUTE/PATH/weibo-beagle-qianqian`
替换为实际主工作树路径，文件保存为
`~/Library/LaunchAgents/local.weibo-cookie-renew.plist`：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>local.weibo-cookie-renew</string>
  <key>ProgramArguments</key>
  <array>
    <string>/ABSOLUTE/PATH/weibo-beagle-qianqian/.venv/bin/python</string>
    <string>/ABSOLUTE/PATH/weibo-beagle-qianqian/weibo_cookie_refresh.py</string>
    <string>renew</string>
    <string>--timeout</string>
    <string>600</string>
  </array>
  <key>WorkingDirectory</key><string>/ABSOLUTE/PATH/weibo-beagle-qianqian</string>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>8</integer><key>Minute</key><integer>30</integer></dict>
  <key>StandardOutPath</key><string>/tmp/weibo-cookie-renew.log</string>
  <key>StandardErrPath</key><string>/tmp/weibo-cookie-renew.err.log</string>
</dict>
</plist>
```

启用并核对：

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.weibo-cookie-renew.plist
launchctl print gui/$(id -u)/local.weibo-cookie-renew
```

停止：

```bash
launchctl bootout gui/$(id -u)/local.weibo-cookie-renew
```

脚本输出只包含状态、字段名和数量，不包含 Cookie 或密码。连续出现验证或风控提示时，
先暂停定时任务并人工处理，不要缩短执行间隔反复尝试。

## 三、验证当前 Cookie

```bash
.venv/bin/python weibo_cookie_refresh.py check
```

- 输出「Cookie 状态：有效」即成功。
- 输出「登录态失效（ok=0/-100）」：执行 `renew`，或重新登录后导入 Cookie。
- 输出「被风控/拒绝（HTTP 403/418/429/432）」或达到每日请求额度：停止操作，不要反复重试。

也可以继续使用原来的抓取探针：

```bash
.venv/bin/python wbq.py fetch --mode probe
```

每次验证会占用共享请求账本中的 1 次请求额度；本地账本尚未初始化时，CLI 会自动建表。

## 四、手工写入与旧命令

旧 Cookie 仍有效时，`refresh` 只调用内容接口并保存服务端返回的刷新字段：

```bash
.venv/bin/python weibo_cookie_refresh.py refresh
```

旧 Cookie 已经明确返回 `ok=0/-100` 时，仅靠内容接口不能恢复登录态，需要使用
`renew` 或 `browser`。

仍可手工导入 Cookie：

```bash
.venv/bin/python weibo_cookie_refresh.py import
```

脚本会隐藏输入内容，先验证登录态，再原子更新 `.env` 并把权限设为 `0600`。验证失败
时不会覆盖原 Cookie，只显示字段名和验证结果。手工从浏览器导出时，Cookie 必须包含
HttpOnly 的 `SUB` 和 `SUBP`；不要使用控制台 `document.cookie` 的返回值。

## 五、失效边界

- 微博改密码、退出登录、撤销会话或账号被风控后，旧 Cookie 会失效；用 `renew` 重新登录即可。
- 固定浏览器目录丢失时，`renew` 会在有钥匙串凭据的情况下自动重建；无凭据时运行 `browser`。
- 换设备或换 IP 登录可能触发验证码、短信或双因素验证，需要在本机打开的浏览器中完成一次。
- 自动填写支持官方账号密码表单和手机短信验证码表单，不绕过图形验证码、双因素验证或风控。
