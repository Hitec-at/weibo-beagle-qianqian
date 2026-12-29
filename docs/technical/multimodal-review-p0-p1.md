# 多模态审核 P0/P1 实现约定

- 状态：实现基线，待 PR 审查与人工验收
- 日期：2026-12-29
- 关联：Issue #237、决策 0028、[总体改造方案](multimodal-review-plan.md)

本文固定 P0/P1 的可执行范围。P2 本地身份匹配、P3 每日流程试点和 P4 声纹评估
均未实现，也不得由本基线推断为已授权。

## 1. 可执行入口

本地工具新增固定版本的 `cryptography` 依赖，由现有 `requirements.txt` 和 CI
安装流程管理。生产容器仍只复制服务运行文件，不复制两个本地取证或建档脚本。

```text
python -m pip install -r requirements.txt
python media_identity.py inspect --vault-dir private/media-identity-vault
python media_identity.py enroll --subject xiaoyang --feature-file features.json
python media_review.py inspect --db data/weibo.db --post-id 4966176566019123
python media_review.py inspect --task-file sample-task.json
python media_review.py evidence --task-file sample-task.json --output evidence.json
```

`media_identity.py enroll` 只接受已经算好的离线特征清单，不读取图片、音频或摄像头。
`media_review.py` 默认不下载公开媒体、不调用付费接口，也不读取身份库。它只读
指定 SQLite 文件，不打开生产 MySQL，不被每日入口调用。

真实联网是两步权限：

- `--allow-media-download`：允许通过无 Cookie 的 HTTPS 客户端下载新浪图床或微博
  CDN 媒体，不产生 DeepSeek 费用。
- `--allow-paid-api --confirm-paid-calls`：允许从当前进程的
  `DEEPSEEK_API_KEY` 读取凭据并调用 DeepSeek。两项必须同时出现；取图任务还须
  同时提供 `--allow-media-download`。

实际联调前，操作者仍须向用户说明凭据只来自本机环境、预计调用次数和可能费用，
取得确认后才能设置这些参数。本轮实现和测试没有发起真实 DeepSeek 调用。

## 2. 外部服务限制

2026-12-29 核对 DeepSeek 官方文档：

