"""“萌钱互动”的唯一分类口径。

2026-12-15 人工审核过的 249 条候选以 ID 锁定结果：A/B 公开，C/D 不公开。
后续新微博不沿用宽泛的账号命中规则，只允许满足高精度上下文规则的内容公开；
其余保留为待审核候选，由 ``scripts/audit_interactions.py`` 继续复查。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import config

REVIEWED_AT = "2026-12-15"
REVIEW_SOURCE = "docs/review/miniapp-interaction-review-2026-12-15.json"

REVIEWED_CP_IDS = frozenset(
    """
    5284063264377508 5282988876111199 5031500027790378 4999630678658266
    4999596697459538 4957893105025251 4933268853491942
    """.split()
)

REVIEWED_B_INTERACTION_IDS = frozenset(
    """
    5361870099973560 5355727770092328 5354602308569996 5354221743377812
    5329311997371940 5328981800782005 5322451644057546 5305770147318012
    5292429624480366 5279700547012623 5276340506591600 5271051718367330
    5267099607115051 5267062100592419 5266300680017996 5262696073139741
    5258943374822361 5256910447839775 5255783987546194 5253544777090002
    5250224181482192 5249155467578969 5247447661019419 5235163434584636
    5234695987790454 5232485445143926 5227934735401670 5224573501179079
    5223184280588388 5217386802450145 5215186823682254 5211884040487217
    5208689395109134 5207577501631643 5201114257433096 5198072554720370
    5190474203400620 5188654362529790 5187586372929139 5185370612042905
    5181389411454111 5180306837210588 5179725069685398 5178135483777914
    5174151925207550 5173385996536863 5168158881094891 5166681653251474
    5166281250835053 5163419230275759 5161614455079645 5161420414784886
    5160709089920451 5158965101991398 5154484397539401 5138740873003950
    5132157876441389 5128477717825204 5128238714851715 5128238378518251
    5127896925210865 5127883427947790 5120297689415933 5118011079398817
    5117944885155159 5117765751670312 5117721920151063 5115446806188047
    5112614500437297 5111239875235693 5109267564593521 5105734847561987
    5096935952222262 5096322992444481 5094404169404254 5090827238116845
    5089829610851567 5089501325823238 5089468814202232 5087509498039672
    5086088198098278 5081453217977579 5078051467560090 5075275675078009
    5069161225259887 5065862773739473 5064721937989967 5064721743220105
    5060137295290519 5058296913069535 5054392040950730 5052174562232005
    5049814108603615 5048504836163042 5046303106534354 5045592449878564
    5045273036590995 5041258609773451 5040420858105634 5039664830612465
    5039662508802553 5039652849846272 5038701570953372 5038618439844487
    5037671602979679 5037312909775287 5036524425188915 5033573717378543
    5033309317105938 5030341523276522 5030078006428677 5028551885587147
    5024262417811381 5021946204389844 5020326025495410 5019020875010798
    5016652269753160 5016314717934633 5014852896824006 5013657391990731
    5008677792383259 5007582018670647 5006503834813560 5001777474175145
    4999631933276810 4999167015913394 4999118208373914 4998898467213423
    4998085872718649 4996304093054288 4994902106835733 4994539930780213
    4994086950666994 4991634804837766 4990175352462936 4987616136531128
    4986908578682657 4986781699409674 4986565232689341 4985086875536838
    4984772946301560 4984641637582134 4984004927559905 4983220401604874
    4982509058396175 4980259793404871 4978877187491491 4978844626324269
    4977836360468518 4976413352924902 4976391098204949 4959718667455815
    4959017488353110 4958243484336405 4957918276093984 4956454056888098
    4953786219496193 4952386268827804 4949892655744760 4949861390618110
    4949089782075329 4944349281913365 4943649874641942 4942342344676812
    4942244114596346 4939658420814342 4938258255186940 4937850875809485
    4936575076540786
    """.split()
)

REVIEWED_UNRELATED_IDS = frozenset(
    """
    5310546057628442 5294921252603651 5293006660832543 5257848929912706
    5250614535918121 5247736120350293 5228269055246555 5148469807811256
    5147118809909337 5145285513447213 5140582603689756 5115859106531882
    5115398443501221 5075012467295694 5074945379926662 5072446206253584
    5068390077828615 5067701469057520 5065854323261720 5063682722372587
    5059689450312516 5059409839657301 5054729545848598 5050549310850376
    5044835035907023 5044515977298490 5044491238511473 5044170919513537
    5038254323928340 5020208639250017 5020208026618394 5012191283774725
    5007233723401545 5006042225968577 4998134084929973 4996703284891590
    4995931300698955 4943753053995181 4942735138097187 4940437393246855
    4938620236464773 4935187906955423
    """.split()
)

REVIEWED_UNSURE_IDS = frozenset(
    """
    5358934514995236 5329276656424216 5321774371968975 5268125978460478
    5267109558884679 5267054858871795 5267004099658530 5265250316194738
    5261103000979892 5256507671446687 5178300390967745 5127929707897624
    5116589190419546 5097669253140582 5093761205931935 5086551671574455
    5027118297126603 5025938847040601 5023525046586524 5017319909098160
    5010084851613920 5002893258130801 4999618461174122 4995155372803093
    4994897111422258
    4989475987391976 4980646752289766 4976716764677229 4949545731228901
    4943699694323839 4933961367160822
    """.split()
)

REVIEWED_PUBLIC_IDS = REVIEWED_CP_IDS | REVIEWED_B_INTERACTION_IDS
REVIEWED_EXCLUDED_IDS = REVIEWED_UNRELATED_IDS | REVIEWED_UNSURE_IDS

CP_SIGNALS = (
    "萌钱",
    "官宣",
    "高调示爱",
    "回避型依恋",
    "愚人节限定糖",
    "炒CP",
    "炒 CP",
    "钱妻",
    "钱夫",
    "亲事",
    "希望他们结婚",
    "结婚的人非常多",
)

QIANQIAN_SIGNALS = tuple(
    dict.fromkeys(
        (
            "比格钱钱",
            "钱钱",
            "小杨",
            "比钱格格",
            "钱田村",
            "钱村",
            *(term for entry in config.ENTITY_ALIAS_DEFINITIONS for term in entry["terms"]),
        )
    )
)

UNRELATED_SIGNALS = (
    "流浪狗",
    "流浪猫",
    "救助",
    "救援",
    "救助站",
    "救助人",
    "繁殖犬",
    "领养",
    "领养代替购买",
    "寻狗",
    "寻主",
    "走失",
    "献血",
    "输血",
    "狗肉车",
    "狗肉馆",
    "实验犬",
    "动物实验",
    "安乐死",
    "安乐",
    "遗弃",
    "虐待",
    "时事",
    "新闻",
    "热搜",
    "法院",
    "警方",
    "通报",
    "捐款",
    "筹款",
    "灾",
    "政治",
    "战争",
    "疫情",
    "抑郁",
    "肿瘤",
    "病死",
    "绝育",
    "派出所",
    "公安机关",
    "警方通报",
    "求扩散",
    "求转发",
    "帮转",
    "急寻",
    "收留",
)

DIRECT_ADDRESS_SIGNALS = (
    "@比格犬受害者联盟",
    "@比害盟",
    "@金毛巴士",
    "金毛巴士",
)


@dataclass(frozen=True)
class InteractionDecision:
    """一次“萌钱互动”判定，审计与正式分类共用。"""

    group: str
    signals: tuple[str, ...]
    reason: str
    matched_by: str

    @property
    def published(self) -> bool:
        return self.group in {"A", "B"}

    @property
    def is_cp(self) -> bool:
        return self.group == "A"


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _iter_statuses(value: Any) -> list[dict]:
    statuses: list[dict] = []
    current = value
    seen: set[str] = set()
    while isinstance(current, dict):
        statuses.append(current)
        next_value = current.get("retweeted_status")
        marker = str(current.get("idstr") or current.get("id") or "")
        if marker:
            if marker in seen:
                break
            seen.add(marker)
        current = next_value
    return statuses


def raw_status_context(raw_json: Any) -> dict:
    """从转发链提取正文、用户名和媒体标题，不输出原始载荷。"""
    if isinstance(raw_json, dict):
        raw = raw_json
    else:
        try:
            raw = json.loads(raw_json or "{}")
        except (TypeError, ValueError):
            raw = {}
    statuses = _iter_statuses(raw)
    texts: list[str] = []
    users: list[str] = []
    for status in statuses:
        text = _text(status.get("text_raw") or status.get("text"))
        if text and text not in texts:
            texts.append(text)
        user = status.get("user") or {}
        name = _text(user.get("screen_name"))
        if name and name not in users:
            users.append(name)
    media_titles: list[str] = []
    for status in statuses:
        mix = status.get("mix_media_info") or {}
        for item in mix.get("items") or []:
            data = item.get("data") or {}
            title = _text(
                data.get("kolt_title")
                or data.get("content2")
                or data.get("content1")
            )
            if title and title not in media_titles:
                media_titles.append(title)
    return {
        "texts": texts,
        "users": users,
        "media_titles": media_titles,
        "combined_text": "\n".join(texts + media_titles),
    }


def post_context(post: dict[str, Any]) -> dict:
    """读取当前正文与转发链；缺少 raw_json 时仍可按正文判定。"""
    context = raw_status_context(post.get("raw_json") or "{}")
    current = _text(post.get("text_plain") or post.get("text"))
    if current and current not in context["texts"]:
        context["texts"].insert(0, current)
        context["combined_text"] = "\n".join(
            context["texts"] + context["media_titles"]
        )
    return context


def candidate_hits(post: dict[str, Any]) -> list[str]:
    """返回互动账号线索；这里只决定是否需要审核，不决定是否公开。"""
    haystack = f"{post.get('text_plain') or ''}\n{post.get('retweeted_user') or ''}"
    return [keyword for keyword in config.INTERACT_KEYWORDS if keyword in haystack]


def contextual_candidate_hits(post: dict[str, Any]) -> tuple[str, ...]:
    """返回需与关系语境共现的语义候选线索，不参与自动公开。"""
    haystack = f"{post.get('text_plain') or ''}\n{post.get('retweeted_user') or ''}"
    term_hits = [
        term for term in config.INTERACT_CONTEXT_CANDIDATE_TERMS if term in haystack
    ]
    context_hits = [
        term for term in config.INTERACT_RELATION_CONTEXT_TERMS if term in haystack
    ]
    if not term_hits or not context_hits:
        return ()
    return tuple(dict.fromkeys([*term_hits, *context_hits]))


def _hits(text: str, terms: tuple[str, ...]) -> list[str]:
    lowered = text.lower()
    return [term for term in terms if term.lower() in lowered]


def _signals(*groups: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(item for group in groups for item in group))


def _high_precision_decision(context: dict) -> InteractionDecision:
    combined = context["combined_text"]
    cp_hits = _hits(combined, CP_SIGNALS)
    direct_hits = _hits(combined, DIRECT_ADDRESS_SIGNALS)
    qianqian_hits = _hits(combined, QIANQIAN_SIGNALS)
    unrelated_hits = [
        hit
        for hit in _hits(combined, UNRELATED_SIGNALS)
        if not (hit == "新闻" and "新闻发言人" in combined)
    ]

    if unrelated_hits:
        return InteractionDecision(
            group="C",
            signals=_signals(unrelated_hits),
            reason="命中救助、寻宠、时事或其他与钱钱无关的主题",
            matched_by="rule",
        )
    if cp_hits and qianqian_hits:
        return InteractionDecision(
            group="A",
            signals=_signals(direct_hits, cp_hits, qianqian_hits),
            reason="正文或转发链明确形成钱钱与互动账号的关系线或 CP 叙事",
            matched_by="rule",
        )
    if qianqian_hits:
        return InteractionDecision(
            group="B",
            signals=_signals(direct_hits, qianqian_hits),
            reason="互动账号线索与钱钱指代同时出现，语境明确指向钱钱",
            matched_by="rule",
        )
    return InteractionDecision(
        group="D",
        signals=_signals(direct_hits, cp_hits),
        reason="只有账号词或表达不满，缺少明确的钱钱或关系线语境",
        matched_by="rule",
    )


def _reviewed_decision(group: str, decision: InteractionDecision) -> InteractionDecision:
    reasons = {
        "A": "已人工审核确认为萌钱CP/关系线",
        "B": "已人工审核确认为普通但明确的钱钱互动",
        "C": "已人工审核确认与钱钱无关，不公开",
        "D": "已人工审核暂不公开，保留为复查候选",
    }
    signals = decision.signals
    if group == "A":
        signals = _signals(list(signals), ["人工审核", "萌钱CP"])
    elif group == "B":
        signals = _signals(list(signals), ["人工审核"])
    return InteractionDecision(
        group=group,
        signals=signals,
        reason=reasons[group],
        matched_by="curated",
    )


def evaluate_interaction(
    post: dict[str, Any], *, context: dict | None = None
) -> InteractionDecision | None:
    """判定单条微博是否属于“萌钱互动”；无账号或受限语义线索时返回 None。"""
    account_hits = candidate_hits(post)
    contextual_hits = contextual_candidate_hits(post)
    if not account_hits and not contextual_hits:
        return None
    context = context or post_context(post)
    rule_decision = _high_precision_decision(context)
    post_id = str(post.get("id") or "")
    if post_id in REVIEWED_CP_IDS:
        return _reviewed_decision("A", rule_decision)
    if post_id in REVIEWED_B_INTERACTION_IDS:
        return _reviewed_decision("B", rule_decision)
    if post_id in REVIEWED_UNRELATED_IDS:
        return _reviewed_decision("C", rule_decision)
    if post_id in REVIEWED_UNSURE_IDS:
        return _reviewed_decision("D", rule_decision)
    if not account_hits:
        return InteractionDecision(
            group="D",
            signals=contextual_hits,
            reason="仅命中需关系语境约束的语义检索词，保留为候选，不自动公开",
            matched_by="candidate",
        )
    return rule_decision
