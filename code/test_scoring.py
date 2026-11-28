if __name__ == "__&#8203;main__":
    resume = "实习经历：无\n熟悉 RAG 与向量库基础\n对接外部 API 完成数据同步"
    jd = {
        "threshold": 60,
        "capabilities": [
            {"name": "RAG", "weight": 30, "keywords": ["rag", "向量库"]},
            {"name": "API 对接", "weight": 30, "keywords": ["api", "接口"]},
        ],
        "bonus": [
            {"name": "AI 实习", "weight": 20, "keywords": ["实习"]},
        ],
    }
    print(json.dumps(score(resume, jd), ensure_ascii=False, indent=2))
