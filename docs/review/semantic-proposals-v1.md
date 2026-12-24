# 评论语义建议格式 v1

评论分析子智能体只输出建议，不直接修改系统。文件必须是 JSON：

```json
{
  "schema_version": "semantic-proposals-v1",
  "proposals": [
    {
      "proposal_key": "唯一编号",
      "kind": "entity_alias",
      "title": "一句话标题",
      "target": "目标分类或文档",
      "proposed_change": {"add": ["建议内容"]},
      "reason": "为什么需要修改",
      "confidence": 0.9,
      "evidence": [
        {
          "post_id": "微博 id",
          "comment_id": "评论 id，可为空",
          "quote": "短引文"
        }
      ]
    }
  ]
}
```

`kind` 只允许：

- `entity_alias`：实体别称。
- `search_term`：检索词。
- `category_boundary`：分类边界。
- `subcategory`：子分类。
- `new_category`：新分类。
- `semantic_document`：语义文档。

每条建议必须有证据和 0 到 1 的置信度。证据不足时不得创建建议。

## 每日自动生成

固定脚本成功后，每日任务会启动一个评论语义分析子 agent，与内容候选审核并行。
输入和输出固定如下：

- 输入：本次运行目录下的 `comment-pilot/comment-pilot.json`。
- 必读参考：本文件、`docs/semantics/`、`docs/glossary.md` 和现有分类定义。
- 输出：本次运行目录下的 `comment-semantic/semantic-proposals.json`。
- 保留全部六种 `kind`，不限制为只生成语义文档。
- 每条建议按 `confidence` 从高到低排列；同一天内相同主题合并，不写重复条目。
- 生成前先读现有语义文档，已经落实到 `docs/semantics/` 的主题不再重复提出；暂不做
  跨天数据库去重，尚未处理的建议可以在后续日期再次出现。
- 没有有效评论或没有可靠证据时，仍须写合法文件：

```json
{
  "schema_version": "semantic-proposals-v1",
  "proposals": []
}
```

语义分析只输出建议，不修改代码、数据库、规则、分类、few-shot 或文档。分析失败或
输出不符合本文件格式时，定时任务只报告语义分析失败，不回滚抓取、分类或 MySQL
写入，也不重跑固定入口。统一人审命令只接收校验通过的语义建议文件。
