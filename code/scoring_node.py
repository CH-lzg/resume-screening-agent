"""简历初筛 · 打分代码节点

设计原则：本节点不调用任何模型。输入确定，输出必然确定。
LLM 只负责「读」和「写」，算数一律在这里完成。
"""

import json
import re

# ---------- 可调参数 ----------
CAPABILITY_POOL = 80.0   # 核心能力折算总分
BONUS_POOL = 20.0        # 加分项折算总分
DEFAULT_WEIGHT = 10.0    # 权重缺失时的兜底值（缺省为 0 会导致该项满分变成 0/0）
WEAK_RATIO = 0.5         # 仅提及但无证据支撑时，得分取满分的一半
NEG_WINDOW = 12          # 否定词检测窗口（字符）
NEG_WORDS = ("无", "没有", "未", "不具备", "缺乏", "暂无", "未接触", "未参与")

# ---------- 工具函数 ----------


def _to_text(value):
    """任意入参转字符串；dict / list 走 JSON 序列化。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:
        return str(value)


def _load_struct(raw):
    """解析结构。

    模型输出的 JSON 常带 ```json 包裹，先清洗再解析；
    解析失败时退回正则，从半结构化文本里提取。
    这个兜底不是可选项——没有它，模型换个格式整条链路就断了。
    """
    text = _to_text(raw).strip()
    if not text:
        return None

    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S).strip()
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return _regex_fallback(cleaned)


def _regex_fallback(text):
    """从「- 名称：X，分值：30 | 关键词:a,b,c」这类文本中提取能力项。"""
    items = []
    pattern = re.compile(
        r"[-\u2022]\s*名称[:：]\s*(.+?)[，,]\s*分值[:：]\s*(\d+).*?关键词[:：]\s*(.+)"
    )
    for match in pattern.finditer(text):
        keywords = [k.strip() for k in re.split(r"[,，、]", match.group(3)) if k.strip()]
        items.append({
            "name": match.group(1).strip(),
            "weight": int(match.group(2)),
            "keywords": keywords,
        })
    if not items:
        return None
    return {"capabilities": items}


# LLM 输出的键名不受控：同一份提示词，这次返回 capabilities，下次可能返回「核心能力」，
# 单项里也可能写成 item / keyword / score。必须归一化到同一套字段再算，
# 否则键名一漂移，取到的是空列表，整份简历直接判 0 分——而且不会报任何错。
_KEY_ALIASES = {
    "capabilities": ("capabilities", "capability", "核心能力", "能力项", "技能项"),
    "bonus": ("bonus", "bonus_items", "加分项", "加分"),
    "hard_requirements": ("hard_requirements", "hard", "硬性要求", "硬性门槛", "门槛"),
    "threshold": ("threshold", "pass_score", "阈值", "及格线", "通过分"),
}
_ITEM_NAME_KEYS = ("name", "item", "title", "名称", "能力", "维度")
_ITEM_WEIGHT_KEYS = ("weight", "score", "分值", "权重", "占比")
_ITEM_KEYWORD_KEYS = ("keywords", "keyword", "关键词", "匹配词")


def _first(item, keys):
    """从单项里按候选键名取第一个非空值。"""
    if not isinstance(item, dict):
        return None
    for key in keys:
        value = item.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def _get(mapping, key, default=None):
    """按别名表取顶层字段，取到第一个非空即返回。"""
    if not isinstance(mapping, dict):
        return default
    for name in _KEY_ALIASES.get(key, (key,)):
        value = mapping.get(name)
        if value not in (None, "", [], {}):
            return value
    return default


def _norm_item(item):
    """把单项归一化成 {name, weight, keywords}。"""
    if not isinstance(item, dict):
        return {"name": _to_text(item).strip(), "weight": None, "keywords": []}
    keywords = _first(item, _ITEM_KEYWORD_KEYS) or []
    if isinstance(keywords, str):
        keywords = [k.strip() for k in re.split(r"[,，、;；/]", keywords) if k.strip()]
    return {
        "name": str(_first(item, _ITEM_NAME_KEYS) or "").strip(),
        "weight": _first(item, _ITEM_WEIGHT_KEYS),
        "keywords": [str(k).strip() for k in keywords if str(k).strip()],
    }


def _norm_items(items):
    """列表可能被模型写成 {"1": {...}} 这种对象，一并展开。"""
    if isinstance(items, dict):
        items = list(items.values())
    if not isinstance(items, list):
        return []
    return [_norm_item(item) for item in items]


def _weight_of(item):
    """取权重，取不到时用 DEFAULT_WEIGHT 兜底。"""
    try:
        value = float(item.get("weight"))
        if value > 0:
            return value
    except (TypeError, ValueError):
        pass
    return DEFAULT_WEIGHT


def _is_negated(text, start, end):
    """命中位置前后 NEG_WINDOW 个字符内是否出现否定词。

    解决的问题：简历写「实习经历：无」，关键词「实习」命中，
    系统反而给满分。这是关键词匹配最典型的失效方式。

    窗口必须限制在同一行内。简历常见的排版是：

        实习经历：无
        熟悉 RAG 与向量库基础

    「实习」在第 1 行被正确判为否定，但「rag」在第 2 行、位置约 10，
    向前 12 个字符会退到第 1 行，把那个「无」算到 RAG 头上，
    于是一个写明「熟悉 RAG」的候选人被判成「明确不具备 RAG」。
    修好了漏判，又引入误判——所以按行截断。
    """
    left = max(0, start - NEG_WINDOW)
    right = min(len(text), end + NEG_WINDOW)
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = len(text)
    segment = text[max(left, line_start):min(right, line_end)]
    return any(word in segment for word in NEG_WORDS)


def _match_one(item, corpus):
    """四态判定，返回 (state, evidence)。"""
    name = str(item.get("name") or "").strip()
    keywords = [str(k).strip() for k in (item.get("keywords") or []) if str(k).strip()]
    if not keywords and name:
        keywords = [name]

    lowered = corpus.lower()
    for keyword in keywords:
        pos = lowered.find(keyword.lower())
        if pos < 0:
            continue
        if _is_negated(corpus, pos, pos + len(keyword)):
            return "absent", "简历明确标注无「{}」".format(keyword)
        return "matched", "命中「{}」".format(keyword)

    if name and name.lower() in lowered:
        return "weak", "仅提及「{}」，未见项目或证据支撑".format(name)
    return "missing", "简历未体现，建议面试确认"


def _score(items, corpus, pool):
    """按权重归一化到 pool 分，返回 (小计, 明细)。"""
    if not items:
        return 0.0, []

    weights = [_weight_of(item) for item in items]
    total_weight = sum(weights) or 1.0
    subtotal = 0.0
    details = []

    for item, weight in zip(items, weights):
        state, evidence = _match_one(item, corpus)
        if state == "matched":
            ratio = 1.0
        elif state == "weak":
            ratio = WEAK_RATIO
        else:
            ratio = 0.0

        subtotal += weight * ratio
        details.append({
            "name": item.get("name") or "",
            "weight": round(weight, 1),
            "max_score": round(weight / total_weight * pool, 1),
            "score": round(weight * ratio / total_weight * pool, 1),
            "state": state,
            "evidence": evidence,
        })

    return round(subtotal / total_weight * pool, 1), details


def _check_hard(requirements, corpus):
    """硬性门槛只做提示，不做淘汰——学历等条件需要人工确认。"""
    if isinstance(requirements, dict):
        requirements = list(requirements.values())
    lowered = corpus.lower()
    results = []
    for req in requirements or []:
        # 门槛项可能是纯字符串，也可能叫 item 或 name
        if isinstance(req, str):
            item, kind = req.strip(), ""
        elif isinstance(req, dict):
            item = str(_first(req, _ITEM_NAME_KEYS + ("item",)) or "").strip()
            kind = str(req.get("type") or req.get("类型") or "").strip()
        else:
            continue
        if not item:
            continue
        hit = item.lower() in lowered
        results.append({
            "item": item,
            "type": kind,
            "state": "pass" if hit else "unknown",
            "evidence": "原文命中" if hit else "原文未出现，需人工核对",
        })
    return results


def score(resume_text, jd_struct, score_card=None):
    """主逻辑：纯函数，不依赖外部状态，便于本地测试。"""
    corpus = _to_text(resume_text)
    if not corpus.strip():
        return {"error": "简历文本为空，请确认上传的是文字版 PDF"}

    struct = _load_struct(jd_struct) or {}
    card = _load_struct(score_card) or {}
    if card:
        struct = card  # 用户显式传入的评分卡优先级最高

    capabilities = _norm_items(_get(struct, "capabilities"))
    bonus = _norm_items(_get(struct, "bonus"))

    cap_score, cap_detail = _score(capabilities, corpus, CAPABILITY_POOL)
    bonus_score, bonus_detail = _score(bonus, corpus, BONUS_POOL)

    for item in cap_detail:
        item["kind"] = "capability"
    for item in bonus_detail:
        item["kind"] = "bonus"

    total = round(cap_score + bonus_score, 1)
    try:
        threshold = float(_get(struct, "threshold") or 60)
    except (TypeError, ValueError):
        threshold = 60.0

    return {
        "total": total,
        "max": round(CAPABILITY_POOL + BONUS_POOL, 1),
        "threshold": threshold,
        "passed": total >= threshold,
        "capability_subtotal": cap_score,
        "bonus_subtotal": bonus_score,
        "hard_check": _check_hard(_get(struct, "hard_requirements"), corpus),
        "items": cap_detail + bonus_detail,
        "debug": {
            "capability_count": len(capabilities),
            "bonus_count": len(bonus),
            "corpus_length": len(corpus),
        },
    }


def _pick(params, *names):
    """从多个候选变量名里取第一个非空值。

    Coze 代码节点的入参名由画布上的连线决定，不同人搭出来的名字不一样
    （resume_text / resume_raw_text / output）。这里做一次兼容，避免
    因为变量名对不上而取到 None，直接返回「简历文本为空」。
    """
    for name in names:
        value = params.get(name)
        if value not in (None, "", [], {}):
            return value
    return None


async def main(args):
    params = getattr(args, "params", {}) or {}
    result = score(
        resume_text=_pick(params, "resume_text", "resume_raw_text", "output", "input"),
        jd_struct=_pick(params, "jd_struct"),
        score_card=_pick(params, "score_card"),
    )
    return {"scores_json": json.dumps(result, ensure_ascii=False)}
