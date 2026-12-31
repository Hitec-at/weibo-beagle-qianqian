# 微信小程序迁移与部署

## 当前架构

```text
微信原生小程序
  -> wx.cloud.callContainer
  -> 微信云托管 FastAPI
  -> 微信云托管 MySQL

GitHub main
  -> 微信云托管平台侧 GitHub 流水线
  -> 自动发布 weibo-api

本地抓取 / 审核
  -> SQLite
  -> 审核后的日常运营数据直接写入 MySQL
```

小程序只提供只读检索，不提供登录、投稿、评论或其他写入能力。正式小程序通过
`wx.cloud.callContainer` 调用 FastAPI，不依赖公网域名；生产 `weibo-api` 关闭
`PUBLIC` 访问，只保留 `MINIAPP` 访问类型，发布验收也不临时开启公网访问。

微信小程序是唯一正式产品入口。原运维网页、网页路由、模板、静态资源和微信浏览器
验证文件已于 2026-12-25 移除。服务端只保留容器健康检查 `/healthz` 和 `/api/v1`
下的只读接口；业务读取统一通过 `app/miniapp_repository.get_repository()`。
`MINIAPP_DB_BACKEND=mysql` 时读取生产 MySQL，本地默认读取 SQLite。容器内 SQLite
不承担业务内容读取，只保留按需视频缓存的临时用途。

## 运行方式

开发版、预览版、体验版和正式版统一调用生产云托管服务 `weibo-api`，读取生产只读库 `weibo`。不维护独立测试服务、测试数据库或第二套 AppID。

因为后端没有写入接口，日常改动可以直接使用开发者工具的预览版调用生产只读服务做真机验证。需要给体验成员提供稳定扫码入口时，再把已验证版本上传并设为体验版。

## 只读接口

- `GET /api/v1/bootstrap`：入口、四类一级分类及直属子项目录、排序和收录时间范围。
- `GET /api/v1/featured`：首页精选微博。人工清单非空时按清单顺序返回指定媒体，
  不足 5 条不自动补位；清单为空时才按热度返回带媒体的候选。
- `GET /api/v1/categories`：分类目录、层级、介绍、显隐和动态收录数。
- `GET /api/v1/posts`：微博列表，支持 `category` 范围、旧 `feed`/`meme` 兼容、分页和排序；每条微博返回按原顺序排列的 `media`。
- `GET /api/v1/search`：全局或 `category` 范围检索，支持相关度、热门、最新和最早排序。
- `GET /api/v1/posts/{id}`：详情、完整正文、分类、来源微博和媒体元数据。
- `GET /api/v1/posts/{id}/video?source=&video_index=`：按需解析指定图片微博或源微博中的第 N 个视频地址。
- `GET /api/v1/media/image?u=`：小体积图片回退，单次最多 900 KiB。
- `GET /api/v1/memes`：分类条目。
- `GET /api/v1/healthz`：当前数据库后端和微博数量。

接口响应是 `{"ok": true, "data": ...}`。错误由 FastAPI 返回 `detail`。

分类范围使用后端返回的稳定 ID：一级分类为 `memes`、`fan-memes`、
`meme:chongni`、`mengqian-interactions`；i钱创作直接返回胖爪爪、钱田村故事、
育儿嫂、风流债、胖头鱼和五个称呼，创作条目为 `meme:<slug>`，称呼为
`alias:<key>`。旧范围
`qiancun-huaming` 只保留为不展示的接口兼容聚合范围；小程序收到旧花名册链接
时回到 `fan-memes`，不提供独立的“花名册”聚合页面。i钱创作范围包含剩余粉丝
虚构条目和五个公开称呼，排除已提级为现实家庭主题的比格之家。`chongni` 的
内部类型为 `family_interaction`，与 `yuer-shao` 同源但不互相替代。搜索第一版
只匹配微博正文，不搜索评论。单独搜索“村”时按“钱村”检索，不改“村长”这个称呼。

列表和详情中的 `media` 是统一媒体数组，按原微博顺序混合图片与视频。图片项包含
`thumb`、`url`；视频项包含视频封面 `poster`、来源 `source`、来源内序号
`video_index` 和视频原页 `page_url`，列表阶段不返回短期播放地址。原微博媒体使用
`origin = "source"`，当前微博媒体使用 `origin = "self"`。详情中的 `text` 为完整正文，
`text_preview` 为短摘要，`is_long_text` 表示页面应提供展开和收起。

