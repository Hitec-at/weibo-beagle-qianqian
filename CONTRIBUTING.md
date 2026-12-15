# 参与项目

## 提交问题

先创建 Issue，说明复现步骤、受影响页面或功能、相关数据状态及核对时间。缺陷
无法复现时，说明已知条件缺口；不要把数据库导出、Cookie 或凭据贴在 Issue 中。

## 提交代码

- 从最新 `main` 创建 `feat/`、`fix/` 或 `chore/` 分支。
- 一个分支只处理一个主要目标。
- 通过 GitHub PR 合入，不在 CI 失败时合并。PR 不部署生产；合入 `main` 会由
  微信云托管侧流水线自动发布生产服务，因此确认可发布后再合并。
- 提交前运行：

  ```bash
  python -m compileall -q app baseline.py comment_pilot.py config.py classify.py fetch_weibo.py filters.py interaction_rules.py memes.py mysql_import.py store.py weibo_cookie_refresh.py wbq.py
  python -m unittest discover -s tests -v
  ```

## 数据与凭据

不要提交 `.env`、Cookie、Token、SQLite 数据库、`data/`、`dist/` 或 `*.private`
文件。微博抓取必须遵守项目默认的请求间隔、休眠和每日请求上限。

日常运营数据直接写入生产 MySQL，不通过提交 `main` 或发布仓库快照更新。
生产发布、云托管接入和运营数据边界见
[`AGENTS.md`](AGENTS.md) 与 [`docs/technical/wechat-miniprogram.md`](docs/technical/wechat-miniprogram.md)。
