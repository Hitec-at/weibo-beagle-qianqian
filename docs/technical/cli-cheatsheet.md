# wbq.py 速查表

所有命令都在项目根目录下执行，统一用 venv 里的 Python：

```bash
cd weibo-beagle-qianqian
export PYBIN=.venv/bin/python
```

## 抓取（阶段抓取入口）

`wbq.py fetch`、`baseline probe`、`comments-pilot --fetch` 和
`daily_ops.py run --fetch` 都会访问微博，并共用同一个请求账本；不要把
`fetch` 理解为唯一的联网命令。

```bash
$PYBIN wbq.py fetch --mode probe                # 校验 Cookie 是否有效，打印首条样本
$PYBIN wbq.py fetch --mode snapshot             # 全量快照，从第 1 页开始
$PYBIN wbq.py fetch --mode snapshot --resume    # 从检查点续抓（每日上限下轮继续）
$PYBIN wbq.py fetch --mode incremental          # 增量：自上次检查点起补新
$PYBIN wbq.py fetch --mode auto                 # 先补最新，再用剩余预算续抓历史
$PYBIN wbq.py fetch --mode snapshot --limit 5   # 只抓 5 页，测试用
$PYBIN wbq.py fetch --mode snapshot --resume --max-requests 800
                                                 # 本阶段最多 800 次请求，为后续分析预留日额度
```

退出码：`0` 正常，`2` Cookie 失效，`3` 被风控/日限，`4` 达到本次阶段预算，
`130` 手动中断（检查点已保存）。
每次 fetch 结束（含日限中断）后会自动运行一次分类整理。

`auto` 模式分成两段：先从第 1 页抓取最新内容，追到增量锚点后结束；若本次仍有
预算且 `meta.snapshot_complete` 不为 `1`，再从 `meta.last_page` 继续向旧日期
抓历史。历史遇到空页后写入完成状态并把 `last_page` 归零。增量阶段只有完整追到
旧锚点或时间线末尾，才把 `meta.last_id` 推进到本轮最新值；中途被预算、限页或
异常打断时保留旧锚点，避免漏抓。每轮正常开始时取 `meta.last_id` 与数据库最大
帖子 ID 中较新的值，可修复偏旧的检查点；开始抓取后把实际边界写入
`meta.incremental_in_progress`，中断重跑继续使用该边界，避免已写入的部分新帖
把尚未抓取的区间跳过。

## 查看与筛选（纯读库，不联网）

```bash
$PYBIN wbq.py stats                              # 库统计：总数/含图/视频/live/转发
$PYBIN wbq.py request-status                     # 今日共享微博请求额度
$PYBIN wbq.py request-status --day 2026-11-11    # 指定日期额度
$PYBIN wbq.py clean-pics                         # 清理空图片项，修复因空 URL 产生的裂图
$PYBIN wbq.py repair-media                       # 修复 mix_media_info 混合媒体的图片与视频
$PYBIN wbq.py videos-warm --limit 30             # 预热 30 条视频直链，让首播更快
$PYBIN wbq.py classify                           # 整理所有尚未分类的新微博
$PYBIN wbq.py classify --day 2026-11-10          # 只整理指定入库日期
$PYBIN wbq.py classify --all                     # 重新整理全部微博
$PYBIN wbq.py memes                              # 列出N宗罪专题及各自关联条数
$PYBIN wbq.py meme chishi                        # 查看某个N宗罪专题下的微博（按时间正序）
$PYBIN wbq.py meme chishi --order hot --limit 20  # 按热度查看某个N宗罪专题
$PYBIN wbq.py memes-raw                          # 旧版关键词罪证列表（dsnmd/吃屎/垃圾桶/抢零食）
$PYBIN wbq.py interactions                       # 萌钱互动的旧代码入口
$PYBIN wbq.py photos                              # 历史高清图筛选；小程序不使用
$PYBIN wbq.py photos --threshold 100              # 历史阈值调整；不代表当前产品方向
$PYBIN wbq.py search 垃圾桶                       # 关键词检索（空格分词，AND 关系）
```