## 代码发布与自动部署

微信云托管平台已经通过 GitHub webhook 绑定本仓库 `main`，平台侧流水线会在
`main` 收到推送或合入后自动构建并发布 `weibo-api`。这是云托管平台的能力，
不是仓库内的 GitHub Actions。完整取舍见
[决策 0010](../decisions/0010-cloudrun-continuous-delivery-and-mysql-operations.md)。

- PR 只运行仓库 CI，不部署生产；只有确认可以发布时才合入 `main`。
- 仓库只保留 CI 和依赖管理，不新增、复制或取消云托管侧部署流水线，也不保留
  Fly 或 Web 部署与巡检配置。
- 云托管版本号、发布时间、版本备注、历史版本和操作记录以微信云托管控制台或
  CLI/MCP 实时查询结果为准。不要把动态版本号写回 `main`，否则会触发下一次
  自动部署，形成循环。
- 每次合入 `main` 后都要对生产 `weibo-api` 做运行态验收；发现严重回归时，先在
  云托管侧回滚历史版本，再通过分支、PR 和 CI 提交修复。
- 验收以云托管服务状态、当前版本提交、容器 `/healthz`，以及微信开发者工具或
  体验版经 `callContainer` 调用核心 `/api/v1/*` 接口为准；不得恢复 `PUBLIC`
  访问来绕过小程序运行态验收。

## 运营数据更新

每日抓取、分类、审核和运营结果直接写入生产 MySQL，不提交 `main`，不创建
`data-*` Release，也不触发云托管代码发布。固定入口为：

```bash
scripts/run-daily-ops.sh
```

该脚本先执行 `weibo_cookie_refresh.py preflight` 无交互预检：当前 Cookie 有效时
保存刷新结果，失效时只用固定浏览器目录无界面续期；需要短信或人工验证时停止。
预检通过后才调用 `daily_ops.py run --fetch --fetch-comments --apply-mysql`。自动抓取先
补齐最新内容，再用剩余预算向旧日期续抓历史；共享每日上限默认 1000 次，抓取
阶段默认最多使用 800 次请求。随后构建离线 baseline、按最新规则分类、生成候选
与评论审核材料，并通过 `mysql_sync.py` 对比和写入生产 MySQL。`daily_ops.py run`
本身默认只读，不传 `--apply-mysql` 时只生成 `run-preview.json`。

- 仓库不保存运营数据快照，不把数据库文件或导出文件打进镜像或 GitHub Release。
- 历史 `data-*` Release 只保留为历史记录，不再作为生产数据来源或部署依据。
- MySQL 写入批次、时间、数量、分类差异和审核结论保存在本地运营记录与 MySQL
  `daily_ops_batches`、`miniapp_meta` 和本地 `dist/daily-ops/` 清单中，不把生产
  数据回写到仓库。
- 增量同步默认只处理真实差异；规则文件摘要变化时会自动全量重分类。核心表删除
  或超过默认阈值的派生表删除必须显式传入 `--allow-large-delete`，本地微博数少于
  生产时会直接拒绝同步。
- 后续如增加备份能力，应提供从 MySQL 导出到本地私有目录的 CLI；导出文件必须
  被 Git 和构建上下文忽略，不发布到 GitHub Release。

## 精选微博维护

首页轮播读取 `GET /api/v1/featured`，人工清单存生产 MySQL 的 `featured_posts`
表。清单非空时严格按清单顺序和指定媒体展示，不足 5 条不自动补位；只有启用
清单为空时才使用热度候选。调整清单不修改代码、不触发部署，首版不接入每日
自动任务。

维护命令默认只读预检，连接信息从本地被忽略的 `cloudrun.private` 读取：

```bash
# 查看当前生效的 5 张卡片、媒体序号和图片/视频类型
.venv/bin/python featured_ops.py --db-env-file cloudrun.private show

# 只修改第 1 张卡片：微博 4970565479960274 的第 4 个媒体
.venv/bin/python featured_ops.py --db-env-file cloudrun.private set \
  1 4970565479960274:4

# 确认预检结果后写入，其他卡片保持不变
.venv/bin/python featured_ops.py --db-env-file cloudrun.private set \
  --apply --batch-id featured-YYYYMMDD \
  1 4970565479960274:4

# 整体替换或重排时按顺序列出全部卡片
.venv/bin/python featured_ops.py --db-env-file cloudrun.private replace \
  4970565479960274 4999440233142044 5199967518984061 5161924133912999 4969387518070243

# 确认整体预检结果后正式写入，并记录 daily_ops_batches 批次
.venv/bin/python featured_ops.py --db-env-file cloudrun.private replace \
  --apply --batch-id featured-YYYYMMDD \
  4970565479960274 4999440233142044 5199967518984061 5161924133912999 4969387518070243
```

