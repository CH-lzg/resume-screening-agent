# Coze 画布改造清单

目标：把「简历打分」从大模型节点换成代码节点，补上「评语生成」，
让分数由代码算——这样 README 里"分数确定、不由模型算"的结论才成立。

改造前的画布有 9 个节点，其中 3 个是多余的/职责错位的；改造后仍是 9 个，
但职责正确。

## 0. 先备份

Coze 右上角有版本历史。改造前先**发布一个版本**（或复制一份工作流副本），
改坏了能一键回滚。

## 1. 改造前后对照

| # | 画布现状 | 改造后 | 动作 |
|---|---|---|---|
| 1 | 开始（`jd_text` / `score_card` / `resume_file`） | 不变 | — |
| 2 | PDF_reader（`pdf_url` → `output`） | 不变 | — |
| 3 | 选择器（`PDF_reader-output == Empty`） | 不变 | 保留，这是失败兜底 |
| 4 | JD解析器（`input` / `score_card` → `jd_struct`） | 不变 | — |
| 5 | **简历打分（大模型 豆包-2.0-lite）** | **代码打分（Python3）** | 换节点 |
| 6 | 报告节点（未配置输入 → `out`） | 删除 或 改成评语生成 | 见第 4 步 |
| 7 | 报告渲染（`scores_json` / `missing_content` → `report_markdown`） | 报告渲染（`scores_json` / `comment` → `report_md`） | 换代码 |
| 8 | 变量聚合（Group1 / String） | 不变，改引用 | 见第 6 步 |
| 9 | 结束（→ `output`） | 不变 | — |

## 2. 新建代码节点，替换「简历打分」

1. 从右侧节点面板拖一个**代码**节点，命名 `代码打分`，语言选 Python3
2. 配置输入参数（三个都要，名字照抄）：

| 参数名 | 类型 | 取值 |
|---|---|---|
| `resume_raw_text` | String | 引用 `PDF_reader.output` |
| `jd_struct` | String | 引用 `JD解析器.jd_struct` |
| `score_card` | String | 引用 `开始.score_card` |

3. 输出参数：`scores_json`，类型 String
4. 代码框里**全选删除**，粘贴 `code/scoring_node.py` 的全文

代码里的 `main()` 已兼容 `resume_text` / `resume_raw_text` / `output` 三种入参名，
变量名不完全一致也能取到值。

5. 删掉原来的大模型「简历打分」节点
6. 连线：

```
JD解析器.jd_struct   → 代码打分.jd_struct
PDF_reader.output    → 代码打分.resume_raw_text
开始.score_card      → 代码打分.score_card
代码打分.scores_json → 报告渲染.scores_json
```

## 3. 处理空的「报告节点」

那个节点输入是"未配置输入"、输出 `out`，等于白跑一遍。二选一：

- **删掉**：如果它没有实际作用
- **改成评语生成**（推荐，见下一步）

## 4. 新建「评语生成」（如果第 3 步选择改造）

1. 大模型节点，命名 `评语生成`
2. 模型选豆包（与 JD 解析器同款即可），temperature 设 **0.3**
3. 输入：**只挂** `scores_json`，引用 `代码打分.scores_json`
   —— 不要挂简历原文，挂了模型就会二次编造
4. 系统提示词：粘贴 `prompts/03_comment.md` 里「## 系统提示词」下的全部内容
5. 输出：`comment`

## 5. 替换「报告渲染」的代码

1. 代码节点，语言 Python3
2. 输入参数：`scores_json`（引用 `代码打分.scores_json`）、`comment`（引用 `评语生成.comment`）
   —— 原来接的 `missing_content` 可以留着，代码也兼容
3. 输出参数：**`report_md`**（注意：不再是 `report_markdown`）
4. 代码框粘贴 `code/render_node.py` 全文

## 6. 改变量聚合的引用

打开「变量聚合」节点，把 Group1 里的 `report_markdown` 改成 `report_md`
（第 5 步改了代码节点的输出名，这里必须跟着改，否则结束节点拿到空值）。

## 7. 验证

点右上角**试运行**，传一份文字版 PDF + 一段 JD，然后检查：

| 检查项 | 期望 |
|---|---|
| `代码打分.scores_json` | 是个 JSON 字符串，`total` 是数字 |
| `items` 长度 | 等于评分卡里 capabilities + bonus 的项数 |
| `报告渲染.report_md` | 有完整的 markdown，含"结论：通过/未通过" |
| 结束节点输出 | 渲染后的完整报告 |

## 8. 常见报错

| 现象 | 原因 |
|---|---|
| `简历文本为空，请确认上传的是文字版 PDF` | PDF_reader 没解出文字（扫描件），或 `resume_raw_text` 没接上 |
| 报告里出现 `0/0` | 评分卡某项缺 `weight`（代码已兜底成 10，正常不该出现） |
| 报告为空 / 只有标题 | `scores_json` 没接到，或变量聚合的 `report_md` 引用没改 |
| 分数每次都不一样 | 说明还在用大模型打分，第 2 步没生效 |
| 报告里出现"不具备""缺乏" | 评语节点提示词没贴全，`03_comment.md` 里明确禁止这些词 |

## 9. 改造完成后的自检

在本地跑一遍，确认代码节点没问题：

```bash
pip install pytest
pytest code/ -v      # 21 条用例应全部通过
```

然后在 Coze 里连续试运行 3 次，观察 `total` 是否完全相同。
如果三次不同，说明还有大模型在参与打分。