通用 flags：`--limit N` 控制条数，`--json` 输出机器可读 JSON。

多个 Git worktree 并行联网时，用同一个绝对路径设置中央请求账本：

```bash
export REQUEST_LEDGER_DB=/path/to/shared/request-ledger.db
$PYBIN wbq.py request-status
```

语料数据库可以通过 `DB_PATH` 各自隔离，但 `REQUEST_LEDGER_DB` 必须共享。

## N宗罪条目维护（人工运营）

N宗罪条目存放在 `memes.seed.toml`。每个条目可以是一项热梗，也可以是一类行为主题。新增条目：复制一段 `[[memes]]`，填写 `name`、`aliases`、`behavior_tags`、`exclude`、`search_queries` 等字段，然后执行：

```bash
$PYBIN wbq.py memes-preflight              # 只读检查定义、正反例、术语冲突和帖子引用
$PYBIN wbq.py memes-import                       # 导入种子并按触发词重建关联
$PYBIN wbq.py baseline build --version baseline-v1
                                                  # 只用本地库构建并冻结 baseline
$PYBIN wbq.py baseline probe --output data/search-probe-v2.json
                                                  # 每个唯一搜索词只取 1 页；消耗共享请求额度
$PYBIN wbq.py baseline build --version baseline-v2 \
    --search-evidence data/search-probe-v2.json
                                                  # 离线消费完整 probe 证据并冻结 v2
$PYBIN wbq.py baseline report --version baseline-v1
                                                  # 查看公开/候选来源及查询排名统计
$PYBIN wbq.py baseline review --version baseline-v2 --output dist/baseline-v2-review
                                                  # 导出 JSON/CSV/Markdown 人工审核清单
```

`status` 默认是 `active`。设为 `paused` 或 `deprecated` 后，条目保留历史和
审核记录，但不再参与页面、搜索 probe、baseline 或候选审核。从种子中删除的
条目会自动标为 `deprecated`，不会物理删除。预检返回错误时先修正；只有警告时
可以继续导入，但宽泛或证据不足的规则应只作为候选。

`slug` 用于专题页 URL（`/meme/<slug>`）；不填时默认使用 `name`。代表微博的 `representative_url` 尚未入库时会显示“尚未入库”，抓取到对应 mid 后重新导入即可自动关联。

搜索 probe 先检查 `request-status`，并让 `REQUEST_LEDGER_DB` 指向共享账本。probe 只记录完整结果和一页排名；风控、Cookie 失效、400 或额度耗尽会立即停止。未完成的证据可用于排查，但不能构建 baseline。`baseline build --search-pages 1` 仍保留为一体化入口，但推荐的审计流程是先 probe、保存证据，再离线 build。

## 评论图片（骨架，待全量入库后启用）

```bash
$PYBIN wbq.py comments                            # 列出已入库的评论图片
$PYBIN wbq.py comments --fetch <微博id> --pages 3 # 抓取某条微博下评论里的图片
```

## 评论挖掘

```bash
$PYBIN wbq.py comments-pilot
    # 离线选择最多 20 条未处理 N宗罪/互动样本，新入库优先、分类轮转
$PYBIN wbq.py comments-pilot --fetch --output dist/comment-pilot
    # 每帖抓一级评论首页，并导出包含全部根评论的 JSON/Markdown 审核包
$PYBIN wbq.py comments-pilot --strategy candidate-first \
    --candidate-count 12 --fetch --output dist/comment-pilot
    # 试运行：12 帖优先给待审候选，另外 8 帖用于探索
```

评论挖掘最多 20 条；每条只有一次一级评论首页请求，网络错误、400、风控和额度
上限均立即停止。已完成的 pilot 微博会在重跑时跳过，避免重复消耗额度。