- [图像理解](https://api-docs.deepseek.com/zh-cn/guides/vision/)
- [JSON Output](https://api-docs.deepseek.com/zh-cn/guides/json_mode/)
- [思考模式](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)
- [Chat Completions](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/)
- [语音识别](https://api-docs.deepseek.com/zh-cn/guides/asr/)
- [模型与价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)

### 2.1 图片与视频截帧

| 项目 | 当前官方限制 | 本项目收紧规则 |
|---|---|---|
| 模型与接口 | `deepseek-flash`，OpenAI 兼容 `/chat/completions` | 固定模型和官方域名，不接受命令行覆盖 |
| 图片格式 | JPEG、PNG、GIF、WebP，按内容判断 | 本机统一转为 JPEG |
| Base64 或外部 URL 单图 | 32 MiB | 只使用 Base64；转码后超过 32 MiB 即降级 |
| Files API 单图 | 64 MiB | 不使用 Files API，避免额外临时托管 |
| 请求体 | 48 MiB | 发请求前再次检查 |
| 单次图片数 | 600 | 每次只发一张；每帖最多 4 张静态图、视频最多 6 帧 |
| 图片边长 | 单边 8192 像素；15 张以上为 4096 | 本机缩放到长边不超过 1024 |
| 详情级别 | `low` 缩放到 512×512 | 首轮固定 `low`，没有自动高细节追加 |

识图和 OCR 共用一次固定提示词请求。输出只允许 `visible_subjects`、
`visible_actions`、`ocr_text`、`identity_cues`、`uncertainty` 五个字符串数组；
不认识真实姓名、不判断分类。模型内容安全拒答标记为 `blocked`，不绕过。

`deepseek-flash` 官方默认开启思考模式。本项目固定发送
`thinking: {"type": "disabled"}`，避免思维链占用结构化输出额度；固定提示词同时
包含 `json` 字样和五个字段的完整输出样例，满足官方 JSON Output 模式要求。
输出上限固定为 `2048` token，足以容纳冗长中文描述；按单图最多 1024 token、
提示词约 300 token、峰值输出价计算，最坏估算仍低于单次 `0.020000` 元预留。
响应终止原因不是 `stop` 时按失败降级：`length` 记为 `vision_output_truncated`，
空白内容记为 `vision_empty_content`，无法解析的对象记为 `vision_invalid_json`，
并保留服务端请求标识和终止原因。

官方价格按百万 token 和北京时间峰谷计价。通常用于单张图片的保守预留为
`0.020000` 元；结算优先使用返回的 `prompt_tokens` 和 `completion_tokens`，按
官方峰值缓存未命中价估算。失败响应只要带回完整用量也按实际结算；缺少任意一项
用量或数值无效时保留整笔预留。折扣高低和缓存命中不能作为长期假设。

### 2.2 匿名 ASR

接口固定为 `POST https://api.deepseek.com/v1/tools/asr`，`multipart/form-data`
只有 `file` 字段。官方限制为 16 位 PCM WAV 或 Ogg Opus、最大 8 MiB、最长 120
秒、上传须在 10 分钟内完成；双声道只识别左声道。本项目统一转为单声道
16 kHz、16 位 PCM WAV。

视频按 110 秒切片并保留 2 秒重叠，最多发送 3 段；超过覆盖范围时保留已完成转写，
并记录 `asr_truncated_after_three_segments`。返回结构只保留 `request_id`、
`text`、`duration_ms` 和 `speaker: "unknown"`。不传声纹，不调用说话人切分，
不根据评论或字幕补出说话人身份。

ASR 按刊例价每小时 0.78 元预留，不足 1 秒按 1 秒；限时半价不写死。408、413、
429、503、504 均只记录可重试状态，本轮不自动重试，避免静默追加费用。

## 3. 预算账本

默认账本为 `private/media-review-budget.jsonl`，每天按 `Asia/Shanghai` 分账，
默认软上限 5 元。它是本地 JSONL 事件流，不进入版本库、MySQL 或容器。

每个调用先写 `reserve`：

```json
{"actual_cny":null,"day":"2026-12-29","estimated_cny":"0.020000","event":"reserve","kind":"vision","recorded_at":"2026-12-29T01:00:00+00:00","reservation_id":"...","schema_version":"media-review-budget-ledger-v1"}
```

调用后写同 `reservation_id` 的 `settle`，并记录 `actual_cny`。读取时，

```text
当日已占用金额 = 已结算金额 + 尚未结算的整笔预留
```

任何新调用都必须满足“当日已占用金额 + 本次预留不超过软上限”。达到或不足时
返回 `daily_budget_limit_reached`，已完成证据继续保留，不自动提高上限、不重试。
进程中断留下的预留继续占额，宁可低估剩余额度，也不低估可能费用。外部调用失败
时，响应带回完整用量则按实际结算，否则按整笔预留保守结算。

## 4. 本地加密身份库

身份库默认位于 `private/media-identity-vault/`，`private/` 已加入
`.gitignore`。写入前还会检查：若目录位于 Git 工作树，必须被 Git 忽略。

```text
private/media-identity-vault/
├── vault.json
├── embeddings.enc
└── enrollment-log.jsonl
```

- `vault.json`：只含格式版本、随机库标识、密钥标识、加密算法、数量、时间和
  阈值占位；不含姓名、原始样本、特征向量或外部服务信息。
- `embeddings.enc`：使用 Fernet（AES-128-CBC 与 HMAC-SHA-256 认证组合）加密。
  密文内才保存本地主体映射、模型版本、样本 SHA-256 和特征向量。
- `enrollment-log.jsonl`：只记录主体键、类型、模型、样本哈希、确认人和时间，
  不记录特征向量或原始样本内容。

随机密钥由 macOS 钥匙串服务 `weibo-beagle-qianqian.media-identity.v1` 保存；
密钥不写入项目目录、`.env`、日志或数据库。目录权限为 `0700`，文件权限为
`0600`。非 macOS 环境只允许测试注入内存密钥库，不提供明文密钥降级。

首期代码只定义四个主体：小杨、儿子、女儿为本地人脸特征，钱钱为犬只外观特征。
成人的单次清单最多 5 个样本，未成年人默认最多 1 个样本；这只是保存上限，不是
授权自动采样的依据。P0 不包含人脸、犬只或声纹特征提取模型。

### 4.1 人工确认

`enroll` 先展示主体、用途、模型版本和每个样本哈希。操作者必须完整输入主体标识，
之后逐个回答 `y` 才纳入该样本；任一主体确认失败或没有样本被接受时，不修改
身份库。一次命令只处理一个主体，不提供跳过确认的参数，不扫描目录，不从微博
历史记录抓图，也不复制原始参考媒体。

离线特征清单格式为 `offline-feature-bundle-v1`。清单必须声明主体、类型、模型、
版本和样本 SHA-256，特征向量必须是有限数字且维度一致。P2 以后若更换模型或阈值，
必须重新确认样本并在本地重新验收；本轮没有匹配函数。

## 5. 取证任务与证据

任务来源只有两种：

1. 人工指定本地 SQLite 中的微博 ID；只读 `posts.pics_json` 与 `raw_json`。
2. 人工准备的任务 JSON，写明 `post_id`、`candidate_keys` 和媒体 URL。

数据库没有保存可直接下载的视频地址时，不访问微博接口刷新，媒体保持不可用。
公开下载器只接受新浪图床和微博 CDN 的 HTTPS 地址，拒绝账号密码 URL、重定向到
其他域名和超限文件。图片本地安全上限 32 MiB，视频为项目自定的 256 MiB；这些
是本机下载限制，不表示服务端接受同样大小的视频。

图片先由本机 `ffmpeg` 转码一次，再做 Vision。视频先由 `ffprobe` 读取时长和音轨，
再由本机 `ffmpeg` 提取首尾与均匀时间点，最多 6 帧；末帧保留 500 ms 余量，
避免落在编码器尾部无法稳定出帧的位置。逐帧做 Vision；没有音轨时 ASR 为
`not_applicable`，不把缺失当成否定证据。

输出格式为 `multimodal-evidence-v1`：

```json
{
  "schema_version": "multimodal-evidence-v1",
  "post_id": "example",
  "candidate_keys": [],
  "media": [
    {
      "index": 0,
      "kind": "video",
      "source_url_sha256": "...",
      "status": "processed",
      "duration_ms": 14300,
      "frames": [{"time_ms": 0, "vision": {"status": "ok"}}],
      "asr": {
        "status": "ok",
        "segments": [
          {
            "start_ms": 0,
            "end_ms": 14300,
            "status": "ok",
            "text": "匿名转写",
            "speaker": "unknown"
          }
        ]
      }
    }
  ],
  "observations": [
    {
      "kind": "visible_action",
      "value": "狗躺在床上",
      "source": "vision",
      "modality": "video",
      "frame_ms": 0,
      "confidence": null
    }
  ],
  "limitations": ["speaker_identity_not_available"],
  "budget": {"limit_cny": "5.000000", "estimated_cny": "0.010000", "calls": 1},
  "cleanup": {"status": "removed"}
}
```

每条观察必须带来源、模态和帧时间或音频起止时间。模型未给置信度时写 `null`，
不用猜测补齐。`local_identity` 不是本阶段的来源；`limitations` 始终说明说话人
身份和本地身份匹配未启用。证据文件只保留文本、哈希、时间、请求标识、成本与
错误类型，不保留原始媒体 URL。

## 6. 失败降级与清理

媒体 URL 失效、下载禁用、下载失败、转码失败或视频探测失败时，该媒体标记
`unavailable`；单个模态失败不阻塞其他模态。Vision 拒答标为 `blocked`；服务
失败标为 `unavailable` 并保留状态码、请求标识、终止原因和是否可重试；达到预算
上限标为 `budget_limit_reached`。各模态正常完成且缺失项有明确原因时为
`processed`，只有一部分成功时为 `partial`。

每次 `evidence` 使用独立临时目录。原始下载、转码图、截帧和 WAV 切片只存在该
目录；无论成功、降级还是中途异常，都在 `finally` 中递归删除。删除失败时证据
只记录临时路径和错误类型，不把媒体搬回仓库。`inspect` 完全不下载媒体。

## 7. 隐私与请求边界

- `media_review.py` 不导入 `media_identity.py`；任务文件没有身份字段可传入。
- Vision 请求由固定提示词和规范化图片字节组成，不发送微博正文、候选键、本地
  主体、参考样本、指纹、阈值或匹配结果。
- ASR 请求只发送固定文件名的匿名音频，不发送主体或匹配信息。
- 公开媒体下载器不设置 `WEIBO_COOKIE`、数据库密码或模型凭据，重定向重新校验
  域名。
- 日志与错误只保存错误类型、状态码和请求标识，不保存完整响应体、密钥或 Cookie。
- 本轮没有原始人脸、犬只、音频样本，没有声纹、说话人识别、情绪识别或本地
  身份匹配。

## 8. 本轮验收与停止点

离线单测必须覆盖：拒绝建档、逐样本确认、密文不含明文主体和向量、元数据不含
特征、预算预留和软上限、mock Vision 与 ASR、视频帧、匿名 `speaker`、拒答与
服务失败降级、预算触发后保留证据、默认零外部请求以及成功和异常路径的临时
目录清理。安全检查确认每日入口、MySQL、云托管、小程序和运营数据路径没有改动。

本轮交付到 P1 代码与离线测试。P2 的本地匹配、真实模型与阈值校准，P3 接入每日
入口，P4 声纹和说话人切分均等待用户另行确认；真实 API 联调也必须先确认凭据
来源与费用。
