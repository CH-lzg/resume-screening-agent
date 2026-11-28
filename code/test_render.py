"""报告渲染节点的回归测试。

跑法（仓库根目录）：

    pip install pytest
    pytest code/ -v
"""

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from render_node import EMPTY_TEXT, main as render_main, render

SCORES = {
    "total": 65.0,
    "max": 100.0,
    "threshold": 60.0,
    "passed": True,
    "capability_subtotal": 65.0,
    "bonus_subtotal": 0.0,
    "hard_check": [{"item": "本科", "type": "学历", "state": "pass", "evidence": "原文命中"}],
    "items": [
        {"name": "RAG", "kind": "capability", "weight": 30,
         "max_score": 30.0, "score": 30.0, "state": "matched", "evidence": "命中「RAG」"},
        {"name": "AI 实习", "kind": "bonus", "weight": 10,
         "max_score": 10.0, "score": 0.0, "state": "absent", "evidence": "简历明确标注无「实习」"},
    ],
}

SCORES_JSON = json.dumps(SCORES, ensure_ascii=False)


def test_render_contains_verdict_and_total():
    report = render(SCORES_JSON, "示例评语。")
    assert "通过" in report
    assert "65.0" in report
    assert "示例评语。" in report


def test_render_labels_states():
    """absent 必须渲染成「明确不具备」，不能和 missing 混用。"""
    report = render(SCORES_JSON, "评语")
    assert "明确不具备" in report


def test_render_escapes_pipe_in_cell():
    """单元格里的竖线会破坏表格，必须转义。"""
    data = dict(SCORES, items=[
        {"name": "算分 | 关键词", "kind": "capability", "weight": 10,
         "max_score": 10.0, "score": 10.0, "state": "matched", "evidence": "x"},
    ])
    report = render(json.dumps(data, ensure_ascii=False), "评语")
    assert "算分 ／ 关键词" in report


def test_render_empty_scores_returns_hint():
    assert render("", "评语") == EMPTY_TEXT
    assert render("not a json", "评语") == EMPTY_TEXT


def test_main_accepts_missing_content():
    """画布上评语变量可能叫 missing_content，main 要能接。"""

    class Args:
        params = {"scores_json": SCORES_JSON, "missing_content": "缺失项说明"}

    out = asyncio.run(render_main(Args()))
    assert "缺失项说明" in out["report_md"]


def test_no_comment_omits_section():
    """没有评语时整节省略，不输出「未生成评语」这种像故障的占位。"""
    report = render(SCORES_JSON, "")
    assert "评语" not in report
    assert "未生成评语" not in report
    # 其余内容照常
    assert "简历初筛评估报告" in report