评论请求共享 `REQUEST_LEDGER_DB` 的每日额度。审核包记录评论的首页位次、点赞
位次和入选原因，并保存接口返回的全部根评论；默认前 10 与点赞前 5 作为审核标记。
二级回复只保存接口内嵌部分，并分别标记根评论回复是否保存完整、整条微博首页是否翻完。

## 子 agent 候选审核

审核准则在 `docs/review/candidate-review-v1.md`，few-shot 在
`docs/review/candidate-few-shots-v1.json`。

```bash
.venv/bin/python candidate_review.py export \
  --output dist/candidate-review/STAMP --limit 150 --batch-size 50

# 每个子 agent 只读取并处理一个 batch-XX.json，写独立的决定文件。
.venv/bin/python candidate_review.py record --input <决定文件>

# 人工最终决定优先使用独立命令；先预演，再正式写入。
.venv/bin/python candidate_review.py resolve-human \
  --input <人工决定文件> --dry-run
.venv/bin/python candidate_review.py resolve-human --input <人工决定文件>

.venv/bin/python candidate_review.py human --output dist/candidate-review/STAMP
.venv/bin/python candidate_review.py stats
```

每天最多导出 150 条，分为 3 个 50 条批次。高置信决定会持久化；`uncertain`、
低置信或证据不完整的决定进入人审清单。重复导入相同候选会跳过，不会重复审核。

人工决定文件必须包含 `reviewer` 和 `decisions`。每项决定必须有
`candidate_key`、`reason`、`evidence`，并选择 `accept`、`reject` 或 `defer`。
`accept` 和 `reject` 必须有非空证据；`defer` 会继续留在人工待办中。命令会先校验
整批 candidate_key 和当前状态，再用一个事务写入；任一决定失败时整批不生效。
同一决定可重复提交，已得到不同最终决定的候选不会被静默覆盖。

## 每日运营与 MySQL 增量同步

```bash
# 只读预检：不联网，不写生产 MySQL
.venv/bin/python daily_ops.py run --output dist/daily-ops/STAMP

# 单独比较本地 SQLite 与生产 MySQL，默认只读
.venv/bin/python mysql_sync.py --sqlite data/weibo.db

# 确认差异后正式增量写入
.venv/bin/python mysql_sync.py --sqlite data/weibo.db \
  --apply --batch-id daily-sync-STAMP

# 完整每日流程：抓取、评论采样、分类、审核材料和 MySQL 写入
scripts/run-daily-ops.sh

# 每日流程会自动先执行无交互 Cookie 预检；需要人工验证时预检退出码为 2
.venv/bin/python weibo_cookie_refresh.py preflight \
  --profile-dir .weibo-browser-profile
```

`scripts/run-daily-ops.sh` 从本地被忽略的 `cloudrun.private` 读取
`MINIAPP_DB_*` 变量。只有人工确认要删除核心表行或超过默认安全阈值的派生表行时，
才给同步命令增加 `--allow-large-delete`。入口在抓取前自动预检 Cookie：当前 Cookie
有效时保存刷新结果；失效时只用固定浏览器目录无界面续期；需要短信、图形验证或
浏览器登录时停止，不进入抓取或写库。

## 每日完成清单与统一人审

```bash
.venv/bin/python daily_ops.py manifest \
  --state dist/daily-ops/STAMP/state.json --output dist/daily-ops/STAMP

.venv/bin/python daily_ops.py review \
  --candidate-dir dist/candidate-review/STAMP \
  --proposals dist/comment-review/STAMP/semantic-proposals.json \
  --manifest dist/daily-ops/DAILY_STAMP/run-manifest.json \
  --stamp REVIEW_STAMP --output dist/daily-review/REVIEW_STAMP
```

详见 `docs/review/daily-ops-v2.md` 和
`docs/review/semantic-proposals-v1.md`。

