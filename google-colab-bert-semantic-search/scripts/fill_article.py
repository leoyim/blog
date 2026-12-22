from pathlib import Path

p = Path("/mnt/e/WorkBuddy/2026-12-21-18-08-04/.workbuddy/build/semantic/post/index.zh-cn.md")
text = p.read_text(encoding="utf-8")

train_log = """epoch 1 | step   1 | loss(avg10) 1.2649 | elapsed 10s
epoch 1 | step  10 | loss(avg10) 0.6619 | elapsed 96s
epoch 1 | step  20 | loss(avg10) 0.3312 | elapsed 188s
epoch 1 | step  30 | loss(avg10) 0.2412 | elapsed 286s
epoch 1 | step  40 | loss(avg10) 0.1953 | elapsed 380s
epoch 1 | step  50 | loss(avg10) 0.2252 | elapsed 471s
epoch 1 | step  60 | loss(avg10) 0.1335 | elapsed 561s
epoch 1 | step  70 | loss(avg10) 0.1138 | elapsed 649s
epoch 1 | step  80 | loss(avg10) 0.1010 | elapsed 755s
epoch 1 | step  90 | loss(avg10) 0.0990 | elapsed 861s
epoch 1 | step 100 | loss(avg10) 0.1012 | elapsed 972s
epoch 1 | step 110 | loss(avg10) 0.1012 | elapsed 1059s
epoch 1 | step 120 | loss(avg10) 0.0792 | elapsed 1163s
epoch 1 完成，耗时 1199.0s"""

qual_examples = """Q1: who knocked out nigeria in 2014 world cup  (gold rank = 1)
  Top-1: 2014 FIFA World Cup knockout stage France advanced to the quarter-finals to face Germany, while Nige...
  Gold : 2014 FIFA World Cup knockout stage France advanced to the quarter-finals to face Germany, while Nige...

Q2: how to identify the head noun in a noun phrase  (gold rank = 1)
  Top-1: Noun phrase The allowability, form and position of these elements depend on the syntax of the langua...
  Gold : Noun phrase The allowability, form and position of these elements depend on the syntax of the langua...

Q3: who wrote the song you're the one that i want  (gold rank = 1)
  Top-1: You're the One That I Want "You're the One That I Want" is a song written by John Farrar for the 197...
  Gold : You're the One That I Want "You're the One That I Want" is a song written by John Farrar for the 197...

Q4: who is playing han solo in the new star wars  (gold rank = 1)
  Top-1: Solo: A Star Wars Story Solo: A Star Wars Story, or simply Solo, is a 2018 American space Western fi...
  Gold : Solo: A Star Wars Story Solo: A Star Wars Story, or simply Solo, is a 2018 American space Western fi...

Q5: 30 rock i went to college in boston  (gold rank = 18)
  Top-1: Stone Temple Pilots After forming in 1989 under the name Mighty Joe Young, the band signed with Atla...
  Gold : Winter Madness During one scene of "Winter Madness", Toofer tells the writing staff that he went to ..."""

demo_output = """查询: I closed my Colab tab and lost everything. How can I make files survive?
  期望命中: Keep files after Colab disconnects
  1. Keep files after Colab disconnects  (cos=0.569) ✓
  2. Keyword search versus semantic search  (cos=0.429)
  3. Chunk long documents before embedding  (cos=0.422)

查询: Why can semantic search find a relevant passage without matching keywords?
  期望命中: Keyword search versus semantic search
  1. Keyword search versus semantic search  (cos=0.816) ✓
  2. Query and passage encoders share weights  (cos=0.725)
  3. Scaling vector search with ANN indexes  (cos=0.685)

查询: What is mean reciprocal rank and how is it computed?
  期望命中: Recall at K and MRR
  1. Mean pooling and L2 normalization  (cos=0.555)
  2. Recall at K and MRR  (cos=0.462) ✓
  3. Learning rate for BERT fine-tuning  (cos=0.429)

查询: How should I split a long document into chunks before indexing?
  期望命中: Chunk long documents before embedding
  1. Chunk long documents before embedding  (cos=0.743) ✓
  2. Keyword search versus semantic search  (cos=0.665)
  3. Scaling vector search with ANN indexes  (cos=0.663)

查询: How can I search millions of vectors without brute force?
  期望命中: Scaling vector search with ANN indexes
  1. Scaling vector search with ANN indexes  (cos=0.708) ✓
  2. Query and passage encoders share weights  (cos=0.579)
  3. Mean pooling and L2 normalization  (cos=0.571)

查询: What learning rate should I use to fine tune BERT?
  期望命中: Learning rate for BERT fine-tuning
  1. Learning rate for BERT fine-tuning  (cos=0.602) ✓
  2. Validate without leaking the test set  (cos=0.376)
  3. Training loss is not retrieval quality  (cos=0.353)

查询: Why do larger batches help contrastive learning?
  期望命中: Contrastive learning with in-batch negatives
  1. Contrastive learning with in-batch negatives  (cos=0.670) ✓
  2. Training loss is not retrieval quality  (cos=0.613)
  3. Learning rate for BERT fine-tuning  (cos=0.528)"""

