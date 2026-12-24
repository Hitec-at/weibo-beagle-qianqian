# 每日数据运营流程

按[决策 0010](../decisions/0010-cloudrun-continuous-delivery-and-mysql-operations.md)、
[决策 0011](../decisions/0011-daily-ops-mysql-incremental.md)和
[决策 0012](../decisions/0012-latest-first-daily-ops.md)、
[决策 0023](../decisions/0023-daily-comment-semantics.md)，运营数据直接写入生产
MySQL，不提交 `main`，也不发布仓库数据快照。决策 0023 补齐了评论采集与统一人审
之间的语义分析链路。

完整链路可对照[每日数据运营泳道图](../technical/daily-ops-swimlane.html)。

每日入口已经提供，但默认只读：直接运行 `daily_ops.py run` 不联网、不写生产，
只生成预检报告。需要完整执行时使用固定脚本，它会显式启用抓取、评论采样和
MySQL 增量写入：

```bash
scripts/run-daily-ops.sh
```

脚本只从本地被忽略的 `cloudrun.private` 读取 `MINIAPP_DB_*` 变量，不输出连接值。
调度器只调用这个固定入口，不修改代码、不创建 Release，也不合入 `main`。

## 流程

1. 抓取前记录全部分类、N宗罪关联和钱村花名关联数量，作为当天变化统计的起点。
2. 以 `auto` 模式抓取微博：先从第 1 页补齐最新内容，完成后若仍有预算且历史
   尚未完成，再从 `last_page` 向旧日期续抓。抓取阶段默认最多使用 800 次请求，
   为评论和后续步骤保留共享日额度；共享每日上限默认 1000 次。
3. 构建离线 baseline 并同步分类条目；规则文件摘要变化时自动全量重分类，否则只
   处理新入库或尚未分类的微博。
4. 导出候选审核批次，并按候选优先模式选择最多 20 帖评论：12 帖来自待审候选，
   8 帖用于发现新内容。
5. 执行 MySQL 增量预检：无变化时写 0 行；有变化时仅写新增、更新和受保护删除的
   行。写入前核对本地微博数不少于生产数量，大范围删除必须显式批准。
6. 写入成功后生成 `run-manifest.json`、候选审核包、评论审核包和统一人审目录；
   失败时停止后续依赖步骤并写入带 `failed_stage` 的清单。
7. 脚本成功后，定时任务并行启动两路审核：有待审候选时为每批启动一个内容审核子
   agent；同时始终启动一个评论语义分析子 agent。候选为零时，评论语义分析仍继续。
8. 内容审核子 agent 输出决定文件后，逐批执行 `candidate_review.py record` 写入本地
   审核库，再执行 `candidate_review.py human` 刷新人工待办。高置信决定自动生效，
   其余进入人审。
9. 评论语义分析子 agent 读取本次 `comment-pilot.json`、
   `docs/review/semantic-proposals-v1.md`、`docs/semantics/`、`docs/glossary.md`
   与现有分类定义，把建议写到
   `<本次输出目录>/comment-semantic/semantic-proposals.json`。没有有效评论或没有
   可靠证据时写合法的空 `proposals` 数组。
10. 两路审核完成后，无论候选是否为零，都执行 `daily_ops.py review --proposals`
    重建统一人审清单。若语义文件不存在或校验失败，只重建候选部分，并单独报告语义
    分析失败；不回滚已完成的抓取、分类或 MySQL 写入，也不重跑固定入口。
11. 人审只处理待确认微博和语义建议；评论分析不自动修改规则、分类或文档。规则
    修改仍走 Issue、分支、PR、CI 和 `main`，合入后的下次每日运行会自动全量重分类。

## 只读预检与手动执行

不联网、不写生产的每日预检：

```bash
.venv/bin/python daily_ops.py run --output dist/daily-ops/STAMP
```

在已有本地工作库上单独检查 MySQL 增量差异：

```bash
.venv/bin/python mysql_sync.py --sqlite data/weibo.db
```

确认计划后正式写入 MySQL：

```bash
.venv/bin/python mysql_sync.py --sqlite data/weibo.db \
  --apply --batch-id daily-sync-STAMP
```

`--allow-large-delete` 只用于已经人工确认的大范围删除；它不能绕过“本地微博数
少于生产数量”的拒绝条件。`mysql_import.py --apply` 只保留给首次迁移或灾难恢复。

## 评论选帖

默认模式保持原行为：

```bash
.venv/bin/python wbq.py comments-pilot --fetch --output dist/comment-pilot/STAMP
```

试运行候选优先模式：

```bash
.venv/bin/python wbq.py comments-pilot \
  --strategy candidate-first \
  --candidate-count 12 \
  --fetch \
  --output dist/comment-pilot/STAMP
```

