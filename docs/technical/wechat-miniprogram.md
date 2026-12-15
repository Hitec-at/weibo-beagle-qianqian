# 微信小程序迁移与部署

## 当前架构

```text
微信原生小程序
  -> wx.cloud.callContainer
  -> 微信云托管 FastAPI
  -> 微信云托管 MySQL

本地抓取 / 审核 / 运营
  -> SQLite
  -> mysql_import.py
```

小程序只提供只读检索，不提供登录、投稿、评论或其他写入能力。正式小程序不通过公网域名访问 FastAPI；云托管服务应关闭公网访问。

## 运行方式

开发版、预览版、体验版和正式版统一调用生产云托管服务 `weibo-api`，读取生产只读库 `weibo`。不维护独立测试服务、测试数据库或第二套 AppID。

因为后端没有写入接口，日常改动可以直接使用开发者工具的预览版调用生产只读服务做真机验证。需要给体验成员提供稳定扫码入口时，再把已验证版本上传并设为体验版。

## 只读接口

- `GET /api/v1/bootstrap`：入口、四类分类目录、排序和收录时间范围。
- `GET /api/v1/categories`：四类分类目录、层级、介绍、显隐和动态收录数。
- `GET /api/v1/posts`：微博列表，支持 `category` 范围、旧 `feed`/`meme` 兼容、分页和排序；每条微博返回按原顺序排列的 `media`。
- `GET /api/v1/search`：全局或 `category` 范围检索，支持相关度、热门、最新和最早排序。
- `GET /api/v1/posts/{id}`：详情、完整正文、分类、来源微博和媒体元数据。
- `GET /api/v1/posts/{id}/video?source=&video_index=`：按需解析指定图片微博或源微博中的第 N 个视频地址。
- `GET /api/v1/media/image?u=`：小体积图片回退，单次最多 900 KiB。
- `GET /api/v1/memes`：分类条目。
- `GET /api/v1/healthz`：当前数据库后端和微博数量。

接口响应是 `{"ok": true, "data": ...}`。错误由 FastAPI 返回 `detail`。

分类范围使用后端返回的稳定 ID：一级分类为 `memes`、`fan-memes`、
`qiancun-huaming`、`mengqian-interactions`；二级条目为 `meme:<slug>`，
钱村花名为 `alias:<key>`。搜索第一版只匹配微博正文，不搜索评论。单独搜索“村”
时按“钱村”检索，不改“村长”这个称呼。

列表和详情中的 `media` 是统一媒体数组，按原微博顺序混合图片与视频。图片项包含
`thumb`、`url`；视频项包含视频封面 `poster`、来源 `source`、来源内序号
`video_index` 和视频原页 `page_url`，列表阶段不返回短期播放地址。原微博媒体使用
`origin = "source"`，当前微博媒体使用 `origin = "self"`。详情中的 `text` 为完整正文，
`text_preview` 为短摘要，`is_long_text` 表示页面应提供展开和收起。

## 本地测试

```bash
python -m unittest discover -s tests -v
node --test miniprogram/tests/*.test.js
uvicorn app.main:app --host 127.0.0.1 --port 8000
python scripts/smoke_miniapp_api.py http://127.0.0.1:8000
```

`scripts/smoke-test.sh` 已同时覆盖 Web 页面和小程序 API。

## SQLite 到 MySQL

先做只读检查：

```bash
python mysql_import.py --sqlite data/weibo.db --snapshot-label data-YYYYMMDDTHHMMSSZ
```

确认数量和字段后执行导入：

```bash
python mysql_import.py \
  --sqlite data/weibo.db \
  --snapshot-label data-YYYYMMDDTHHMMSSZ \
  --apply
```

连接参数使用 `deploy/cloudrun.env.example` 中的变量。默认只检查，不传 `--apply` 不会写 MySQL。导入会替换目标库中的小程序镜像表，并逐表核对导入前后数量。

## 云托管配置

1. 用微信小程序账号创建云托管环境。
2. 开通 Serverless MySQL，为生产库 `weibo` 配置只读账号供 FastAPI 查询。
3. 需要用 `mysql_import.py --apply` 更新镜像时，使用独立写入账号，不要把写入账号放进云托管。
4. 使用现有 `Dockerfile` 部署 `weibo-api`，监听 8000 端口。
5. 设置 `MINIAPP_DB_BACKEND=mysql` 和其余 `MINIAPP_DB_*` 环境变量。
6. 除明确保留的临时访问窗口外，不开启云托管公网访问。
7. 在小程序后台把基础库最低版本设为 2.23.0。
8. 把 AppID 写入 `miniprogram/project.config.json`；本地开发者工具生成的 `project.private.config.json` 不进入 Git。
9. 在 `miniprogram/config.js` 中维护云托管环境 ID 和固定服务名称 `weibo-api`。

## 真机预览与体验版

1. 在微信开发者工具导入 `miniprogram/`，使用“预览”生成真机二维码。
2. 逐项检查首页、分类与专题、搜索、详情、图片和视频；发现问题时不把该版本设为体验版。
3. 预览通过后上传开发版本，由管理员在公众平台把该版本设为体验版，生成稳定二维码供体验成员扫码。
4. 预览版、体验版和正式版均调用同一生产只读服务；如果未来增加写入能力，必须先重新评估环境隔离方案。

## 小程序本地入口

微信开发者工具直接导入 `miniprogram/`。真机、体验版和正式版必须使用实际 AppID；开发者工具自动生成的本地设置保存在被忽略的 `project.private.config.json` 中。

## 已知联调卡点

- 微博图床直链、视频直链是否能在真机加载，必须在体验版验证。