`show` 只列出当前启用卡片，并同时显示 1 起始的 `position`、`media_position`
以及 `media_type`。`set <位置> <微博ID>[:<媒体序号>]` 只修改目标卡片，保留
其他卡片和顺序；当前卡位不存在或新微博已在其他位置时会被拒绝，新增或重排
使用 `replace`。

运营输入的卡片位置和媒体序号均从 1 开始。每项只写微博 ID 时默认引用第 1 个
媒体；`微博ID:4` 表示按原微博的媒体顺序统一编号的第 4 个媒体，图片和视频不
分别编号。脚本在写入数据库时减去 1，`featured_posts.media_index` 仍保存 0 起始
的内部索引。所有命令默认只读预检，只有显式传入 `--apply` 才写入并记录批次；
首次整体写入会创建 `featured_posts` 表。

## 分类布局维护

分类名称和默认层级保留在代码基线中；人工调整后的父级和顺序存生产 MySQL 的
`miniapp_category_layout` 表，版本号存
`miniapp_category_layout_state`。目录仍固定两级：“N宗罪”和“i钱创作”只作为
分组，“萌钱互动”、“比格之家”、内容专题及公开称呼是内容节点。同一分类只能
展示微博或展示子项，不能同时承担两种用途。

维护命令默认只读预检；位置从 1 开始。正式写入必须同时传入预览返回的版本号和
`--apply`，布局、版本和批次记录在同一事务提交：

```bash
# 当前目录、节点 ID、类型、位置和版本
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private show --json

# 只读预检：在原父级内把“钱田村故事”移到第 1 位
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private move \
  钱田村故事 --position 1

# 确认预检版本后正式写入
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private move \
  钱田村故事 --position 1 --apply --expect-revision <预览版本> \
  --batch-id catalog-YYYYMMDD

# 移入另一个分组或提为一级
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private move \
  钱田村故事 --parent N宗罪 --position 1
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private move \
  钱田村故事 --root --position 1

# 完整替换某个分组或一级目录的顺序；必须列出全部当前直属节点
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private order \
  i钱创作 钱田村故事 胖爪爪 村长 杨钱钱 老猪 花猪 公公

# 预览并恢复某次调整前的完整布局；回滚本身也记录为新批次
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private rollback \
  --batch catalog-YYYYMMDD
```

命令同时接受稳定 ID 和中文名，中文名重复时必须改用 ID。`order` 要求节点集合
与目标组完全一致，漏项、重复或试图改变节点模式都会被拒绝。分组节点的收录数量
和组内搜索按当前直属子项去重汇总；移动内容节点只改变展示位置，不改变微博分类
关系。布局缺失或不合法时，后台回退到代码基线。

## 本地测试

```bash
python -m unittest discover -s tests -v
node --test miniprogram/tests/*.test.js
uvicorn app.main:app --host 127.0.0.1 --port 8000
python scripts/smoke_miniapp_api.py http://127.0.0.1:8000
```

## MySQL 初始化与灾难恢复

`mysql_import.py` 只用于首次迁移、全量重建或灾难恢复，不是每日运营路径。
先做只读检查：

```bash
python mysql_import.py --sqlite data/weibo.db --snapshot-label mysql-bootstrap-YYYYMMDDTHHMMSSZ
```

确认数量和字段后执行导入：

```bash
python mysql_import.py \
  --sqlite data/weibo.db \
  --snapshot-label mysql-bootstrap-YYYYMMDDTHHMMSSZ \
  --apply
```

连接参数使用 `deploy/cloudrun.env.example` 中的变量。默认只检查，不传
`--apply` 不会写 MySQL。导入会替换目标库中的小程序镜像表，并逐表核对导入
前后数量；该参数记录的是本次导入批次名，不是仓库发布资产名。

## 云托管配置

1. 用微信小程序账号创建云托管环境。
2. 开通 Serverless MySQL，为生产库 `weibo` 配置只读账号供 FastAPI 查询。
3. 日常运营写入和 `mysql_import.py --apply` 使用独立写入账号，不要把写入账号
   放进云托管容器。