候选池优先顺序：

1. 已进入人工待审的微博。
2. 尚无评论的待审候选。
3. 来自关键词搜索的候选。
4. 按更新时间排序，并在分类之间轮转。

候选不足 12 帖时，探索选帖补足 20 帖。

## 分类新增数量

抓取开始前和最终分类完成后，分别采集一次分类数量：

```bash
.venv/bin/python daily_ops.py counts \
  --output dist/daily-ops/STAMP/classification-before.json

# 抓取、评论和最终分类完成后
.venv/bin/python daily_ops.py counts \
  --output dist/daily-ops/STAMP/classification-after.json
```

任务状态 JSON 加入两份分类计数：

```json
{
  "classification_before": {
    "categories": {
      "hot": {"associations": 5005, "unique_posts": 5005}
    },
    "memes": {
      "chishi": {"associations": 39, "unique_posts": 39}
    }
  },
  "classification_after": {
    "categories": {
      "hot": {"associations": 5653, "unique_posts": 5653}
    },
    "memes": {
      "chishi": {"associations": 46, "unique_posts": 46}
    }
  }
}
```

`run-manifest.json` 会生成三个稳定排序的数组：

- `category_deltas`：每个普通分类的关联新增数、唯一微博新增数。
- `meme_deltas`：每个 N宗罪条目的关联新增数、唯一微博新增数。
- `alias_deltas`：每个钱村花名的关联新增数、唯一微博新增数。

数字采用有符号差值。正数表示新增，`0` 表示没有变化，负数表示重新分类后减少。
同一微博可以关联多个分类，因此“关联新增数”和“唯一微博新增数”必须分开汇报。
主线程日报要列出所有有变化的分类和 N宗罪条目；没有变化时明确写 `0`。

## 每日完成清单

任务编排者把状态写入 JSON，再生成固定清单：

```bash
.venv/bin/python daily_ops.py manifest \
  --state dist/daily-ops/STAMP/state.json \
  --output dist/daily-ops/STAMP
```

成功清单必须包含：

- 写入目标 `data.target=mysql`。
- 微博数量和评论数量。
- 关键词基线版本。
- 请求账本已用数和上限。
- 分类、N宗罪和钱村花名关联变化。
- 本次分类规则摘要，以及是否发生全量重分类。
- baseline、评论审核包等产物路径。

失败清单必须写明失败阶段。后续审核步骤不得把失败清单当成完整数据。
成功清单不再要求数据 Release、资产名或 SHA256；这些字段属于已经废弃的仓库
快照发布流程。

## 统一人审清单

```bash
.venv/bin/python daily_ops.py review \
  --candidate-dir dist/daily-ops/STAMP/candidate-review \
  --proposals dist/daily-ops/STAMP/comment-semantic/semantic-proposals.json \
  --manifest dist/daily-ops/STAMP/run-manifest.json \
  --stamp STAMP \
  --output dist/daily-ops/STAMP/daily-review
```

输出 `daily-review.json` 和 `daily-review.md`。第一部分是待确认微博，第二部分是规则、分类和语义文档建议。两部分都应为涉及的微博提供可直接打开的“微博原文”链接，同时保留 `post_id`；JSON 使用 `url` 字段，便于人工立即核对视频或评论上下文。

固定脚本本身会先生成一份不含语义建议的初版 `daily-review`。定时任务在语义分析
完成后执行上述命令重建同一目录，因此最终人审清单包含两部分。若当天没有语义建议，
子 agent 仍写出合法的空建议文件，重建结果第二部分为 0 条。

## 安全边界

- 评论只能证明观众如何称呼、解释、关联和表达情绪，不能单独证明钱钱做过某事。
- 当前共享每日上限为 1000 次；调整额度、抓取顺序或阶段预算必须先通过决策记录
  和代码发布流程，不得在单次运行中临时绕过。
- 语义建议不得自动修改关键词、分类、few-shot 或文档。
- 语义分析在固定脚本成功后独立运行；其失败不得回滚抓取或 MySQL 写入，也不得触发
  固定入口重跑。
- 每日语义建议不设硬上限，按置信度降序排列；同日同一主题合并，已落实的语义文档
  不重复提出，暂不做跨天数据库去重。
- 独立运行 `wbq.py comments-pilot` 时仍默认使用原有选帖方式；固定每日脚本已经
  按用户确认启用候选优先模式，不再重复等待启用确认。
- 分类统计失败不能掩盖主任务状态；失败清单至少保留已经采集到的阶段数据。

精简指标及样本不足时的报告口径见
[每日数据运营指标口径 v1](../metrics/daily-ops-metrics-v1.md)。
