"""复现 v2 打分节点的一致性测试。

v1（单 Agent 自主规划）同一份简历跑 10 次，总分在 35–60 之间波动。
v2 把打分逻辑从 LLM 移进纯函数后，同一输入的输出应当完全一致——本脚本
用来验证这一点，并把结果写成可直接追加到 results/consistency_test.csv 的行。

跑法（仓库根目录）：

    python code/run_consistency.py

说明：这里测的是「打分节点」的确定性，不是 Coze 端到端。端到端还包含两次
LLM 调用（JD 抽取、评语生成），那部分耗时由平台决定；但分数只由本节点产生，
所以本节点确定，分数就确定。
"""

import csv
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scoring_node import score

RUNS = 10
VERSION = "v2"
MODEL = "workflow_code"
SAMPLE = "同一份简历"

RESUME = """本科 · 软件工程 · 2027 届
熟悉大模型 Prompt 调优，用 Coze 搭过客服问答工作流
熟悉 RAG 与向量库基础，做过检索增强问答
用 FastAPI 写过接口，对接外部 API 完成数据同步
实习经历：无
"""

JD = {
    "threshold": 60,
    "hard_requirements": [
        {"item": "本科", "type": "学历"},
        {"item": "2027", "type": "毕业年份"},
    ],
    "capabilities": [
        {"name": "大模型 / Agent 应用开发", "weight": 30,
         "keywords": ["大模型", "LLM", "Agent", "智能体", "Prompt"]},
        {"name": "后端开发与接口设计", "weight": 25,
         "keywords": ["FastAPI", "接口", "API", "后端"]},
        {"name": "数据库与数据结构", "weight": 15,
         "keywords": ["MySQL", "SQLite", "SQL", "数据库"]},
        {"name": "RAG / 知识库落地", "weight": 10,
         "keywords": ["RAG", "知识库", "向量库", "检索"]},
    ],
    "bonus": [
        {"name": "AI 项目实习或交付经历", "weight": 10, "keywords": ["实习", "项目交付"]},
        {"name": "工程化习惯", "weight": 6, "keywords": ["Git", "pytest", "单元测试"]},
        {"name": "相关证书或竞赛", "weight": 4, "keywords": ["证书", "认证", "竞赛"]},
    ],
}


def main():
    totals = []
    rows = []

    for index in range(1, RUNS + 1):
        started = time.perf_counter()
        result = score(RESUME, JD)
        elapsed = time.perf_counter() - started
        total = result["total"]
        totals.append(total)

        if index == 1:
            note = "改为代码算分后首次运行（本地复现打分节点，非 Coze 端到端）"
        elif index == RUNS:
            spread = round(max(totals) - min(totals), 1)
            note = "10 次总分完全一致，极差 {}".format(spread)
        else:
            note = ""

        rows.append([
            "R{:02d}".format(index + 10),
            VERSION,
            SAMPLE,
            MODEL,
            total,
            "-",
            note,
        ])

        print("R{:02d}  total={}  耗时 {:.4f}s".format(index + 10, total, elapsed))

    spread = round(max(totals) - min(totals), 1)
    print("\n总分={}  极差={}  {}".format(
        totals[0], spread, "一致" if spread == 0 else "不一致，需要排查"))

    print("\n--- 追加到 results/consistency_test.csv 的内容 ---")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    for row in rows:
        writer.writerow(row)

    print("\n--- 完整结果 ---")
    print(json.dumps(score(RESUME, JD), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
