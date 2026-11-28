"""打分节点的回归测试。

本文件只做本地验证，不参与扣子工作流。

跑法（仓库根目录）：

    pip install pytest
    pytest code/ -v
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scoring_node import DEFAULT_WEIGHT, _pick, _regex_fallback, _weight_of, score

RESUME = """实习经历：无
熟悉 RAG 与向量库基础，做过检索增强问答
用 FastAPI 写过接口，对接外部 API 完成数据同步
"""

JD = {
    "threshold": 60,
    "capabilities": [
        {"name": "RAG", "weight": 30, "keywords": ["rag", "向量库"]},
        {"name": "API 对接", "weight": 30, "keywords": ["api", "接口"]},
    ],
    "bonus": [
        {"name": "AI 实习", "weight": 20, "keywords": ["实习"]},
    ],
}


def _item(result, name):
    """按能力项名称取出明细。"""
    matched = [i for i in result["items"] if i["name"] == name]
    assert matched, "结果中找不到能力项：{}".format(name)
    return matched[0]


def test_negation_window_zeroes_bonus():
    """「实习经历：无」不得因为命中「实习」而拿分。"""
    item = _item(score(RESUME, JD), "AI 实习")
    assert item["state"] == "absent"
    assert item["score"] == 0.0


def test_negation_does_not_leak_across_lines():
    """上一行的「无」不能污染下一行的能力项。"""
    item = _item(score(RESUME, JD), "RAG")
    assert item["state"] == "matched"
    assert item["score"] == item["max_score"]


def test_matched_when_keyword_hit():
    item = _item(score(RESUME, JD), "API 对接")
    assert item["state"] == "matched"
    assert item["score"] > 0


def test_weak_when_only_name_mentioned():
    """只有能力名、无关键词支撑，判 weak 取半分。"""
    jd = {"capabilities": [{"name": "数据分析", "weight": 10, "keywords": ["pandas"]}]}
    item = _item(score("有较强的数据分析意识", jd), "数据分析")
    assert item["state"] == "weak"
    assert item["score"] == item["max_score"] * 0.5


def test_missing_when_not_mentioned():
    jd = {"capabilities": [{"name": "Kubernetes", "weight": 10, "keywords": ["k8s"]}]}
    item = _item(score("只会 Python", jd), "Kubernetes")
    assert item["state"] == "missing"
    assert item["score"] == 0.0


def test_missing_and_absent_wording_differ():
    """合规要求：「未提及」与「明确不具备」措辞必须不同。"""
    jd = {"bonus": [{"name": "实习", "weight": 10, "keywords": ["实习"]}]}
    negated = _item(score("实习经历：无", jd), "实习")
    missing = _item(score("做过课程设计", jd), "实习")
    assert negated["state"] == "absent"
    assert missing["state"] == "missing"
    assert negated["evidence"] != missing["evidence"]


def test_weight_fallback_never_zero():
    """缺 weight 时兜底 10.0，避免该项满分被算成 0/0。"""
    assert _weight_of({}) == DEFAULT_WEIGHT
    assert _weight_of({"weight": 0}) == DEFAULT_WEIGHT
    assert _weight_of({"weight": "abc"}) == DEFAULT_WEIGHT


def test_capability_and_bonus_pools():
    """核心能力满分 80、加分项满分 20，合计 100。"""
    result = score(RESUME, JD)
    assert result["max"] == 100.0
    cap_total = sum(i["max_score"] for i in result["items"] if i["kind"] == "capability")
    bonus_total = sum(i["max_score"] for i in result["items"] if i["kind"] == "bonus")
    assert round(cap_total, 1) == 80.0
    assert round(bonus_total, 1) == 20.0


def test_hard_requirement_check():
    """硬性门槛只标 pass / unknown，不做淘汰。"""
    jd = dict(JD, hard_requirements=[{"item": "本科", "type": "学历"}])
    assert score("本科 · 软件工程 · 2027 届\n" + RESUME, jd)["hard_check"][0]["state"] == "pass"
    assert score(RESUME, jd)["hard_check"][0]["state"] == "unknown"


def test_score_is_deterministic():
    """同一输入连续 10 次，结果必须完全一致。"""
    first = json.dumps(score(RESUME, JD), ensure_ascii=False, sort_keys=True)
    for _ in range(9):
        again = json.dumps(score(RESUME, JD), ensure_ascii=False, sort_keys=True)
        assert again == first


def test_regex_fallback():
    """模型输出非 JSON 时，从半结构化文本兜底解析。"""
    text = "- 名称：RAG，分值：30 | 关键词:rag,向量库\n- 名称：接口，分值：20 | 关键词:api"
    parsed = _regex_fallback(text)
    assert len(parsed["capabilities"]) == 2
    assert parsed["capabilities"][0]["weight"] == 30
    assert parsed["capabilities"][0]["keywords"] == ["rag", "向量库"]


def test_json_code_fence_is_cleaned():
    """模型常把 JSON 包在 ```json 里，必须能解析。"""
    wrapped = "```json\n" + json.dumps(JD, ensure_ascii=False) + "\n```"
    assert _item(score(RESUME, wrapped), "RAG")["state"] == "matched"


def test_empty_resume_returns_error():
    assert "error" in score("", JD)
    assert "error" in score("   ", JD)


def test_pick_accepts_alternate_param_names():
    """Coze 画布上入参可能叫 resume_raw_text 或 output，main 要能兼容。"""
    params = {"resume_raw_text": "简历正文", "jd_struct": "{}"}
    assert _pick(params, "resume_text", "resume_raw_text", "output") == "简历正文"
    assert _pick({"output": "PDF 文本"}, "resume_text", "resume_raw_text", "output") == "PDF 文本"


def test_pick_skips_empty_values():
    """空字符串 / None 要跳过，取下一个候选。"""
    params = {"resume_text": "", "resume_raw_text": "正文"}
    assert _pick(params, "resume_text", "resume_raw_text") == "正文"
    assert _pick({"resume_text": None}, "resume_text", "resume_raw_text") is None


def test_main_runs_with_alternate_names():
    """整条 main 入口在变量改名后仍能产出 scores_json。"""
    import asyncio

    from scoring_node import main as scoring_main

    class Args:
        params = {"resume_raw_text": RESUME, "jd_struct": JD}

    out = asyncio.run(scoring_main(Args()))
    data = json.loads(out["scores_json"])
    assert data["total"] > 0


# ---------- LLM 输出键名漂移 ----------
# 下面这份结构是扣子「JD解析器」的真实返回，不是假想：
# 它把 capabilities 写成「核心能力」、name 写成 item、keywords 写成 keyword、weight 写成 score。
# 代码节点若只认英文键名，取到空列表后整份简历判 0 分且不报错，所以必须归一化。

LLM_JD = {
    "核心能力": [
        {"item": "RAG", "keyword": ["rag", "向量库"], "score": 30},
        {"item": "API", "keyword": ["api", "接口"], "score": 25},
    ],
    "加分项": [
        {"item": "实习", "keyword": ["实习"], "score": 10},
    ],
}

SAME_JD_EN = {
    "threshold": 60,
    "capabilities": [
        {"name": "RAG", "weight": 30, "keywords": ["rag", "向量库"]},
        {"name": "API", "weight": 25, "keywords": ["api", "接口"]},
    ],
    "bonus": [
        {"name": "实习", "weight": 10, "keywords": ["实习"]},
    ],
}


def test_chinese_keys_from_llm_are_scored():
    """中文键名必须能算出分，而不是因为取不到列表判 0。"""
    data = score(RESUME, json.dumps(LLM_JD, ensure_ascii=False))
    assert data["debug"]["capability_count"] == 2
    assert data["debug"]["bonus_count"] == 1
    assert data["total"] > 0


def test_chinese_and_english_keys_give_same_score():
    """同一份语义，中英键名必须得到完全相同的分数。"""
    zh = score(RESUME, json.dumps(LLM_JD, ensure_ascii=False))
    en = score(RESUME, json.dumps(SAME_JD_EN, ensure_ascii=False))
    assert zh["total"] == en["total"]
    assert [i["state"] for i in zh["items"]] == [i["state"] for i in en["items"]]


def test_keyword_as_plain_string():
    """模型有时把 keyword 写成一串逗号分隔的文本，要能切开。"""
    struct = {"核心能力": [{"item": "RAG", "keyword": "rag, 向量库", "score": 30}]}
    data = score(RESUME, json.dumps(struct, ensure_ascii=False))
    assert data["items"][0]["state"] == "matched"


def test_chinese_threshold_and_hard_requirements():
    """threshold / hard_requirements 也要认中文键名。"""
    struct = {
        "阈值": 70,
        "硬性要求": [{"item": "本科", "type": "学历"}],
        "核心能力": [{"item": "RAG", "keyword": ["rag"], "score": 30}],
    }
    data = score(RESUME, json.dumps(struct, ensure_ascii=False))
    assert data["threshold"] == 70.0
    assert data["hard_check"][0]["item"] == "本科"
    assert data["hard_check"][0]["type"] == "学历"


def test_unknown_struct_shape_does_not_crash():
    """完全对不上的结构返回 0 分，但不能抛异常。"""
    data = score(RESUME, json.dumps({"foo": "bar"}, ensure_ascii=False))
    assert data["total"] == 0.0
    assert data["items"] == []