headline = "Recall@1 从 58.0% 提升到 90.8%，Recall@5 从 75.8% 提升到 97.2%，MRR 从 0.6685 提升到 0.9365——只用了 3,969 对训练样本、1 个 epoch、124 步优化，评测集是 500 个独立查询和 500 个候选段落。"

result_interp = """这一轮训练只更新了 124 步，四项指标全部上升：

- **Recall@1：0.5800 → 0.9080（+32.8 个百分点）**。500 个查询里，454 个把正确段落排在第一位，而微调前只有 290 个。
- **Recall@5：0.7580 → 0.9720；Recall@10：0.8440 → 0.9820**。Top-5 命中率提高了 21.4 个百分点，500 个查询里只有 9 个的正确段落掉出 Top-10。
- **MRR：0.6685 → 0.9365（+0.2680）**。MRR 同时关心“有没有进前列”和“排第几”，这个涨幅说明大量原本排在第二、第三甚至更靠后的正确段落被推到了第一。
- **MedianRank 保持 1.0**：基线已经有 58% 的查询排第一，中位数本来就是 1；它看不出这次提升，所以不能只用中位数评价检索系统。

也要看到另一面：仍有 19 个查询把正确段落排在第 2、7 个排在第 3，另有 9 个掉出 Top-10。500 段候选中做到 90.8% Top-1 只说明对比学习在这个小规模、同分布的 NQ 切片上很有效，不代表换到任意语料都能直接达到这个数字。"""

qual_interp = """前 4 条查询都命中了 Top-1；第 5 条 `30 rock i went to college in boston` 是一条带口语省略和美剧梗的长尾查询，正确段落 `Winter Madness` 排在第 18 位，Top-1 是音乐条目 `Stone Temple Pilots`——后者正文里也有乐队成员上大学、波士顿之类的描述，说明 4,000 对训练数据、96 token 截断和纯语义向量仍会栽在世界知识稀少或上下文被截断的查询上。"""

loss_reading = """单步 loss 在前 30 步下降最快：第 1 步 1.2649，第 20 步的 10 步均值已到 0.3312，第 60 步 0.1335，结束时 10 步均值 0.0721、最后一批 0.0745。中间有几次尖峰（例如约第 15、57、100 步附近），这是因为每个 batch 的 32 个段落不同，偶尔会遇到更难区分的批内负样本；深蓝的 10 步移动平均把这些抖动平滑掉，能看清整体收敛趋势。训练 1 个 epoch 就结束，没有单独记录逐轮验证曲线；模型好坏要看下一节的独立检索指标，而不是这条训练 loss。"""

metrics_reading = """四项指标全部提升：Recall@1 +32.8 个百分点、Recall@5 +21.4、Recall@10 +13.8，MRR 从 66.9 升到 93.7（这里按百分制显示）。基线 Recall@10 已到 84.4%，提升空间较小；Top-1 的绝对提升最大，说明对比学习主要解决的是“把正确段落从候选堆里挑到最前面”。蓝色柱子的数值依次是 90.8、97.2、98.2、93.7，和前面的表格一致。"""