## 精选微博清单（生产 MySQL 人工运营）

```bash
# 查看当前生效的卡片、1 起始媒体位置和媒体类型
.venv/bin/python featured_ops.py --db-env-file cloudrun.private show

# 只读预检：修改第 1 张卡片为指定微博的第 4 个媒体
.venv/bin/python featured_ops.py --db-env-file cloudrun.private set \
  1 4970565479960274:4

# 确认预检结果后只写这一张卡片，保留其余卡片和顺序
.venv/bin/python featured_ops.py --db-env-file cloudrun.private set \
  --apply --batch-id featured-YYYYMMDD \
  1 4970565479960274:4

# 只读预检：校验微博是否存在、媒体序号是否有效，不写生产库
.venv/bin/python featured_ops.py --db-env-file cloudrun.private replace \
  4970565479960274 4999440233142044 5199967518984061 5161924133912999 4969387518070243

# 确认预检结果后正式替换清单并记录批次
.venv/bin/python featured_ops.py --db-env-file cloudrun.private replace \
  --apply --batch-id featured-YYYYMMDD \
  4970565479960274 4999440233142044 5199967518984061 5161924133912999 4969387518070243
```

顺序即首页轮播顺序，最多 5 条。卡片位置和媒体序号都从 1 开始；每项默认引用
原帖第 1 个媒体，需要指定时追加 `:序号`，例如 `5161924133912999:4` 使用原
微博按原始顺序统一编号的第 4 个媒体（图片和视频统一计数）。`set` 只修改一张
卡片并保留其他卡片；`replace` 用于整体换榜或重排。调整清单不提交代码、不触发
部署；`--apply` 必须在预检通过后执行。

## 分类顺序与层级（生产 MySQL 人工运营）

```bash
# 查看当前目录、稳定 ID、节点模式和预览版本
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private show --json

# 只读预检：把“钱田村故事”移到原分组第 1 位
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private move \
  钱田村故事 --position 1

# 按预览版本正式写入
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private move \
  钱田村故事 --position 1 --apply --expect-revision <预览版本> \
  --batch-id catalog-YYYYMMDD

# 跨组移动或提为一级
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private move \
  钱田村故事 --parent N宗罪 --position 1
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private move \
  钱田村故事 --root --position 1

# 整组排序：完整列出目标组当前直属子项
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private order \
  i钱创作 钱田村故事 胖爪爪 村长 杨钱钱 老猪 花猪 公公

# 回滚某次分类调整批次
.venv/bin/python catalog_ops.py --db-env-file cloudrun.private rollback \
  --batch catalog-YYYYMMDD
```

“N宗罪”和“i钱创作”是只挂子项的分组节点；其他现有分类是只挂微博的内容节点。
命令接受中文名或稳定 ID，位置从 1 开始。所有修改默认只预览，正式写入必须带
预览版本，布局、版本和批次记录在同一事务提交；回滚也会生成新批次。

## 启动后端 API（仅本地测试）

```bash
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
curl http://127.0.0.1:8000/healthz
.venv/bin/python scripts/smoke_miniapp_api.py http://127.0.0.1:8000
```

微信小程序是唯一正式产品入口。运维网页、HTML 路由、模板、静态资源和 FastAPI
自动文档均已移除；服务端只保留容器健康检查 `/healthz` 与 `/api/v1/*` 小程序
只读接口。媒体点击播放规则以小程序需求为准。

## 改筛选口径

检索词与模糊匹配口径在 `filters.py`，供 CLI 和小程序只读仓储共用；关键词与
阈值在 `config.py`（或 `.env` 覆盖）。分类规则不在该文件中。

> 反爬红线：不要调低 `RATE_MIN_SEC/RATE_MAX_SEC`，不要绕过 `DAILY_MAX_REQUESTS=1000`，遇到 `[Cookie]`/`[停止]` 就停，不要短间隔重试。