4. 在云托管的服务流水线中绑定本仓库 `main`、现有 `Dockerfile` 和 8000 端口，
   保持推送触发全量发布。仓库中不维护同名部署 Action。
5. 设置 `MINIAPP_DB_BACKEND=mysql` 和其余 `MINIAPP_DB_*` 环境变量。
6. 始终保持云托管公网访问关闭，仅保留 `MINIAPP` 访问类型；生产验收同样通过
   平台运行态和小程序调用完成。
7. 在小程序后台把基础库最低版本设为 2.23.0。
8. 把 AppID 写入 `miniprogram/project.config.json`；本地开发者工具生成的 `project.private.config.json` 不进入 Git。
9. 在 `miniprogram/config.js` 中维护云托管环境 ID 和固定服务名称 `weibo-api`。

## CLI 与 MCP 接入

需要查询云托管版本、发布记录或执行明确操作时，可使用以下官方接入方式。凭据
只放在平台密钥、系统钥匙串或本地被忽略配置中，不写入仓库、日志或 Issue。

### 微信云托管 CLI

安装官方 `@wxcloud/cli` 后，在微信云托管控制台生成 CLI 密钥并登录：

```bash
npm install -g @wxcloud/cli
wxcloud login --appId <AppID> --privateKey <CLI_KEY>
wxcloud env:list --json
wxcloud service:list --envId <ENV_ID> --serviceName weibo-api --json
wxcloud version:list --envId <ENV_ID> --serviceName weibo-api --json
```

同一 CLI 还提供 `run:deploy` 和 `run:rollback`，用于明确确认后的手动发布或
回滚。正常代码发布仍由云托管侧 `main` 流水线执行，不能把 CLI 部署再放进仓库
Action 造成重复触发。

### CloudBase MCP

官方 `@cloudbase/cloudbase-mcp` 提供云托管相关工具，包括服务查询、部署记录、
日志、配置、发布和回滚，可用于读取当前版本并在明确确认后操作。接入时在本机
MCP 客户端或云端 MCP 服务中完成登录和环境选择；不要提交 MCP Token、密钥或
环境配置文件。

### 微信开发者工具 CLI、Skills 与 MCP

微信开发者工具可用于小程序预览、上传、运行态检查，以及云环境、云函数、数据库
和存储操作。截至 2026-12-15 检查的 CLI 云命令和 `wechatide` Skills/MCP 工具
列表不包含云托管容器版本管理，因此适合调用生产 `weibo-api` 完成接口验收和
小程序真机验证，不能替代云托管 CLI 或 CloudBase MCP 查询容器版本；后续升级
工具时应重新核对能力范围。

## 微信分享

首页、分类、搜索、列表和详情页均定义 `onShareAppMessage` 与
`onShareTimeline`，并在页面加载时通过 `wx.showShareMenu` 显式启用“发送给朋友”
和“分享到朋友圈”。分享标题、路径与图片统一由 `miniprogram/utils/share.js`
生成：分享图优先使用当前页面的首个公开媒体图，详情标题使用正文摘要，分类、搜索
和列表保留当前公开参数。分享参数不包含环境信息、Cookie、Token 或其他凭据。

详情页底部提供微信原生 `button open-type="share"`，用于直接发送给朋友；分享到
朋友圈仍通过右上角胶囊菜单触发。朋友圈分享从基础库 2.11.3 开始支持，用户打开
后进入微信单页模式，部分交互能力受微信限制。发布前需在 Android 和 iOS 真机
验证分享卡片打开、内容加载和“前往小程序”入口。

## 真机预览与体验版

1. 在微信开发者工具导入 `miniprogram/`，使用“预览”生成真机二维码。
2. 逐项检查首页、分类与专题、搜索、详情、图片和视频；发现问题时不把该版本设为体验版。
3. 预览通过后上传开发版本，由管理员在公众平台把该版本设为体验版，生成稳定二维码供体验成员扫码。
4. 预览版、体验版和正式版均调用同一生产只读服务；如果未来增加写入能力，必须先重新评估环境隔离方案。

## 小程序本地入口

微信开发者工具直接导入 `miniprogram/`。真机、体验版和正式版必须使用实际 AppID；开发者工具自动生成的本地设置保存在被忽略的 `project.private.config.json` 中。

## 已知联调卡点

- 微博图床直链、视频直链是否能在真机加载，必须在体验版验证。
