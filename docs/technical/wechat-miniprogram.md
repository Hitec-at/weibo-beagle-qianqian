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

正式小程序不通过公网域名访问 FastAPI。云托管服务应关闭公网访问。

## 运行环境

开发、体验和生产共用同一个 AppID 和云托管环境，通过不同服务和数据库隔离：

| 小程序版本 | `envVersion` | 云托管服务 | MySQL 数据库 |
|---|---|---|---|
| 开发版、预览版 | `develop` | `weibo-api-test` | `weibo_test` |
| 体验版 | `trial` | `weibo-api-test` | `weibo_test` |
| 正式版 | `release` | `weibo-api` | `weibo` |

不要额外申请第二个 AppID 或第二套云托管环境。测试与生产仍在同一云托管环境中，但服务、数据库和服务环境变量必须分开，避免测试部署或测试数据影响生产。

小程序启动时根据 `wx.getAccountInfoSync().miniProgram.envVersion` 选择服务。无法取得或无法识别运行环境时，小程序会停止连接后端，不会回退到生产服务。

## 只读接口

- `GET /api/v1/bootstrap`：入口、排序和收录时间范围。
- `GET /api/v1/posts`：微博列表，支持 `feed`、`meme`、分页和排序。
- `GET /api/v1/search`：搜索与相关度排序。
- `GET /api/v1/posts/{id}`：详情、分类、来源微博和媒体元数据。
- `GET /api/v1/posts/{id}/video`：按需解析游客视频地址。
- `GET /api/v1/media/image?u=`：小体积图片回退，单次最多 900 KiB。
- `GET /api/v1/memes`：分类条目。
- `GET /api/v1/healthz`：当前数据库后端和微博数量。

接口响应是 `{"ok": true, "data": ...}`。错误由 FastAPI 返回 `detail`。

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
2. 开通 Serverless MySQL，分别为生产库 `weibo` 和测试库 `weibo_test` 配置只读账号。
3. 需要用 `mysql_import.py --apply` 更新镜像时，使用独立写入账号，不要把写入账号放进云托管。
4. 保持生产服务 `weibo-api`；在同一云托管环境中新建测试服务 `weibo-api-test`，并配置测试库的只读连接。
5. 使用现有 `Dockerfile` 分别部署两个服务，监听 8000 端口。两个服务的环境变量名称相同，但 `MINIAPP_DB_*` 必须分别指向各自数据库。
6. 除明确保留的临时访问窗口外，不开启测试服务的公网访问。
7. 在小程序后台把基础库最低版本设为 2.23.0。
8. 把 AppID 写入 `miniprogram/project.config.json`；本地开发者工具生成的 `project.private.config.json` 不进入 Git。
9. 在 `miniprogram/config.js` 中维护云托管环境 ID 和按 `envVersion` 映射的服务名称。

## 测试环境与数据导入

测试服务首次上线时，使用已验证的不可变数据快照初始化 `weibo_test`。连接参数只写入本地被忽略的私有环境文件，不提交到仓库。先核对目标数据库名：

```bash
python mysql_import.py \
  --sqlite data/weibo.db \
  --snapshot-label data-YYYYMMDDTHHMMSSZ
```

确认数量后引入相同快照：

```bash
python mysql_import.py \
  --sqlite data/weibo.db \
  --snapshot-label data-YYYYMMDDTHHMMSSZ \
  --apply
```

`--apply` 会替换目标数据库中的小程序镜像表。执行前必须确认当前 `MINIAPP_DB_NAME` 为 `weibo_test`，不得把测试导入配置指向生产库 `weibo`。

测试服务验收至少包括：

- `/api/v1/healthz` 返回 `backend=mysql`，微博数量与测试库导入记录一致。
- `/api/v1/bootstrap`、首页列表、搜索和真实详情 `4996589640487068` 返回正常。
- 图片代理返回真实图片；视频帖 `5361924802087924` 能解析播放地址。
- 开发版、预览版和体验版调用 `weibo-api-test`；正式版才调用 `weibo-api`。

测试验收如需使用 `scripts/smoke_miniapp_api.py`，只在验收窗口临时开启测试服务公网访问，完成后立即关闭。

## 测试版本发布与回退

1. 从待验收提交构建测试服务版本，记录代码提交和导入的快照标签。
2. 用开发者工具或命令行上传小程序开发版本，在公众平台将对应版本选为体验版。
3. 体验版走 `trial` 路由，只访问测试服务；开发者已有预览和体验权限。
4. 回退测试环境时，在云托管中把 `weibo-api-test` 切回上一稳定版本；如测试数据损坏，重新导入上一不可变快照。测试环境回退不影响生产服务和生产库。

## 小程序本地入口

微信开发者工具直接导入 `miniprogram/`。真机、体验版和正式版必须使用实际 AppID；开发者工具自动生成的本地设置保存在被忽略的 `project.private.config.json` 中。

## 已知联调卡点

- 测试服务 `weibo-api-test` 和测试库 `weibo_test` 需要先在云托管控制台创建并配置只读账号。
- 微博图床直链、视频直链是否能在真机加载，必须在体验版验证。
