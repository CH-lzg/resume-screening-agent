# 工作流结构与节点配置

> 平台：扣子（Coze）工作流
> 入参：`jd_text`（必填）、`resume_file`（必填）、`score_card`（选填，为空时使用默认评分卡）
> 出参：`report_md`（markdown 文本）

## 1. 整体流程

    开始
     ├─ resume_file → 文档解析 ───────────┐
     └─ jd_text     → JD 要求抽取 ────────┤
                                          ↓
                                     代码打分
                                          ↓
                                     评语生成
                                          ↓
                                     报告渲染
                                          ↓
                                        结束

三个设计约束：

1. **文档解析与 JD 抽取并行**，两者互不依赖，串行会平白多花一次等待
2. **分数只在「代码打分」节点产生**，任何 LLM 节点都不输出数字分数
3. **「评语生成」只接收分数与证据，不接收简历原文**，防止模型二次推断

## 2. 节点清单

| # | 节点 | 类型 | 输入 | 输出 | 关键配置 |
|---|---|---|---|---|---|
| 1 | 开始 | 开始 | — | `jd_text` / `resume_file` / `score_card` | `score_card` 选填 |
| 2 | 文档解析 | 插件 | `resume_file` | `resume_text` | 输出为空时走失败分支 |
| 3 | JD 要求抽取 | 大模型 | `jd_text` | `jd_struct` | temperature=0，输出 JSON |
| 4 | 代码打分 | 代码（Python3） | `resume_text` / `jd_struct` / `score_card` | `scores_json` | 不调用任何模型 |
| 5 | 评语生成 | 大模型 | `scores_json` | `comment` | temperature=0.3，禁止传入 `resume_text` |
| 6 | 报告渲染 | 代码（Python3） | `scores_json` / `comment` | `report_md` | 模板填充，输出 markdown |
| 7 | 结束 | 结束 | `report_md` | — | 只返回 `report_md` |

> 代码节点的 `main()` 对入参名做了兼容：打分节点接受
> `resume_text` / `resume_raw_text` / `output` 三种写法，渲染节点接受
> `comment` / `missing_content`。画布上变量名不同也能取到值。
> 改造已有工作流的完整步骤见 [`coze-checklist.md`](coze-checklist.md)。

> 早期版本曾在「文档解析」和「代码打分」之间加过一个「简历事实抽取」LLM 节点，
> 后经 10 次重复测试发现它是分数漂移的根因（见 `results/consistency_test.csv`），
> 已移除，改为直接在 `resume_text` 上做匹配。

## 3. 数据契约

### 3.1 评分卡 `score_card`

    {
      "threshold": 60,
      "total_score": 100,
      "hard_requirements": [
        { "item": "本科及以上", "type": "学历" }
      ],
      "capabilities": [
        { "name": "大模型 / Agent 应用", "weight": 30,
          "keywords": ["agent", "大模型", "智能体"] }
      ],
      "bonus": [
        { "name": "AI 项目交付实习", "weight": 15, "keywords": ["实习"] }
      ]
    }

`keywords` 是唯一的匹配依据，因此必须收录候选人在简历里**实际会写**的行业术语。

### 3.2 JD 结构 `jd_struct`

**与 `score_card` 同构**——这样代码节点只处理一种结构，不用写两套解析。
`weight` 由 JD 抽取节点按 JD 表述分配（明确写"优先"的加权，未写按出现顺序递减）。

### 3.3 打分结果 `scores_json`

    {
      "total": 60,
      "max": 100,
      "threshold": 60,
      "passed": true,
      "hard_check": [
        { "item": "本科及以上", "state": "pass", "evidence": "学历：本科" }
      ],
      "items": [
        { "name": "大模型 / Agent 应用", "kind": "capability",
          "weight": 30, "score": 30, "state": "matched",
          "evidence": "命中「agent」" }
      ],
      "capability_subtotal": 45,
      "bonus_subtotal": 15
    }

`state` 取值：

| state | 含义 | 得分 | 报告措辞 |
|---|---|---|---|
| `matched` | 命中关键词 | 满分 | 列出证据 |
| `weak` | 仅出现能力名，无项目/经历支撑 | 半分 | "有提及，建议核实深度" |
| `missing` | 简历未提及 | 0 | "简历未体现，建议面试确认" |
| `absent` | 否定语境（如"实习经历：无"） | 0 | "简历明确标注无" |

`missing` 与 `absent` 都给 0 分，但**措辞必须区分**——前者是信息缺失，
后者是候选人已明确说明，混为一谈会造成误判。

## 4. 两个必须保留的实现细节

### 4.1 否定词窗口

关键词匹配在否定语境下会失效。简历写「实习经历：无」，关键词「实习」
命中，系统反而给了 15 分满分。

处理方式：命中关键词后，检查该位置前后 12 个字符内是否出现否定词
（`无` / `没有` / `未` / `不具备` / `缺乏` / `暂无`），出现则判为 `absent`。

**窗口必须限制在同一行内。** 简历常见排版是：

    实习经历：无
    熟悉 RAG 与向量库基础

「实习」在第 1 行被正确判为否定，但「rag」在第 2 行、位置约 10，向前 12 个
字符会退到第 1 行，把那个「无」算到 RAG 头上，于是一个写明「熟悉 RAG」的
候选人被判成「明确不具备 RAG」。修好漏判的同时引入误判——所以实现里先按
`\n` 截断，再做窗口匹配。

### 4.2 权重兜底

`weight` 取不到值时不能默认 0，否则该项满分变成 0，评分卡对它彻底失效
（表现为报告里出现 `0/0`）。默认值取 10，并在 `items` 里保留原始权重字段便于排查。

## 5. 失败兜底

- 文档解析输出为空 → 直接跳结束节点，返回「简历解析失败，请上传文字版 PDF」，
  **不要让空文本进入后续节点**，否则模型会编造内容
- `jd_struct` 解析失败（模型输出非预期格式）→ 正则兜底；仍失败则返回解析错误，
  不要用默认评分卡静默继续

## 6. 复现步骤

1. 在扣子新建工作流，按第 2 节表格搭建 7 个节点
2. 将 `prompts/02_jd_extract.md`、`prompts/03_comment.md` 两段提示词分别填入
   两个大模型节点（`01_resume_extract.md` 已弃用，仅作历史记录保留）
3. 将 `code/scoring_node.py` 与 `code/render_node.py` 粘贴进两个代码节点
4. 用 `sample/score_card_template.json` 作为默认评分卡调试
5. 发布后可从「智能体」入口调用

## 7. 验证代码节点

两个代码节点都是纯函数，可以脱离扣子本地跑：

```bash
pip install pytest
pytest code/ -v
```

21 条用例覆盖四态判定、否定词窗口与跨行隔离、权重兜底、正则兜底、
JSON 代码块清洗、硬性门槛与打分确定性。

`code/render_node.py` 末尾带一段示例，直接运行可看渲染效果：

```bash
python code/render_node.py
```
