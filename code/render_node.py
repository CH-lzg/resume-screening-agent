"""简历初筛 · 报告渲染代码节点

职责单一：把结构化的打分结果和评语，按固定模板渲染成 markdown。
不调用模型、不做判断、不输出任何原始 JSON。
"""

import json
import re

# 状态 → 中文标签。措辞在这里统一，避免上游各处各写一套。
STATE_LABEL = {
    "matched": "命中",
    "weak": "仅提及",
    "absent": "明确不具备",
    "missing": "未提及",
}

HARD_LABEL = {
    "pass": "命中",
    "unknown": "需人工核对",
}

EMPTY_TEXT = "本次解析出错，请确认简历为文字版 PDF，或稍后重试。"


def _to_text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:
        return str(value)


def _load(raw):
    """清洗代码块标记后解析 JSON。"""
    text = _to_text(raw).strip()
    if not text:
        return None
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S).strip()
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _cell(text):
    """表格单元格转义：竖线会破坏 markdown 表格，换行会断行。"""
    value = _to_text(text).replace("|", "／").replace("\n", " ").strip()
    return value or "-"


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _items_table(items, empty_hint):
    if not items:
        return ">" + empty_hint + "\n"

    lines = [
        "| 能力项 | 权重 | 满分 | 得分 | 状态 | 证据 |",
        "|---|---|---|---|---|---|",
    ]
    for item in items:
        lines.append("| {} | {} | {} | {} | {} | {} |".format(
            _cell(item.get("name")),
            _num(item.get("weight")),
            _num(item.get("max_score")),
            _num(item.get("score")),
            STATE_LABEL.get(item.get("state"), _cell(item.get("state"))),
            _cell(item.get("evidence")),
        ))
    return "\n".join(lines) + "\n"


def _hard_table(checks):
    if not checks:
        return ">未设置硬性门槛。\n"

    lines = [
        "| 条件 | 类型 | 判定 | 说明 |",
        "|---|---|---|---|",
    ]
    for check in checks:
        lines.append("| {} | {} | {} | {} |".format(
            _cell(check.get("item")),
            _cell(check.get("type")),
            HARD_LABEL.get(check.get("state"), _cell(check.get("state"))),
            _cell(check.get("evidence")),
        ))
    return "\n".join(lines) + "\n"


def render(scores_json, comment):
    data = _load(scores_json)
    if not data or "total" not in data:
        return EMPTY_TEXT

    total = _num(data.get("total"))
    max_score = _num(data.get("max"), 100.0)
    threshold = _num(data.get("threshold"), 60.0)
    passed = bool(data.get("passed", total >= threshold))
    verdict = "通过" if passed else "未通过"

    all_items = data.get("items") or []
    cap_items = [i for i in all_items if i.get("kind") != "bonus"]
    bonus_items = [i for i in all_items if i.get("kind") == "bonus"]

    parts = []
    parts.append("# 简历初筛评估报告\n")
    parts.append("**结论：{}**　（总分 {} / {}，分数线 {}）\n".format(
        verdict, total, max_score, threshold))

    parts.append("| 项目 | 得分 | 满分 |")
    parts.append("|---|---|---|")
    parts.append("| 核心能力 | {} | 80 |".format(
        _num(data.get("capability_subtotal"))))
    parts.append("| 加分项 | {} | 20 |".format(
        _num(data.get("bonus_subtotal"))))
    parts.append("| **合计** | **{}** | **{}** |\n".format(total, max_score))

    parts.append("## 一、硬性门槛\n")
    parts.append("> 门槛只做提示，学历、专业等条件需人工核对原件。\n")
    parts.append(_hard_table(data.get("hard_check")))

    parts.append("## 二、核心能力明细\n")
    parts.append(_items_table(cap_items, "未设置核心能力项。"))

    parts.append("## 三、加分项明细\n")
    parts.append(_items_table(bonus_items, "未设置加分项。"))

    # 评语章节按需输出。画布上没有接评语节点时，硬塞一句「未生成评语」
    # 反而像出了故障——不如整节省略，报告本身已经是完整的。
    body = _to_text(comment).strip()
    if body:
        parts.append("## 四、评语\n")
        parts.append(body + "\n")

    return "\n".join(parts).strip()


async def main(args):
    params = getattr(args, "params", {}) or {}
    # 评语节点在不同画布上可能叫 comment，也可能直接叫 missing_content
    comment = params.get("comment") or params.get("missing_content")
    report = render(params.get("scores_json"), comment)
    # 输出变量名由画布上的声明决定，改不了代码就得跟着画布走。
    # 有的画布是 report_md，有的沿用了早期拼写 report_markown。
    # 两个键都返回，画布取哪个都能拿到正文，不至于因为差一个字母输出空报告。
    return {"report_md": report, "report_markown": report}


if __name__ == "__main__":
    demo_scores = {
        "total": 60.0,
        "max": 100.0,
        "threshold": 60.0,
        "passed": True,
        "capability_subtotal": 45.0,
        "bonus_subtotal": 15.0,
        "hard_check": [
            {"item": "本科及以上", "type": "学历", "state": "pass",
             "evidence": "原文命中"}
        ],
        "items": [
            {"name": "RAG", "kind": "capability", "weight": 30,
             "max_score": 34.3, "score": 34.3, "state": "matched",
             "evidence": "命中「rag」"},
            {"name": "算分逻辑 | 关键词", "kind": "capability", "weight": 20,
             "max_score": 22.9, "score": 11.4, "state": "weak",
             "evidence": "仅提及，未见项目支撑"},
            {"name": "AI 实习", "kind": "bonus", "weight": 20,
             "max_score": 20.0, "score": 20.0, "state": "absent",
             "evidence": "简历明确标注无「实习」"},
        ],
    }
    print(render(json.dumps(demo_scores, ensure_ascii=False), "示例评语。"))
