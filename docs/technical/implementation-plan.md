# 当前实现与维护概览

更新日期：2026-12-25

本文描述仓库当前实现，替代早期围绕 SQLite 网页站点编写的初始计划。历史方案
仍在 Git 历史中；产品边界、数据口径和取舍分别以[路线图](../roadmap.md)、
[项目语言表](../glossary.md)和[项目决策](../decisions/README.md)为准。

## 产品边界

- 微信小程序是唯一正式产品入口。
- 小程序提供首页精选微博轮播、全站搜索、四类分类、类目内搜索、微博详情和媒体
  查看；只读，不提供登录、投稿或运营后台。
- 四个一级分类固定为 N宗罪、i钱创作、比格之家和萌钱互动；花名册位于 i钱创作下。
- 首页轮播使用“精选微博”，允许图片和视频；人工精选优先于热度候选。
- 运维网页、网页路由、模板和静态资源已移除；生产验收通过云托管运行态和小程序
  调用完成，不恢复公网网页入口。
- 高清图分类已于 2026-12-21 移除，不再作为待开发方向。

## 当前架构

```text
本地运营任务
  -> SQLite 抓取、分类、评论采样和候选审核
  -> mysql_sync.py 增量写入生产 MySQL

微信原生小程序
  -> wx.cloud.callContainer
  -> 微信云托管 FastAPI
  -> 生产 MySQL

GitHub main
  -> 微信云托管平台侧 GitHub 流水线
  -> 自动发布 weibo-api
```

本地 SQLite 只承担抓取、审核、影子计算和历史迁移，不是生产在线数据源。生产
容器不携带运营数据快照，小程序接口通过
`app/miniapp_repository.get_repository()` 读取同一份生产 MySQL 或本地 SQLite。

## 数据与每日运营

- `fetch_weibo.py` 负责微博分页抓取、阶段预算和最新优先/历史续抓检查点。
- `wbq.py` 提供抓取、检索、分类条目维护、baseline、评论采样和审核命令。
- `daily_ops.py run` 串联抓取、baseline、分类、候选审核、评论采样和 MySQL 同步。
  默认只读；固定入口 `scripts/run-daily-ops.sh` 显式启用联网抓取和生产写入。
- `classify.py` 在规则或种子摘要变化时自动全量重分类，否则只处理新入库或未分类
  微博。
- `mysql_sync.py` 先按主键比较真实内容，再在事务中写入新增、更新和受保护删除；
  默认只读，写生产必须显式传 `--apply`。
- `featured_ops.py` 维护生产 MySQL 的首页精选微博清单，支持 `show`、单卡片
  `set` 和整体 `replace`；运营位置与媒体序号从 1 开始，默认只读预检，显式传
  `--apply` 才写入并记录批次，不修改代码、不触发部署。
- 当前共享每日请求上限默认 1000 次，每日抓取阶段默认预算 800 次；先补最新内容，
  再用余额补历史。详细流程见[每日数据运营流程](../review/daily-ops-v2.md)。

## 只读服务

- `app/main.py` 只保留容器健康检查 `/healthz`、供小程序调用的视频解析和图片
  代理内部函数，以及 `/api/v1` 路由挂载；不注册网页、模板、静态资源或自动文档。
- `app/miniapp_api.py` 提供 `/api/v1/` 下的 bootstrap、精选微博、分类、列表、
  搜索、详情、视频解析、图片回退和健康检查接口。
- `app/miniapp_repository.py` 统一 SQLite 与 MySQL 的查询口径；生产设置
  `MINIAPP_DB_BACKEND=mysql`。
- 接口完整定义和分类范围见[微信小程序迁移与部署](wechat-miniprogram.md)。

## 分类与规则

- N宗罪、i钱创作和比格之家条目维护在 `memes.seed.toml`，由 `memes.py` 同步并生成关联。
- 分类规则、商品/人物别名和互动标记分布在 `classify.py`、`interaction_rules.py`
  和 `config.py`；人工关联优先，规则回放不得覆盖。
- 规则变更遵循决策 0004、0006 和 0015：先预检，再做只读审计；暂停和废弃条目保留
  历史，不物理删除。
- 评论只能作为观众解释和行为线索，不能单独证明钱钱做过某事。

## 发布与验收

- PR 只运行 `.github/workflows/ci.yml`，不部署生产。
- 合入 `main` 后由微信云托管侧流水线自动发布一次 `weibo-api`；仓库内不保留重复
  部署工作流、Fly 配置或网页巡检自动化。
- 每次合入后验收云托管服务状态、容器健康检查、仅 `MINIAPP` 访问类型，以及
  小程序预览版或体验版的核心只读接口、视频按需解析和图片回退。
- 运营数据直接写入 MySQL，不提交 `main`，不创建新的 `data-*` Release。

## 本地检查

```bash
python -m compileall -q app *.py
python -m unittest discover -s tests -v
node --test miniprogram/tests/*.test.js
```

以上三条用于本地提交前检查。联网写入的每日运营入口和只读预检单独记录在
[每日数据运营流程](../review/daily-ops-v2.md)，不应在普通开发检查中运行。
更完整的命令说明见[CLI 速查表](cli-cheatsheet.md)。

## 保留的历史方向

- Fly 部署、网页公网备用站、运维网页和 `data-*` 运营快照发布已经停用，只保留
  历史记录。
- 高清图分类不再推进；首页推荐改由精选微博轮播承担。
- 多模态分类辅助、转发用户级抓取、评论独立候选和视频首帧优化分别由独立 Issue
  管理，不在本文预设实现方案。