margin_reading = """基线虽然已有 58% 的查询 margin 大于 0，但正 margin 普遍很小，而 42% 的负 margin 幅度更大，所以均值只有 +0.007、中位数 +0.009；微调后 90.8% 的查询 margin 大于 0，均值升到 +0.204、中位数 +0.212，分布明显右移且尾部更长。`margin > 0` 的比例严格等于 Recall@1，这也是图中灰色和蓝色在红色虚线右侧的面积分别对应 58.0% 和 90.8% 的原因。仍有约 9% 的查询落在 0 左侧或紧贴 0，这些“第一名和第二名只差一点”的样本很适合拿去做 hard negative 挖掘或第二阶段重排。"""

map_reading = """四个主题形成了肉眼可见的簇：Sports（绿色）集中在右侧和右下，World（蓝色）主要在上方，Sci/Tech（红色）在左侧，Business（黄色）在左下。Sports 与其它三类分得最开，World 与 Sci/Tech 也比较清楚；Business 与 World、Sci/Tech 在边界处有少量混杂，这符合直觉——商业新闻经常同时涉及国际政治或科技公司。模型训练时只用 Natural Questions 的问答对，没有见过 AG News 的主题标签，这说明对比学习学到的相似性并非只对 NQ 有效，而是迁移到了没见过的新闻文本上。"""

demo_reading = """7 条查询里 6 条把期望笔记排在 Top-1，说明这个 14 条笔记的小库可以直接当语义搜索用；例如第一条查询完全没有出现 Google Drive、mount 或 checkpoint 这些词，却把“Keep files after Colab disconnects”排在第一。唯一没排第一的是 MRR 那条：它被排到了第 2，Top-1 是“Mean pooling and L2 normalization”，因为“mean”这个词在短文本里权重很高。这不是 bug，而是小模型 + 短文档检索的典型现象：单个高频词可能压过真正的语义线索。工程上常见的补救是混合检索（BM25 + 向量）、给标题字段更高权重，或用 cross-encoder 对 Top-K 重排。"""

replacements = {
    "@@HEADLINE_RESULT@@": headline,
    "@@TRAIN_LOG@@": train_log,
    "@@LOSS_START@@": "1.26",
    "@@LOSS_END@@": "0.072",
    "@@LOSS_LAST@@": "0.0745",
    "@@TRAIN_SECONDS@@": "1,199",
    "@@AFTER_ENCODE_TIME@@": "39.1",
    "@@AFTER_METRICS_LINE@@": "{'Recall@1': 0.908, 'Recall@5': 0.972, 'Recall@10': 0.982, 'MRR': 0.9365, 'MedianRank': 1.0}",
    "@@AFTER_R1@@": "0.9080",
    "@@AFTER_R5@@": "0.9720",
    "@@AFTER_R10@@": "0.9820",
    "@@AFTER_MRR@@": "0.9365",
    "@@AFTER_MEDIAN@@": "1.0",
    "@@AFTER_R1_PCT@@": "90.8%",
    "@@AFTER_MARGIN_MEAN@@": "+0.204",
    "@@BASE_MARGIN_MEAN@@": "+0.007",
    "@@DELTA_R1@@": "+0.3280（+32.8 pp）",
    "@@DELTA_R5@@": "+0.2140（+21.4 pp）",
    "@@DELTA_R10@@": "+0.1380（+13.8 pp）",
    "@@DELTA_MRR@@": "+0.2680",
    "@@DELTA_MEDIAN@@": "持平",
    "@@RESULT_INTERPRETATION@@": result_interp,
    "@@QUAL_EXAMPLES@@": qual_examples,
    "@@QUAL_INTERPRETATION@@": qual_interp,
    "@@LOSS_READING@@": loss_reading,
    "@@METRICS_READING@@": metrics_reading,
    "@@MARGIN_READING@@": margin_reading,
    "@@MAP_READING@@": map_reading,
    "@@DEMO_OUTPUT@@": demo_output,
    "@@DEMO_READING@@": demo_reading,
}
# phrase-level fix for training time wording
text = text.replace("完整训练 @@TRAIN_SECONDS@@ 秒", "完整训练耗时 @@TRAIN_SECONDS@@ 秒（约 20 分钟）")

for key, value in replacements.items():
    if key not in text:
        print("MISSING PLACEHOLDER:", key)
    text = text.replace(key, value)

left = [line for line in text.splitlines() if "@@" in line]
print("remaining placeholder lines:", len(left))
p.write_text(text, encoding="utf-8")
print("written", p, "chars", len(text))
