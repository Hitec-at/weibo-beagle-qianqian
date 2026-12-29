"""项目配置：路径、检索关键词、筛选阈值。

所有可调参数优先从 .env 读取，未设置则用这里的默认值。
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_env() -> None:
    """读取项目根目录 .env（仅补全未设置的环境变量，不覆盖已有值）。"""
    p = BASE_DIR / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_env()


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


# ---- 目标账号 ----
TARGET_UID = os.environ.get("WEIBO_UID", "3866429224").strip()
TARGET_SCREEN_NAME = os.environ.get("WEIBO_SCREEN_NAME", "比格钱钱").strip()
SNAPSHOT_CUTOFF = os.environ.get("SNAPSHOT_CUTOFF", "2026-11-09").strip()

# ---- 迷因关键词（命中即入选迷因合集）----
MEME_KEYWORDS = [
    "dsnmd",
    "DSNMD",
    "吃屎",
    "有屎的纸尿裤",
    "纸尿裤里面的屎",
    "垃圾桶",
    "抢小孩零食",
    "抢零食",
    "小胖狗",
    "胖狗",
    "瘦了",
    "比照片瘦",
    "瘦是一种错觉",
    "瘦了一点",
    "胖吗",
    "胖的还在吃",
    "减肥失败",
    "钱钱的快递",
    "您的快递正在打包",
    "您的快递📦正在打包",
]

# ---- 互动账号线索（只用于找候选，公开判定见 interaction_rules.py）----
INTERACT_KEYWORDS = [
    "比格犬受害者联盟",
    "比害盟",
    "金毛巴士",
]

# ---- 互动语义候选线索（仅在关系语境同时出现时复查，不参与自动公开）----
INTERACT_CONTEXT_CANDIDATE_TERMS = ["软肋"]
INTERACT_RELATION_CONTEXT_TERMS = [
    "比格犬受害者联盟",
    "比害盟",
    "比盟",
    "萌钱",
]

# ---- 花名册（历史称“钱村花名”，只用于正文索引，不单独触发 N宗罪）----
# 已从小程序“i钱创作”子目录提为独立一级入口的条目。
TOP_LEVEL_MEME_SLUGS = frozenset({"chongni"})

# key 是对外稳定的称呼标识；name/description 是“花名册”页面文案。
ENTITY_ALIAS_DEFINITIONS = [
    {
        "key": "cunzhang",
        "name": "村长",
        "description": "大家叫钱钱“村长”，钱田村梗的头号称呼。",
        "terms": ["村长"],
        "visible": True,
    },
    {
        "key": "yang-qianqian",
        "name": "杨钱钱",
        "description": "小杨和钱钱的合体称呼，自带家属感。",
        "terms": ["杨钱钱"],
        "visible": True,
    },
    {
        "key": "pang-xifu",
        "name": "胖媳妇",
        "description": "调侃钱钱圆润的称呼。",
        "terms": ["胖媳妇"],
        "visible": False,
    },
    {
        "key": "lao-zhu",
        "name": "老猪",
        "description": "听着像嫌弃，其实是粉丝对钱钱的亲昵称呼。",
        "terms": ["老猪"],
        "visible": True,
    },
    {
        "key": "hua-zhu",
        "name": "花猪",
        "description": "形容钱钱三色毛和乡土气质的爱称。",
        "terms": ["花猪"],
        "visible": True,
    },
    {
        "key": "qian-fei",
        "name": "钱妃",
        "description": "宫斗故事里的称呼。",
        "terms": ["钱妃"],
        "visible": False,
    },
    {
        "key": "qian-qian",
        "name": "浅钱",
        "description": "粉丝在评论里对钱钱的候选称呼，暂不公开展示。",
        "terms": ["浅钱", "浅钱哥", "浅浅哥"],
        "visible": False,
    },
    {
        "key": "gonggong",
        "name": "公公",
        "description": "粉丝在互动评论里给钱钱起的戏称。",
        "terms": ["公公"],
        "visible": True,
    },
    {
        "key": "pang-tou-yu",
        "name": "胖头鱼",
        "description": "粉丝给钱钱起的新外号，圆滚滚、脑袋大，像一条胖头鱼。",
        "terms": ["胖头鱼", "湘西胖头鱼"],
        "visible": True,
        "catalog_visible": False,
    },
]

# 保留旧常量供历史脚本和测试读取；定义以 ENTITY_ALIAS_DEFINITIONS 为准。
ENTITY_ALIASES = [
    item["name"] for item in ENTITY_ALIAS_DEFINITIONS
]
PUBLIC_ENTITY_ALIAS_DEFINITIONS = [
    item for item in ENTITY_ALIAS_DEFINITIONS if item.get("visible", True)
]
CATALOG_ENTITY_ALIAS_DEFINITIONS = [
    item
    for item in PUBLIC_ENTITY_ALIAS_DEFINITIONS
    if item.get("catalog_visible", True)
]

# ---- 高清图筛选：转评总数（转+评）> 阈值 ----
PHOTO_MIN_ENGAGEMENT = env_int("PHOTO_MIN_ENGAGEMENT", 100)

# ---- 反爬 ----
RATE_MIN_SEC = env_float("RATE_MIN_SEC", 4.0)
RATE_MAX_SEC = env_float("RATE_MAX_SEC", 8.0)
PAGES_PER_BREAK = env_int("PAGES_PER_BREAK", 30)
BREAK_MIN_SEC = env_int("BREAK_MIN_SEC", 120)
BREAK_MAX_SEC = env_int("BREAK_MAX_SEC", 300)
DAILY_MAX_REQUESTS = env_int("DAILY_MAX_REQUESTS", 1000)
FETCH_LONGTEXT = os.environ.get("FETCH_LONGTEXT", "1") == "1"
FETCH_PIC_INFO = os.environ.get("FETCH_PIC_INFO", "1") == "1"

# ---- 公网视频代理 ----
# 登录态刷新只作为显式启用的兼容路径。公网默认使用游客接口，不读取 Cookie。
ENABLE_VIDEO_REFRESH = os.environ.get("ENABLE_VIDEO_REFRESH", "0") == "1"
ENABLE_GUEST_VIDEO_REFRESH = (
    os.environ.get("ENABLE_GUEST_VIDEO_REFRESH", "1") == "1"
)
VIDEO_CACHE_REFRESH_SECONDS = env_int("VIDEO_CACHE_REFRESH_SECONDS", 600)
VIDEO_REFRESH_COOLDOWN_SECONDS = env_int("VIDEO_REFRESH_COOLDOWN_SECONDS", 60)

# ---- 存储 ----
_DB_RAW = os.environ.get("DB_PATH") or str(BASE_DIR / "data" / "weibo.db")
DB_PATH = Path(_DB_RAW)
if not DB_PATH.is_absolute():
    DB_PATH = BASE_DIR / DB_PATH

_LEDGER_DB_RAW = os.environ.get("REQUEST_LEDGER_DB") or str(DB_PATH)
LEDGER_DB_PATH = Path(_LEDGER_DB_RAW)
if not LEDGER_DB_PATH.is_absolute():
    LEDGER_DB_PATH = BASE_DIR / LEDGER_DB_PATH

SAVE_RAW = os.environ.get("SAVE_RAW", "1") == "1"
