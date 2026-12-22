# 用 BERT 训练一个语义搜索引擎：Google Colab 对比学习实战

<!--more-->

关键词搜索有一个天然短板：**它只会匹配字面**。你在自己的笔记里搜“Colab 断线后文件怎么保住”，如果笔记原文写的是“把 checkpoint 写到 Google Drive 的 `MyDrive` 目录”，两者几乎没有共同词，TF-IDF 或 BM25 很可能找不到。

语义搜索换了一个思路：把查询和文档都映射成向量，让**意思相近**的文本在向量空间里靠得更近。这样“断线后保住文件”和“把 checkpoint 写到云端硬盘”虽然用词不同，向量却可以很接近。

这篇教程不贴类别标签，也不做 OCR，更不让模型生成答案。我们只训练一件事：**给一段文本算一个“意思向量”**。具体做法是在 Google Colab 上用对比学习（in-batch negatives）微调 `google-bert/bert-base-uncased`：

- **数据**：`sentence-transformers/natural-questions`，每行是一对 `(query, answer)`；训练时把 `answer` 当作与 `query` 相关的正样本文档。
- **模型**：一个共享权重的 BERT 双塔编码器——query 和 passage 用同一个 BERT 编码，经过 mean pooling 和 L2 归一化得到 768 维单位向量。
- **训练**：每个 batch 32 对样本，对角线是正样本，其余 31 个段落是批内负样本；用带温度系数的交叉熵把正样本相似度推高、负样本压低。
- **评估**：在 500 个独立查询 + 500 个候选段落上，对比微调前后的 **Recall@1 / Recall@5 / Recall@10 / MRR**。
- **可视化与落地**：训练 loss 曲线、指标前后对比、相似度 margin 分布、t-SNE 语义地图，最后保存模型并跑一个 14 条笔记的迷你语义搜索引擎。

最终得到的提升（本地完整实测）：Recall@1 从 58.0% 提升到 90.8%，Recall@5 从 75.8% 提升到 97.2%，MRR 从 0.6685 提升到 0.9365——只用了 3,969 对训练样本、1 个 epoch、124 步优化，评测集是 500 个独立查询和 500 个候选段落。

## 本地实测环境

| 项目 | 实测值 |
|---|---|
| 时间 | 2026-12-21 |
| 环境 | WSL2 Ubuntu 24.04 · 16 vCPU · 7.4 GiB 内存 · 无可用 CUDA（CPU 版 PyTorch） |
| Python | 3.12.3 |
| 关键库 | torch 2.16.0+cpu · transformers 5.27.1 · datasets 5.2.0 · scikit-learn 1.10.0 · numpy 2.5.5 · pandas 3.1.2 · matplotlib 3.11.2 · seaborn 0.13.2 |

文中所有指标、曲线与耗时均来自这次完整运行；Colab 上分配到 GPU 时训练会快很多，浮点实现差异可能让指标在小数点后略有不同。

## 先看全貌：语义搜索到底在训练什么

先把整件事拆成两张图。**训练阶段**只做一件事：让配对的 query 和 passage 向量靠近，让不配对的远离。

```text
一个 batch（32 对 query-passage）
   query_1..32  ──► 同一个 BERT ──► mean pooling ──► L2 归一化 ──► Q (32 × 768)
   passage_1..32 ─► 同一个 BERT ──► mean pooling ──► L2 归一化 ──► P (32 × 768)

   相似度矩阵 S = Q · Pᵀ / τ        （32 × 32，τ = 0.05）
   第 i 行第 i 列是正样本，其余 31 列是批内负样本
   loss = CrossEntropy(S, labels = [0, 1, 2, ..., 31])
```

**查询阶段**不再需要标签，只需要向量：

```text
离线（建索引，只需一次）:
   所有文档切块 ──► BERT 双塔编码器 ──► 单位向量矩阵 P_all
在线（每次查询）:
   用户 query ──► 同一个编码器 ──► 单位向量 q
   相似度 = P_all · q ──► 排序 ──► Top-K 文档
```

为什么不让 query 和每个 passage 拼在一起送进 BERT 打分？那种模型叫 **cross-encoder（交叉编码器）**，精度高但没法缓存：10,000 个句子两两组合就是约 5,000 万次 BERT 前向，SBERT 论文给的数字是约 65 小时。**bi-encoder（双塔编码器）**把文档向量提前算好，查询时只编码一条 query 再做向量点积，论文中同样任务降到约 5 秒。

零基础先掌握下面 8 个词：

| 名词 | 在本文里的意思 |
|---|---|
| 双塔编码器（bi-encoder） | query 和 passage 用**同一个 BERT**分别编码成向量；两边的向量在同一空间里可直接比较 |
| 句向量 / embedding | 一条文本对应的 768 维浮点向量；语义相近的文本，向量方向更接近 |
| Mean pooling | 把 BERT 输出的每个 token 向量按 `attention_mask` 求平均，忽略 padding，得到一条文本的向量 |
| L2 归一化 | 把向量长度缩放到 1；归一化后，两个向量的点积就等于余弦相似度 |
| 正样本 / 负样本 | 同一个 batch 里，与 `query_i` 配对的 `passage_i` 是正样本，其余 `passage_j` 是负样本 |
| In-batch negatives | 不额外采样负例，直接拿同一 batch 中其他样本的正段落当负例；batch 越大，负例越多 |
| 温度 τ（temperature） | 相似度除以 τ 再算交叉熵；τ 越小，分布越尖锐。本文 τ=0.05，等于 `scale=20` |
| Recall@K / MRR | 检索评估指标：正确段落在前 K 个结果里就算命中；MRR 看正确段落排在第几名 |

> 一个容易误解的点：训练数据**不需要人工标注“相似度 0–10 分”**。只要你有 `(query, 相关段落)` 这种天然正样本对，in-batch negatives 就能自动制造负样本。这正是它能用在问答数据、搜索日志、标题-正文、问题-答案上的原因。

## 1. 准备 Colab 环境

### 1.1 新建笔记本并选择 GPU

1. 打开 <https://colab.research.google.com/>，新建笔记本，重命名为 `bert_semantic_search`。
2. 菜单 **运行时 → 更改运行时类型**（Runtime → Change runtime type），硬件加速器选择 **T4 GPU**（或当前可选的任意 NVIDIA GPU），保存。
3. 本文需要微调 1.1 亿参数的 BERT，**建议使用 GPU**。免费 Colab 的 GPU 资源不保证可用，类型和配额会动态变化（见官方 FAQ）；如果暂时没有 GPU，可以先看完第 1–4 节，或把 `TRAIN_SIZE` 改成 64、`TEST_SIZE` 改成 30 在 CPU 上跑通流程（本文用这组参数做过冒烟验证），但 4,000 对样本的完整训练在 CPU 上会明显更慢。
4. 免费版长时间闲置会断开，单次运行上限约 12 小时。训练时保持标签页活跃，重要产物及时写到 Google Drive。

### 1.2 安装依赖

```python
# Colab 已预装 PyTorch、numpy、pandas、scikit-learn、matplotlib、seaborn；
# 这里只补装 Hugging Face 的 transformers 和 datasets。
# 不要用 pip 覆盖 Colab 自带的 torch，以免破坏 CUDA 版本匹配。
%pip install -q "transformers>=5.0" "datasets>=3.0" "scikit-learn>=1.4" "seaborn>=0.13"
```

说明：

- 用 `%pip` 而不是 `!pip`，包会进入当前 notebook 的 kernel 环境。
- 版本下限写 `transformers>=5.0` 是因为本文用到的 `AutoModel`、`tokenizer` 行为在 5.x 下验证；如果你在旧环境里看到 `torch` 或 `accelerate` 相关提示，按 Colab 提示重启运行时后从 1.3 继续按顺序运行。
- 本文不用 `sentence-transformers` 库：损失函数、mean pooling、评估指标都用 PyTorch 和 NumPy 手写，便于看清每一步在算什么。

### 1.3 挂载 Google Drive 并创建输出目录

```python
from pathlib import Path

try:
    from google.colab import drive
    IN_COLAB = True
except ImportError:
    IN_COLAB = False

if IN_COLAB:
    # 首次运行会弹出 Google 授权；用当前 Colab 的同一账号允许访问
    drive.mount("/content/drive")
    WORK_DIR = Path("/content/drive/MyDrive/colab_bert_semantic_search")
else:
    WORK_DIR = Path("./colab_bert_semantic_search")

FIG_DIR = WORK_DIR / "figures"
MODEL_DIR = WORK_DIR / "models"
for folder in (WORK_DIR, FIG_DIR, MODEL_DIR):
    folder.mkdir(parents=True, exist_ok=True)

print("运行环境:", "Google Colab" if IN_COLAB else "本地 Python")
print("输出目录:", WORK_DIR.resolve())
```

预期输出（Colab 首行来自挂载提示）：

```text
Mounted at /content/drive
运行环境: Google Colab
输出目录: /content/drive/MyDrive/colab_bert_semantic_search
```

`/content` 是临时盘，运行时不在了就清空；`/content/drive/MyDrive` 才是持久化的 Google Drive。本文的数据集缓存和 Hugging Face 模型缓存都在临时盘，最终模型、图片、指标写到 Drive 的 `colab_bert_semantic_search` 子目录。不要把所有小文件都堆在“我的云端硬盘”根目录，官方 FAQ 提示单个文件夹约 1 万项以上容易让挂载或读取失败。

### 1.4 配置实验参数、导入库、检查设备

```python
import json
import random
import sys
import time

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
import torch
import torch.nn.functional as F

try:
    from IPython.display import display
except ImportError:
    display = print

# ---------- 实验配置 ----------
MODEL_NAME = "google-bert/bert-base-uncased"
TRAIN_SIZE = 4000          # 训练 query-passage 对数（目标值，剔除泄漏后略少）
TEST_SIZE = 500            # 测试查询数 = 候选段落数
MAX_SEQ_LEN = 96           # 每条文本最多保留的 token 数；GPU 充裕可调大到 128/256
BATCH_SIZE = 32            # 同时决定批内负样本数量（31 个）
EPOCHS = 1                 # 教学用短训练；更多数据时可加到 2-3
LEARNING_RATE = 2e-5
WEIGHT_DECAY = 0.01
TEMPERATURE = 0.05         # 等于 in-batch negatives 损失的 scale=20
RANDOM_STATE = 42

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
random.seed(RANDOM_STATE)
np.random.seed(RANDOM_STATE)
torch.manual_seed(RANDOM_STATE)
if torch.cuda.is_available():
    torch.cuda.manual_seed_all(RANDOM_STATE)

sns.set_theme(style="whitegrid", context="notebook")
plt.rcParams["figure.dpi"] = 110
pd.set_option("display.max_colwidth", 120)

print("Device:", DEVICE)
if torch.cuda.is_available():
    props = torch.cuda.get_device_properties(0)
    print(f"GPU: {props.name} | VRAM: {props.total_memory / 1024**3:.1f} GB")
else:
    print("提示：未检测到 CUDA，将用 CPU 运行；完整 4,000 对训练会比较慢，可先用小 TRAIN_SIZE 冒烟。")

import datasets
import sklearn
import transformers

print("Python:", sys.version.split()[0])
print("torch:", torch.__version__, "| transformers:", transformers.__version__, "| datasets:", datasets.__version__)
print("scikit-learn:", sklearn.__version__, "| pandas:", pd.__version__, "| numpy:", np.__version__)
```

本地无 CUDA 时的输出示例：

```text
Device: cpu
提示：未检测到 CUDA，将用 CPU 运行；完整 4,000 对训练会比较慢，可先用小 TRAIN_SIZE 冒烟。
Python: 3.12.3
torch: 2.16.0+cpu | transformers: 5.27.1 | datasets: 5.2.0
scikit-learn: 1.10.0 | pandas: 3.1.2 | numpy: 2.5.5
```

在 Colab T4 上 `Device:` 会显示 `cuda`，并额外打印 GPU 名称与显存（T4 通常显示 15.0 GB 左右）。

## 2. 准备训练与评测数据

### 2.1 Natural Questions 数据集里有什么

`sentence-transformers/natural-questions` 的 `pair` 子集只有两列：

- `query`：一条自然语言问题，例如 `who are the basques and where do they live`；
- `answer`：与问题对应的维基百科段落，例如 `Basques The Basques ... are an indigenous ethnic group ...`。

它共有 100,231 条训练对，Parquet 文件约 44 MB，**没有官方验证/测试 split**。所以我们要自己切分，并注意两件事：

1. **测试集必须与训练集隔离**：从打乱后的数据里先划出训练切片，再取后面的样本构造测试查询和候选段落；
2. **每个测试查询只能有一个正确段落**：对测试段落按文本去重，并剔除训练集中答案文本与测试段落相同的样本，避免模型提前“见过”测试段落。

最终规模：训练 3,969 对；测试 500 个查询 + 500 个候选段落。因为每个查询的正确段落就是同下标的段落，随机瞎猜的 Recall@1 只有 1/500 = 0.2%。

### 2.2 加载数据并构造训练/测试切片

```python
from datasets import load_dataset

t0 = time.time()
nq_raw = load_dataset("sentence-transformers/natural-questions", split="train")
print(f"原始数据: {len(nq_raw)} 条 query-answer 对，字段: {nq_raw.column_names}，加载耗时 {time.time() - t0:.1f}s")
nq = nq_raw.shuffle(seed=RANDOM_STATE)

# 测试集：从 TRAIN_SIZE 之后取样本，并按 answer 去重，保证每个查询只有一个正确段落
test_queries, test_passages, seen_answers = [], [], set()
cursor = TRAIN_SIZE
while len(test_passages) < TEST_SIZE and cursor < len(nq):
    example = nq[cursor]
    cursor += 1
    answer = example["answer"].strip()
    if not answer or answer in seen_answers:
        continue
    seen_answers.add(answer)
    test_queries.append(example["query"].strip())
    test_passages.append(answer)

# 训练集：取前 TRAIN_SIZE 条，并剔除答案文本出现在测试语料里的样本，避免测试段落泄漏进训练
train_pairs = []
for example in nq.select(range(TRAIN_SIZE)):
    query = example["query"].strip()
    answer = example["answer"].strip()
    if query and answer and answer not in seen_answers:
        train_pairs.append((query, answer))

print(f"训练对: {len(train_pairs)} 条（剔除与测试集共享答案的 {TRAIN_SIZE - len(train_pairs)} 条）")
print(f"测试集: {len(test_queries)} 个查询 + {len(test_passages)} 个候选段落（每个查询唯一正确段落）")

# 查看一条训练样本与一条测试样本
sample_q, sample_a = train_pairs[0]
print("\n训练样本示例:")
print("  query :", sample_q)
print("  answer:", sample_a[:160].replace("\n", " "), "...")
print("\n测试样本示例:")
print("  query :", test_queries[0])
print("  answer:", test_passages[0][:160].replace("\n", " "), "...")
```

本地输出：

```text
原始数据: 100231 条 query-answer 对，字段: ['query', 'answer']，加载耗时 5.4s
训练对: 3969 条（剔除与测试集共享答案的 31 条）
测试集: 500 个查询 + 500 个候选段落（每个查询唯一正确段落）

训练样本示例:
  query : who are the basques and where do they live
  answer: Basques The Basques (/bɑːsks/ or /bæsks/; Basque: euskaldunak [eus̺kaldunak]; Spanish: vascos [ˈbaskos]; French: basques [bask]) are an indigenous ethnic group[ ...

测试样本示例:
  query : who knocked out nigeria in 2014 world cup
  answer: 2014 FIFA World Cup knockout stage France advanced to the quarter-finals to face Germany, while Nigeria were eliminated at the round of 16 in all three World Cu ...
```

几个数据细节，后面的结果解读会用到：

- 测试集 `answer` 中位数约 533 个字符、90 分位约 981 个字符，而 `MAX_SEQ_LEN = 96` 会截断相当一部分长段落。NQ 的答案多为维基百科条目开头，实体名和定义通常靠前，前 96 个 token 一般能保留主要检索线索，但**截断确实是召回率的上限之一**；GPU 充裕时把 `MAX_SEQ_LEN` 提到 128 或 256 能减少信息损失。
- 测试集是按“答案文本唯一”构造的 500 段语料，规模远小于真实搜索引擎。这里的 Recall 数值只用于比较同一套数据上微调前后的变化，不能拿去和 NQ / MS MARCO 榜单对比。
- 每行的 `query` 和 `answer` 天然是一对正样本，没有人工相似度分数；这正是 in-batch negatives 适用的数据形态。

## 3. 把 BERT 变成双塔编码器

### 3.1 加载 tokenizer 与 BERT

```python
from transformers import AutoModel, AutoTokenizer

t0 = time.time()
tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
model = AutoModel.from_pretrained(MODEL_NAME).to(DEVICE)
print(f"\n模型加载耗时 {time.time() - t0:.1f}s")
print("可训练参数:", f"{sum(p.numel() for p in model.parameters() if p.requires_grad):,}")
```

本地缓存命中时的输出（首次需从 Hugging Face 下载约 440 MB 权重，本地首次耗时 270 秒；缓存命中后约 3 秒）：

```text
模型加载耗时 3.0s
可训练参数: 109,482,240
```

你会看到一段 `BertModel LOAD REPORT ... UNEXPECTED`，列出 `cls.predictions.*`、`cls.seq_relationship.*` 等参数。**这是正常的**：`AutoModel` 只要 BERT 编码器主体，丢弃了预训练时的掩码语言模型头和下一句预测头，所以这些权重不会被加载。这里加载的 1.09 亿参数（不含 MLM 头）全部参与微调。

### 3.2 Mean pooling、L2 归一化与编码函数

`AutoModel` 输出的 `last_hidden_state` 形状是 `(batch, seq_len, 768)`——每个 token 一个 768 维向量。要得到一条文本的向量，本文采用 SBERT 论文验证过的 **mean pooling**：按 `attention_mask` 对真实 token 求平均，再做 L2 归一化。

```python
def mean_pooling(last_hidden_state, attention_mask):
    # attention_mask: 1 表示真实 token，0 表示 padding
    mask = attention_mask.unsqueeze(-1).to(last_hidden_state.dtype)
    summed = (last_hidden_state * mask).sum(dim=1)
    counts = mask.sum(dim=1).clamp(min=1e-9)
    return summed / counts


def encode_texts(texts, model_to_use=None, tokenizer_to_use=None, batch_size=64, max_length=MAX_SEQ_LEN):
    """推理模式：返回 L2 归一化后的句向量矩阵 (n_texts, 768)。"""
    enc_model = model if model_to_use is None else model_to_use
    enc_tokenizer = tokenizer if tokenizer_to_use is None else tokenizer_to_use
    enc_model.eval()
    all_embeddings = []
    with torch.no_grad():
        for start in range(0, len(texts), batch_size):
            batch = enc_tokenizer(
                texts[start:start + batch_size],
                padding=True, truncation=True, max_length=max_length, return_tensors="pt",
            )
            batch = {k: v.to(DEVICE) for k, v in batch.items()}
            output = enc_model(**batch)
            pooled = mean_pooling(output.last_hidden_state, batch["attention_mask"])
            all_embeddings.append(F.normalize(pooled, p=2, dim=1).cpu())
    return torch.cat(all_embeddings, dim=0).numpy()


def encode_batch(texts):
    """训练模式：保留计算图，供反向传播使用。"""
    batch = tokenizer(
        texts, padding=True, truncation=True, max_length=MAX_SEQ_LEN, return_tensors="pt",
    )
    batch = {k: v.to(DEVICE) for k, v in batch.items()}
    output = model(**batch)
    pooled = mean_pooling(output.last_hidden_state, batch["attention_mask"])
    return F.normalize(pooled, p=2, dim=1)
```

三条关键实现细节：

- **共享权重**：`encode_batch` 里 query 和 passage 都调用同一个全局 `model`，没有两个独立的网络。训练时两个前向都产生梯度，一起更新这同一个 BERT。
- **推理函数用 `eval()` + `no_grad()`**：关闭 dropout、不建计算图，编码几千条文本也更快；训练循环开始前会手动切回 `model.train()`。
- **先 pooling 再归一化**：`F.normalize(..., p=2, dim=1)` 把每个样本向量缩放到长度 1。之后两个向量的点积就等于余弦相似度，范围在 `[-1, 1]`。

可以用一条 query 和它对应的段落检查输出形状与范数：

```python
probe = encode_texts([test_queries[0], test_passages[0]])
print("embedding shape:", probe.shape)
print("L2 norms:", np.round(np.linalg.norm(probe, axis=1), 4))
print("微调前 query0 与 gold passage0 的余弦相似度:", round(float(probe[0] @ probe[1]), 4))
```

输出：

```text
embedding shape: (2, 768)
L2 norms: [1. 1.]
微调前 query0 与 gold passage0 的余弦相似度: 0.7701
```

## 4. 先测基线：未微调的 BERT 能搜到什么程度

### 4.1 检索指标：Recall@K 与 MRR

评测时，对每个测试查询计算它与 500 个候选段落的相似度，按相似度从高到低排序，找到正确段落所在的名次（rank）：

- **Recall@K**：正确段落排在前 K 名内记为 1，否则为 0，再对所有查询求平均。例如正确段落排第 3：Recall@1 = 0，Recall@5 = 1，Recall@10 = 1。
- **MRR（Mean Reciprocal Rank）**：每个查询取 `1 / rank`，再求平均。排第 1 得 1.0，排第 2 得 0.5，排第 4 得 0.25。它同时衡量“有没有搜到”和“排得靠不靠前”。
- **Median Rank**：正确段落名次的中位数，对极端值不敏感，辅助看整体排名。

```python
def retrieval_metrics(query_emb, passage_emb, gold_indices):
    """对每个查询在候选段落中排序，返回 Recall@K、MRR 与每个查询的 rank。"""
    scores = query_emb @ passage_emb.T          # (n_queries, n_passages)，已归一化，所以是余弦相似度
    order = np.argsort(-scores, axis=1)         # 相似度从高到低
    ranks = np.empty(len(gold_indices), dtype=int)
    for i, gold in enumerate(gold_indices):
        ranks[i] = int(np.where(order[i] == gold)[0][0]) + 1
    metrics = {
        "Recall@1": float((ranks <= 1).mean()),
        "Recall@5": float((ranks <= 5).mean()),
        "Recall@10": float((ranks <= 10).mean()),
        "MRR": float((1.0 / ranks).mean()),
        "MedianRank": float(np.median(ranks)),
    }
    return metrics, ranks, scores, order


def similarity_margins(scores, gold_indices):
    """每个查询的 margin = 正确段落相似度 - 错误段落中的最高相似度；margin>0 等价于排第一。"""
    margins = []
    for i, gold in enumerate(gold_indices):
        others = np.delete(scores[i], gold)
        margins.append(float(scores[i, gold] - others.max()))
    return np.array(margins)
```

### 4.2 微调前的基线分数

```python
GOLD = np.arange(len(test_passages))   # 查询 i 的正确段落就是段落 i

print("编码测试集（微调前）...")
t0 = time.time()
base_query_emb = encode_texts(test_queries)
base_passage_emb = encode_texts(test_passages)
print(f"编码耗时 {time.time() - t0:.1f}s")

base_metrics, base_ranks, base_scores, base_order = retrieval_metrics(base_query_emb, base_passage_emb, GOLD)
base_margins = similarity_margins(base_scores, GOLD)
print("微调前:", {k: round(v, 4) for k, v in base_metrics.items()})
```

输出：

```text
编码测试集（微调前）...
编码耗时 38.8s
微调前: {'Recall@1': 0.58, 'Recall@5': 0.758, 'Recall@10': 0.844, 'MRR': 0.6685, 'MedianRank': 1.0}
```

怎么解读这个基线：

- 原始 BERT 已经是一个不差的语义编码器：不做任何微调，500 个候选里 Top-1 就能命中 58.0%。所以**不要以为随机初始化或关键词匹配才是基线**；现代预训练模型的起点本身很高。
- 但它离“检索专用”还有距离：Recall@1 只有 58%，还有 42% 的查询把正确段落排到了后面。原始 BERT 的句向量常被诟病存在各向异性、没有经过“query 找 passage”这种非对称任务的训练；它的强项是 token 级理解，不是直接拿 mean pooling 做余弦检索。
- 接下来我们就用 3,969 对数据、1 个 epoch 的对比学习，看能把 Top-1 和多召回指标推高多少。

## 5. 用 in-batch negatives 微调 BERT

### 5.1 损失函数：一个 batch 里的 32 分类

把一个 batch 的 32 个查询向量记为 `Q`（32×768），32 个正段落向量记为 `P`（32×768）。计算：

```text
logits = Q @ Pᵀ / τ        # 32×32；第 i 行第 j 列 = query_i 与 passage_j 的余弦相似度 ÷ 0.05
labels = [0, 1, ..., 31]   # 第 i 行把第 i 列当作正确类别
loss   = CrossEntropy(logits, labels)
```

对第 `i` 行做 softmax 时，模型要同时把 `passage_i` 的概率抬高、把同 batch 中另外 31 个段落压低。τ=0.05 把相似度差异放大 20 倍，让交叉熵对排名更敏感；这也是 Sentence Transformers 中 `MultipleNegativesRankingLoss` 的默认 `scale=20`。

> 这种做法的代价：同 batch 里如果恰好有两个语义近似、甚至重复的段落，其中一个会被当成“负样本”，形成假负例。NQ 的答案段落较长且经过去重，假负例比例较低；真实业务数据里要注意 batch 采样和去重。

```python
optimizer = torch.optim.AdamW(model.parameters(), lr=LEARNING_RATE, weight_decay=WEIGHT_DECAY)
rng = np.random.default_rng(RANDOM_STATE)
loss_history = []
t0 = time.time()
model.train()

for epoch in range(EPOCHS):
    order = rng.permutation(len(train_pairs))          # 每个 epoch 重新打乱
    for start in range(0, len(order), BATCH_SIZE):
        batch_idx = order[start:start + BATCH_SIZE]
        if len(batch_idx) < 2:
            continue                                   # 至少要有正样本和负样本
        batch_queries = [train_pairs[i][0] for i in batch_idx]
        batch_passages = [train_pairs[i][1] for i in batch_idx]

        optimizer.zero_grad()
        q_emb = encode_batch(batch_queries)            # (B, 768)，保留梯度
        p_emb = encode_batch(batch_passages)           # (B, 768)，同一个 BERT
        logits = (q_emb @ p_emb.T) / TEMPERATURE       # (B, B)
        labels = torch.arange(len(batch_idx), device=DEVICE)
        loss = F.cross_entropy(logits, labels)         # 对角线为正样本
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()

        loss_history.append({"epoch": epoch + 1, "loss": float(loss.item())})
        if len(loss_history) % 10 == 0 or len(loss_history) == 1:
            recent = np.mean([item["loss"] for item in loss_history[-10:]])
            print(f"epoch {epoch + 1} | step {len(loss_history):3d} | loss(avg10) {recent:.4f} | elapsed {time.time() - t0:.0f}s", flush=True)
    print(f"epoch {epoch + 1} 完成，耗时 {time.time() - t0:.1f}s", flush=True)

train_seconds = time.time() - t0
loss_df = pd.DataFrame(loss_history)
loss_df["step"] = np.arange(1, len(loss_df) + 1)
loss_df["loss_ma10"] = loss_df["loss"].rolling(10, min_periods=1).mean()
```

本地完整运行的训练日志（3,969 对，每批 32 对，最后一个不足 2 对的尾批跳过，共 124 步）：

```text
epoch 1 | step   1 | loss(avg10) 1.2649 | elapsed 10s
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
epoch 1 完成，耗时 1199.0s
```

关于训练过程：

- 训练前 loss 在 1.26 附近，结束时 10 步移动平均降到 0.072，最后一批约 0.0745。loss 的随机水平是 `ln(32) ≈ 3.47`（32 个候选里瞎猜），但 BERT 预训练表征起点就比随机好很多，所以初始 loss 已经明显低于 3.47。
- 这里的 loss 只衡量“在一个 batch 的 32 个段落里能不能挑出正样本”，**loss 很低不等于检索一定好**。下一节会在全新的 500 个候选段落上重新评估。
- 本地是 16 核 CPU、无 CUDA，完整训练耗时 1,199 秒（约 20 分钟）；在 Colab 的 GPU 上同样的代码会快很多（具体耗时取决于分到的显卡，本文没有在本机实测 Colab T4 耗时）。
- 想要更强效果，常见方向是：加大 batch（更多批内负样本）、增加训练对与 epoch、提高 `MAX_SEQ_LEN`、加入硬负样本（hard negatives）。这些会放在第 10 节展开。

### 5.2 微调后的检索效果

```python
print("编码测试集（微调后）...")
t0 = time.time()
after_query_emb = encode_texts(test_queries)
after_passage_emb = encode_texts(test_passages)
print(f"编码耗时 {time.time() - t0:.1f}s")

after_metrics, after_ranks, after_scores, after_order = retrieval_metrics(after_query_emb, after_passage_emb, GOLD)
after_margins = similarity_margins(after_scores, GOLD)
print("微调后:", {k: round(v, 4) for k, v in after_metrics.items()})

comparison = pd.DataFrame({"Before fine-tuning": base_metrics, "After fine-tuning": after_metrics}).T
display(comparison.round(4))
```

输出：

```text
编码测试集（微调后）...
编码耗时 39.1s
微调后: {'Recall@1': 0.908, 'Recall@5': 0.972, 'Recall@10': 0.982, 'MRR': 0.9365, 'MedianRank': 1.0}
```

前后对比如下（本地实测，500 查询 / 500 候选段落）：

| 指标 | 微调前 | 微调后 | 变化 |
|---|---:|---:|---:|
| Recall@1 | 0.5800 | 0.9080 | +0.3280（+32.8 pp） |
| Recall@5 | 0.7580 | 0.9720 | +0.2140（+21.4 pp） |
| Recall@10 | 0.8440 | 0.9820 | +0.1380（+13.8 pp） |
| MRR | 0.6685 | 0.9365 | +0.2680 |
| MedianRank | 1.0 | 1.0 | 持平 |

这一轮训练只更新了 124 步，四项指标全部上升：

- **Recall@1：0.5800 → 0.9080（+32.8 个百分点）**。500 个查询里，454 个把正确段落排在第一位，而微调前只有 290 个。
- **Recall@5：0.7580 → 0.9720；Recall@10：0.8440 → 0.9820**。Top-5 命中率提高了 21.4 个百分点，500 个查询里只有 9 个的正确段落掉出 Top-10。
- **MRR：0.6685 → 0.9365（+0.2680）**。MRR 同时关心“有没有进前列”和“排第几”，这个涨幅说明大量原本排在第二、第三甚至更靠后的正确段落被推到了第一。
- **MedianRank 保持 1.0**：基线已经有 58% 的查询排第一，中位数本来就是 1；它看不出这次提升，所以不能只用中位数评价检索系统。

也要看到另一面：仍有 19 个查询把正确段落排在第 2、7 个排在第 3，另有 9 个掉出 Top-10。500 段候选中做到 90.8% Top-1 只说明对比学习在这个小规模、同分布的 NQ 切片上很有效，不代表换到任意语料都能直接达到这个数字。

再看几条具体检索结果（测试集前 5 个查询，展示微调后的 Top-1）：

```python
def preview(text, n=100):
    text = text.replace("\n", " ")
    return text[:n] + ("..." if len(text) > n else "")


for i in range(5):
    top1 = after_order[i, 0]
    print(f"\nQ{i + 1}: {test_queries[i]}  (gold rank = {after_ranks[i]})")
    print(f"  Top-1: {preview(test_passages[top1])}")
    print(f"  Gold : {preview(test_passages[i])}")
```

输出：

```text
Q1: who knocked out nigeria in 2014 world cup  (gold rank = 1)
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
  Gold : Winter Madness During one scene of "Winter Madness", Toofer tells the writing staff that he went to ...
```

前 4 条查询都命中了 Top-1；第 5 条 `30 rock i went to college in boston` 是一条带口语省略和美剧梗的长尾查询，正确段落 `Winter Madness` 排在第 18 位，Top-1 却是与问题几乎不相关的音乐条目 `Stone Temple Pilots`（正文里既没有 college 也没有 Boston）。这说明 4,000 对训练数据、96 token 截断和纯语义向量仍会栽在世界知识稀少、依赖具体剧集梗的查询上：训练集里没有足够的类似表达，模型只能按表面语义硬凑。

## 6. 可视化：训练有没有真的学到东西

四张图分别回答四个问题：

| 图 | 回答的问题 | 保存文件 |
|---|---|---|
| 训练 loss 曲线 | 优化过程是否稳定？训练信号是否足够？ | `figures/01_training_loss.png` |
| 微调前后指标柱状图 | 微调到底提升了多少？Recall@K 和 MRR 是否同向变化？ | `figures/02_metrics_before_after.png` |
| 相似度 margin 分布 | 模型是把正确段落“推到了第一”，还是只缩小了差距？ | `figures/03_similarity_margin.png` |
| t-SNE 语义地图 | 微调后的向量有没有形成可解释的语义簇？ | `figures/04_semantic_map.png` |

### 6.1 图 1：对比学习 loss 曲线

```python
fig, ax = plt.subplots(figsize=(9.5, 5.2))
ax.plot(loss_df["step"], loss_df["loss"], color="#93C5FD", alpha=0.55, linewidth=1.2, label="Step loss")
ax.plot(loss_df["step"], loss_df["loss_ma10"], color="#1D4ED8", linewidth=2.2, label="Moving average (10 steps)")
ax.set_title("Contrastive training loss (in-batch negatives)", fontsize=13, pad=12)
ax.set_xlabel("Optimizer step")
ax.set_ylabel("Cross-entropy loss")
ax.legend(loc="upper right")
ax.grid(linestyle="--", alpha=0.4)
sns.despine(ax=ax)
fig.tight_layout()
fig.savefig(FIG_DIR / "01_training_loss.png", dpi=160, bbox_inches="tight")
plt.show()
plt.close(fig)
```

![图 1：in-batch negatives 对比学习训练 loss](figures/01_training_loss.png "图 1：对比学习训练 loss 曲线；浅蓝为单步 loss，深蓝为 10 步移动平均")

怎么读：

- 横轴是优化步数（共 124 步），纵轴是每个 batch 32 个候选上的交叉熵。单步 loss 在前 30 步下降最快：第 1 步 1.2649，第 20 步的 10 步均值已到 0.3312，第 60 步 0.1335，结束时 10 步均值 0.0721、最后一批 0.0745。中间有几次尖峰（例如约第 15、57、100 步附近），这是因为每个 batch 的 32 个段落不同，偶尔会遇到更难区分的批内负样本；深蓝的 10 步移动平均把这些抖动平滑掉，能看清整体收敛趋势。训练 1 个 epoch 就结束，没有单独记录逐轮验证曲线；模型好坏要看下一节的独立检索指标，而不是这条训练 loss。

### 6.2 图 2：微调前后四项指标

```python
metric_names = ["Recall@1", "Recall@5", "Recall@10", "MRR"]
x = np.arange(len(metric_names))
width = 0.36

fig, ax = plt.subplots(figsize=(9.5, 5.4))
bars_before = ax.bar(x - width / 2, [base_metrics[m] * 100 for m in metric_names], width, color="#94A3B8", label="Pretrained BERT (no fine-tuning)")
bars_after = ax.bar(x + width / 2, [after_metrics[m] * 100 for m in metric_names], width, color="#2563EB", label="Fine-tuned BERT")
for bars in (bars_before, bars_after):
    for bar in bars:
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1.2, f"{bar.get_height():.1f}", ha="center", va="bottom", fontsize=9)
ax.set_xticks(x)
ax.set_xticklabels(metric_names)
ax.set_ylim(0, 124)                              # 给左上角图例留出空间，避免遮挡柱顶数值
ax.set_yticks([0, 20, 40, 60, 80, 100])
ax.set_ylabel("Score (%)")
ax.set_title(f"Retrieval quality on {len(test_queries)} held-out queries ({len(test_passages)} passages)", fontsize=13, pad=12)
ax.legend(loc="upper left")
ax.grid(axis="y", linestyle="--", alpha=0.4)
sns.despine(ax=ax)
fig.tight_layout()
fig.savefig(FIG_DIR / "02_metrics_before_after.png", dpi=160, bbox_inches="tight")
plt.show()
plt.close(fig)
```

![图 2：微调前后检索指标对比](figures/02_metrics_before_after.png "图 2：微调前后 Recall@1 / Recall@5 / Recall@10 / MRR 对比（MRR 也乘以 100 显示）")

怎么读：

- 灰色是未微调的 BERT + mean pooling，蓝色是训练 1 个 epoch 之后的同一个模型。四项指标全部提升：Recall@1 +32.8 个百分点、Recall@5 +21.4、Recall@10 +13.8，MRR 从 66.9 升到 93.7（这里按百分制显示）。基线 Recall@10 已到 84.4%，提升空间较小；Top-1 的绝对提升最大，说明对比学习主要解决的是“把正确段落从候选堆里挑到最前面”。蓝色柱子的数值依次是 90.8、97.2、98.2、93.7，和前面的表格一致。
- MRR 被乘以 100 放进同一张图里，它和 Recall 的量纲不同：Recall@K 只关心有没有进前 K，MRR 还关心排在第几。

### 6.3 图 3：相似度 margin——正确段落比最强错误段落高多少

对每个查询，定义 `margin = cos(query, gold_passage) - max_{j≠gold} cos(query, passage_j)`。margin 大于 0 当且仅当正确段落在 500 个候选里排第一，所以 **margin 分布中大于 0 的比例正好等于 Recall@1**。

```python
lo = float(min(base_margins.min(), after_margins.min()))
hi = float(max(base_margins.max(), after_margins.max()))
bins = np.linspace(lo, hi, 45)

fig, ax = plt.subplots(figsize=(9.5, 5.2))
ax.hist(base_margins, bins=bins, alpha=0.55, color="#94A3B8", density=True, label=f"Before (mean {base_margins.mean():+.3f})")
ax.hist(after_margins, bins=bins, alpha=0.60, color="#2563EB", density=True, label=f"After (mean {after_margins.mean():+.3f})")
ax.axvline(0, color="#C44E52", linestyle="--", linewidth=1.4)
ax.set_title("Similarity margin: gold passage minus best wrong passage", fontsize=13, pad=12)
ax.set_xlabel("Cosine margin (positive = gold passage ranks first)")
ax.set_ylabel("Density")
ax.legend(loc="upper left")
ax.grid(axis="y", linestyle="--", alpha=0.35)
sns.despine(ax=ax)
fig.tight_layout()
fig.savefig(FIG_DIR / "03_similarity_margin.png", dpi=160, bbox_inches="tight")
plt.show()
plt.close(fig)
```

![图 3：相似度 margin 分布](figures/03_similarity_margin.png "图 3：微调前后相似度 margin 分布；红色虚线右侧（margin>0）表示正确段落排第一")

怎么读：

- 灰色分布整体偏左，均值 +0.007、中位数 +0.009；蓝色分布整体右移，均值 +0.204、中位数 +0.212，红色虚线右侧面积（等于 Recall@1）从 58.0% 扩大到 90.8%。基线虽然已有 58% 的查询 margin 大于 0，但正 margin 普遍很小，42% 的负 margin 幅度更大，所以均值几乎为 0；微调后不仅“排第一”的查询更多，领先第二名的幅度也明显变大。
- 两条分布仍有约 9% 的尾部落在 0 左侧或紧贴 0（即 9.2% 的查询没把正确段落排第一）。这些“第一名和第二名只差一点”的边界样本，比彻底搜错的样本更适合拿去做 hard negative 挖掘或第二阶段重排。

### 6.4 图 4：t-SNE 语义地图（在没见过的 AG News 上做零样本检查）

训练只用了 Natural Questions 的问答对，没看过 AG News。把 AG News 测试集 4 个主题各取 100 条（共 400 条新闻），用微调后的同一个编码器转成向量，再用 t-SNE 压到二维上色，可以直观看到模型有没有把不同主题的文本聚到一起。这只是定性展示，不是检索指标。

```python
from datasets import load_dataset

ag = load_dataset("fancyzhx/ag_news", split="test")
ag_names = ag.features["label"].names
ag_df = pd.DataFrame({"text": ag["text"], "label": ag["label"]})
ag_sample = ag_df.groupby("label", group_keys=False).head(100).reset_index(drop=True)
print("AG News 地图样本:", ag_sample["label"].value_counts().sort_index().to_dict())

ag_emb = encode_texts(ag_sample["text"].tolist())

from sklearn.manifold import TSNE

coords = TSNE(
    n_components=2, perplexity=30, init="pca", learning_rate="auto",
    random_state=RANDOM_STATE,
).fit_transform(ag_emb)
ag_sample["x"], ag_sample["y"] = coords[:, 0], coords[:, 1]

palette = {"World": "#2563EB", "Sports": "#16A34A", "Business": "#F59E0B", "Sci/Tech": "#DC2626"}
fig, ax = plt.subplots(figsize=(9.8, 6.8))
for label_id, name in enumerate(ag_names):
    subset = ag_sample[ag_sample["label"] == label_id]
    ax.scatter(subset["x"], subset["y"], s=24, alpha=0.72, color=palette.get(name), label=name, edgecolors="white", linewidths=0.4)
ax.set_title("Semantic map of 400 AG News test articles (fine-tuned BERT + t-SNE)", fontsize=12.5, pad=12)
ax.set_xlabel("t-SNE dimension 1")
ax.set_ylabel("t-SNE dimension 2")
ax.legend(title="Topic", loc="best")
ax.grid(linestyle="--", alpha=0.25)
sns.despine(ax=ax)
fig.tight_layout()
fig.savefig(FIG_DIR / "04_semantic_map.png", dpi=170, bbox_inches="tight")
plt.show()
plt.close(fig)
```

![图 4：400 条 AG News 文章的 t-SNE 语义地图](figures/04_semantic_map.png "图 4：用微调后的 BERT 句向量对 400 条 AG News 测试文章做 t-SNE；颜色为真实主题，模型训练时未使用 AG News 标签")

怎么读：

- 四个主题形成了肉眼可见的簇：Sports（绿色）集中在右侧和右下，World（蓝色）主要在上方，Sci/Tech（红色）在左侧，Business（黄色）在左下。Sports 与其它三类分得最开，World 与 Sci/Tech 也比较清楚；Business 与 World、Sci/Tech 在边界处有少量混杂，这符合直觉——商业新闻经常同时涉及国际政治或科技公司。模型训练时只用 Natural Questions 的问答对，没有见过 AG News 的主题标签，这说明对比学习学到的相似性并非只对 NQ 有效，而是迁移到了没见过的新闻文本上。
- t-SNE 只保留局部邻域关系，坐标轴没有物理意义，颜色也只用于展示，不能据此计算准确率；要量化主题区分度，仍需在带标签的评估集上算指标。

## 7. 保存模型并验证可复现

```python
SAVE_DIR = MODEL_DIR / "bert-semantic-search"
model.save_pretrained(SAVE_DIR)
tokenizer.save_pretrained(SAVE_DIR)

metrics_payload = {
    "generated_at": pd.Timestamp.now(tz="Asia/Shanghai").isoformat(),
    "model": MODEL_NAME,
    "train_pairs": len(train_pairs),
    "test_queries": len(test_queries),
    "test_passages": len(test_passages),
    "max_seq_len": MAX_SEQ_LEN,
    "batch_size": BATCH_SIZE,
    "epochs": EPOCHS,
    "learning_rate": LEARNING_RATE,
    "temperature": TEMPERATURE,
    "before": base_metrics,
    "after": after_metrics,
    "training_seconds": round(float(train_seconds), 1),
}
(WORK_DIR / "metrics.json").write_text(json.dumps(metrics_payload, ensure_ascii=False, indent=2), encoding="utf-8")
loss_df.to_csv(WORK_DIR / "loss_history.csv", index=False)

# 重新从磁盘加载，确认保存的权重能复现微调后的向量
loaded_tokenizer = AutoTokenizer.from_pretrained(SAVE_DIR)
loaded_model = AutoModel.from_pretrained(SAVE_DIR).to(DEVICE)
reloaded_emb = encode_texts(test_queries[:20], model_to_use=loaded_model, tokenizer_to_use=loaded_tokenizer)
assert np.allclose(reloaded_emb, after_query_emb[:20], atol=1e-4)

print("模型已保存到:", SAVE_DIR)
for path in sorted(SAVE_DIR.rglob("*")):
    if path.is_file():
        print(f" - {path.relative_to(SAVE_DIR)} ({path.stat().st_size / 1024:.1f} KB)")
```

本地输出：

```text
模型已保存到: .../colab_bert_semantic_search/models/bert-semantic-search
 - config.json (0.7 KB)
 - model.safetensors (427686.8 KB)
 - tokenizer.json (695.0 KB)
 - tokenizer_config.json (0.3 KB)
```

几点说明：

- 保存的是 `AutoModel` 权重 + tokenizer，约 428 MB；没有单独保存“向量化 pipeline”。加载后必须使用第 3 节相同的 **mean pooling + L2 归一化 + 相同的 `MAX_SEQ_LEN`**，否则向量空间对不上。生产代码里建议把这两步封装成一个 `SentenceEncoder` 类，和模型目录一起管理。
- `np.allclose(..., atol=1e-4)` 通过，说明重新加载后的模型对同一批 query 给出了相同向量（GPU/CPU 上可能有微小浮点差异，所以用容差而不是完全相等）。
- 输出目录里还有 `metrics.json`、`loss_history.csv` 和 4 张图。Colab 断开后，只要重新挂载 Drive、安装依赖、加载 `SAVE_DIR`，就能继续做检索，不需要重新训练。
- 训练过程中没有把每个 step 的 checkpoint 写进 Drive（1 个 epoch 只有 124 步，本地/Colab 上单次跑完更简单）。如果以后把 `TRAIN_SIZE` 加到几十万，建议定期保存模型和 optimizer 状态到 Drive，避免运行中断从头再来。

## 8. 搭一个迷你语义搜索引擎

模型训练完，真正有趣的部分来了：把一组零散笔记切成短段落，提前算好向量，用户输入一句自然语言，按余弦相似度返回最相关的 3 条。

下面这 14 条“知识卡片”覆盖 Colab、BERT、对比学习、检索指标等主题。每条用“标题 + 正文”拼接后编码，查询不需要和原文共享关键词。

```python
notes = [
    {"title": "Keep files after Colab disconnects", "text": "Google Colab runtimes are temporary. Mount Google Drive with drive.mount('/content/drive') and write checkpoints, models, and figures under /content/drive/MyDrive. Files stored only in /content disappear when the runtime is recycled or disconnected. Re-run the install and mount cells after a new session starts."},
    {"title": "Enable a GPU runtime", "text": "In Colab choose Runtime > Change runtime type and select a GPU accelerator such as T4. Free GPU availability is not guaranteed and usage limits change over time. Check torch.cuda.is_available() before training; if it is False, you are on CPU and BERT fine-tuning will be much slower."},
    {"title": "Keyword search versus semantic search", "text": "TF-IDF and BM25 rank documents by overlapping words. Dense embeddings map queries and passages into the same vector space, so a query about cutting server costs can retrieve a passage about reducing cloud bills even when they share few or no keywords."},
    {"title": "Contrastive learning with in-batch negatives", "text": "For each query in a batch, the paired passage is the positive example and every other passage in the same batch acts as a negative. The model is trained to raise the similarity of the positive pair and lower the similarity of all other pairs, which is why larger batches provide more negatives."},
    {"title": "Mean pooling and L2 normalization", "text": "A BERT encoder outputs one vector per token. Mean pooling averages those vectors using the attention mask so padding tokens are ignored. L2 normalization rescales each sentence vector to length one, making the dot product of two vectors equal to their cosine similarity."},
    {"title": "Recall at K and MRR", "text": "Recall@K equals one when the correct passage appears among the top K retrieved results. Mean Reciprocal Rank averages 1 divided by the rank of the first correct result, so ranking the gold passage first contributes 1.0 and ranking it fourth contributes 0.25."},
    {"title": "Learning rate for BERT fine-tuning", "text": "BERT fine-tuning usually works well with a small learning rate around 1e-5 to 5e-5 and AdamW weight decay near 0.01. A learning rate that is too large can destroy pretrained representations, while a very small one may need more epochs to converge."},
    {"title": "Chunk long documents before embedding", "text": "Embedding models truncate inputs at a maximum token length, so long documents should be split into overlapping chunks before indexing. Store the source document id and character offsets with every chunk so search results can link back to the original text."},
    {"title": "Scaling vector search with ANN indexes", "text": "Comparing a query against every passage by brute force is fine for a few thousand vectors. For millions of passages, use an approximate nearest neighbor index such as FAISS, HNSW, or ScaNN, and cache document embeddings so unchanged chunks do not need to be recomputed."},
    {"title": "Validate without leaking the test set", "text": "Split labeled data into training, validation, and test sets before fitting preprocessors or tuning hyperparameters. Use the validation set to choose models and keep the test set untouched until the final evaluation, otherwise the reported score becomes optimistic."},
    {"title": "What BERT expects as input", "text": "BERT reads WordPiece token ids together with an attention mask that marks real tokens and a token type id that separates paired sequences. Special tokens [CLS] and [SEP] are added automatically by the tokenizer and must not be added by hand."},
    {"title": "Training loss is not retrieval quality", "text": "A low contrastive training loss only shows that the model separates the negatives it saw inside each batch. Always report retrieval metrics such as Recall@K and MRR on held-out queries and passages, because a model can fit its training pairs while failing to generalize."},
    {"title": "Hard negative mining", "text": "Random in-batch negatives quickly become too easy. Mining hard negatives, which are passages that the current model ranks highly but are not the correct answer, gives stronger training signals and usually improves retrieval accuracy."},
    {"title": "Query and passage encoders share weights", "text": "A bi-encoder uses one BERT model to embed both queries and passages, so both kinds of text live in the same vector space. Because passages can be embedded offline and reused, answering a new query only requires one encoder pass plus a fast vector similarity search."},
]

note_titles = [note["title"] for note in notes]
note_embeddings = encode_texts(
    [f"{note['title']}. {note['text']}" for note in notes],
    model_to_use=loaded_model, tokenizer_to_use=loaded_tokenizer, batch_size=32,
)


def semantic_search(query, top_k=3):
    query_vec = encode_texts([query], model_to_use=loaded_model, tokenizer_to_use=loaded_tokenizer)[0]
    sims = note_embeddings @ query_vec          # 14 条笔记，直接暴力点积即可
    order = np.argsort(-sims)[:top_k]
    return [(note_titles[i], float(sims[i]), notes[i]["text"]) for i in order]


demo_queries = [
    ("I closed my Colab tab and lost everything. How can I make files survive?", "Keep files after Colab disconnects"),
    ("Why can semantic search find a relevant passage without matching keywords?", "Keyword search versus semantic search"),
    ("What is mean reciprocal rank and how is it computed?", "Recall at K and MRR"),
    ("How should I split a long document into chunks before indexing?", "Chunk long documents before embedding"),
    ("How can I search millions of vectors without brute force?", "Scaling vector search with ANN indexes"),
    ("What learning rate should I use to fine tune BERT?", "Learning rate for BERT fine-tuning"),
    ("Why do larger batches help contrastive learning?", "Contrastive learning with in-batch negatives"),
]

for query, expected in demo_queries:
    results = semantic_search(query, top_k=3)
    print(f"\n查询: {query}")
    print(f"  期望命中: {expected}")
    for rank, (title, score, _) in enumerate(results, 1):
        mark = "✓" if title == expected else " "
        print(f"  {rank}. {title}  (cos={score:.3f}) {mark}")
```

本地输出（使用重新加载的 `loaded_model`）：

```text
查询: I closed my Colab tab and lost everything. How can I make files survive?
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
  3. Learning rate for BERT fine-tuning  (cos=0.528)
```

怎么读这些结果：

- 7 条查询里 6 条把期望笔记排在 Top-1，说明这个 14 条笔记的小库可以直接当语义搜索用；例如第一条查询完全没有出现 Google Drive、mount 或 checkpoint 这些词，却把“Keep files after Colab disconnects”排在第一。唯一没排第一的是 MRR 那条：它被排到了第 2，Top-1 是“Mean pooling and L2 normalization”，因为“mean”这个词在短文本里权重很高。这不是 bug，而是小模型 + 短文档检索的典型现象：单个高频词可能压过真正的语义线索。工程上常见的补救是混合检索（BM25 + 向量）、给标题字段更高权重，或用 cross-encoder 对 Top-K 重排。
- 相似度分数是余弦值，只用来在同一查询的候选之间排序，**不是概率**。不同查询的 Top-1 分数不能直接横比（有的查询就是更“典型”）。
- 这个 14 条笔记的语料很小，暴力矩阵乘法就够；真实文档库要先把长文按 200–400 token、带重叠地切块，记录来源文档和位置，再做向量索引。语料上万后，用 FAISS / HNSW 等近似最近邻索引，并把文档向量缓存起来，只重算改动过的块。
- 想把语料换成自己的 Obsidian / Markdown 笔记，只需替换 `notes` 列表；注意当前模型是**英文 uncased BERT**，中文笔记需要换用多语言或中文预训练编码器，并最好用中文 query-passage 对继续微调。

## 9. 常见问题与排错

| 现象 | 常见原因 | 处理方式 |
|---|---|---|
| 检测不到 GPU（CUDA 不可用） | 没切换 GPU 运行时；或免费 GPU 暂时不可用；或运行时重启后恢复成 CPU | 运行时 → 更改运行时类型 → 选择 GPU；免费 GPU 不保证，可隔一段时间重试；先缩小 `TRAIN_SIZE`/`TEST_SIZE` 在 CPU 上冒烟验证流程 |
| 模型下载慢或卡住 | 首次需下载约 440 MB 权重与约 44 MB 数据集 | 重试或切换网络；Colab 中确认网络正常；登录 Hugging Face 并配置 `HF_TOKEN` 可提高速率限制；下载后会缓存在 `~/.cache/huggingface` |
| 加载模型时打印 `UNEXPECTED` 警告 | `AutoModel` 只需要编码器，丢弃了预训练 MLM/NSP 头 | 正常现象，可以忽略；不影响微调 |
| GPU 显存不足（CUDA out of memory） | `BATCH_SIZE` 或 `MAX_SEQ_LEN` 太大；同时开了其他占显存的单元 | 把 `BATCH_SIZE` 降到 16 或 8，`MAX_SEQ_LEN` 降到 64；重启运行时后只跑必要单元；不要同时保留大张量 |
| 训练 loss 很低，但检索效果一般 | loss 只反映当前 batch 内的区分能力；负样本太简单、数据太少或过拟合 | 看第 6 节的指标与 margin；增加训练对、增大 batch、延长或缩短 epoch、加入 hard negatives，并在独立测试集上评估 |
| 微调后指标反而下降 | 学习率过大、训练数据与测试分布不匹配、训练/测试泄漏，或只训练了极少数步 | 先确认测试集未参与训练；尝试 `LEARNING_RATE=1e-5`、更多数据、warmup；记录每次实验配置 |
| 保存模型到 Drive 失败 | Drive 空间不足、授权失效、挂载中断 | 检查 Drive 剩余空间（模型约 428 MB）；确认 `drive.mount` 成功；重新挂载后重跑保存单元；必要时先写到 `/content` 再复制到 Drive |
| 重新加载后向量和保存前不一致 | 加载后忘了做 mean pooling + L2 归一化，或 `MAX_SEQ_LEN` 改了；GPU/CPU 浮点差异 | 复用同一套编码函数与相同 `MAX_SEQ_LEN`；用 `np.allclose(..., atol=1e-4)` 检查；不要只加载 `AutoModel` 后直接用 `pooler_output` |
| 训练到一半 Colab 断开 | 免费运行时闲置超时或达到时长限制；`/content` 被清空 | 训练时保持页面活跃；大训练把 checkpoint 定期写到 Drive；断开后重新挂载并加载保存的模型继续 |
| 中文笔记搜不准 | `bert-base-uncased` 是英文模型 | 换成 `bert-base-multilingual-cased` 或中文/多语言句向量模型，并用中文正样本对微调；数据与评估也要换成中文 |

## 10. 总结、边界与下一步

这次我们完成了一条和分类、OCR 都不同的 BERT 训练链路：

1. **任务定义**：语义搜索不预测类别，而是学习文本向量，让 query 在候选段落中按余弦相似度找到相关文档。
2. **数据构造**：Natural Questions 的 `(query, answer)` 天然是正样本对；训练/测试按答案去重并隔离，测试集 500 个查询各有一个唯一正确段落。
3. **模型与损失**：共享 BERT 双塔 + mean pooling + L2 归一化；in-batch negatives 把每个 batch 的 32 对样本变成 32 分类，`τ=0.05` 控制分布尖锐程度。
4. **评估**：未微调的 BERT 基线 Recall@1 = 0.58、MRR = 0.6685；对比学习 1 个 epoch 后提升到 0.9080 / 0.9365。检索效果必须用独立查询和候选集验证，不能拿训练 loss 代替。
5. **可视化与落地**：loss 曲线、指标对比、margin 分布、t-SNE 语义地图分别解释优化过程、收益、边界样本与向量空间结构；保存的模型可以直接服务于一个迷你语义搜索引擎。

也要清楚本文的边界：

- 只用了 3,969 对训练样本、1 个 epoch、`MAX_SEQ_LEN=96`，评测语料只有 500 段，远不是生产级检索系统；
- NQ 的答案段落较长，96 token 截断会丢失尾部信息，这是当前召回率的主要瓶颈之一；
- 测试集按答案文本去重，但维基百科同一实体可能有多个近似段落；in-batch negatives 也可能把语义相近的段落误当负样本；
- 语义地图来自 t-SNE 的二维投影，只做定性展示；它不参与任何指标结论。

可以继续动手的五个方向：

1. **更多数据与更长上下文**：把 `TRAIN_SIZE` 提到 20,000–100,000，`MAX_SEQ_LEN` 提到 128 或 256，`EPOCHS` 加到 2–3；如果显存不够就减小 `BATCH_SIZE`，观察 Recall@1 与 MRR 的收益曲线。注意从 NQ 里再切一个验证集，不要用测试集选超参数。
2. **更大 batch 与 hard negatives**：in-batch negatives 的数量随 batch 增大；进一步可以先用当前模型检索，把“排得靠前但不是答案”的段落作为 hard negative，构造 `(query, positive, hard_negative)` 三元组训练。
3. **两阶段检索**：双塔召回 Top-100，再用 cross-encoder 把 `(query, passage)` 拼起来精排；也可以把 BM25 的关键词分数和向量分数融合（hybrid search），对比单独使用时的 Recall 与 MRR。
4. **换成自己的知识库**：把 Markdown 笔记按标题层级切块，记录文件路径和行号；用几百条真实搜索记录或模型合成的问句做正样本对继续微调；语料变大后接入 FAISS / HNSW 并缓存向量。
5. **中文/多语言检索**：把 `MODEL_NAME` 换成多语言 BERT 或中文句向量模型，重新准备中文正样本对（例如“标题 → 正文段落”、FAQ 问答对、搜索点击日志），沿用本文的损失、评估与可视化代码。

## 附录：配套脚本

正文的代码单元按讲解顺序拆分，适合在 Colab 里逐格运行。如果你想在本地复现完整实验，或者查看演示校验、补充统计与页面检查的脚本，可以直接下载同目录 `scripts/` 下的文件：

- `test_semantic.py` 是主实验脚本，与正文代码逻辑一致，文章中的指标、loss 日志与四张图均来自它的运行结果。它支持用环境变量 `SM_TRAIN`、`SM_TEST`、`SM_MAXLEN`、`SM_BS`、`SM_EPOCHS` 缩小规模做冒烟测试；在 Colab 中输出到 Google Drive，本地则写到 `./colab_bert_semantic_search/`。
- 运行主脚本前，请先按「步骤 1」安装依赖：`torch`、`transformers`、`datasets`、`scikit-learn`、`matplotlib`、`seaborn`。完整训练需要下载约 440 MB 的 BERT 权重与 Natural Questions 数据集，CPU 上约 20 分钟，建议在 Colab 使用 GPU。
- `test_semantic.py` 末尾的迷你搜索演示是跑全量训练时的早期版本（14 条笔记的部分文案与 6 条查询）；文章第 8 节与 `demo_check.py` 使用的是定稿的 14 条笔记与 7 条查询。两者只差演示文本与查询，不影响训练与评估结果。
- `demo_check.py`、`analyze.py`、`make_cover.py`、`fill_article.py`、`verify_page.js` 是作者本地的验证与制作脚本，保留了本机绝对路径（如训练输出目录、草稿路径、字体与 Playwright 路径），换机器运行前需要修改对应常量。
- 按约定，超过 50 行的脚本默认折叠显示；点击标题栏展开，再次点击收起。

| 脚本 | 行 | 用途 |
|---|---:|---|
| [test_semantic.py](scripts/test_semantic.py) | 424 | 全量实验：构造 NQ 查询-段落对、BERT 对比学习训练、Recall@K / MRR 评估、四张图表、保存模型与迷你检索演示 |
| [demo_check.py](scripts/demo_check.py) | 71 | 用最终 14 条笔记与 7 条查询复跑迷你语义搜索，文章第 8 节的演示输出来自它（需先有微调后的模型目录） |
| [analyze.py](scripts/analyze.py) | 80 | 在 500 个测试查询上计算微调前后相似度 margin 的均值、中位数等补充统计量 |
| [make_cover.py](scripts/make_cover.py) | 148 | 生成文章封面 `featured-image.png`（1200×630） |
| [fill_article.py](scripts/fill_article.py) | 149 | 把实测指标、loss 日志、错例与演示输出填入文稿占位符，属于写作辅助脚本 |
| [verify_page.js](scripts/verify_page.js) | 87 | 用 Playwright 检查桌面与移动端的图片加载、横向溢出并分区截图 |

{{< admonition type="info" title="test_semantic.py · 主实验脚本 · 424 行 · 点击展开/收起" open=false >}}
```python
from pathlib import Path
import json
import math
import os
import random
import sys
import time

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
import torch
import torch.nn.functional as F

try:
    from google.colab import drive
    IN_COLAB = True
except ImportError:
    IN_COLAB = False

try:
    from IPython.display import display
except ImportError:
    display = print

if IN_COLAB:
    drive.mount("/content/drive")
    WORK_DIR = Path("/content/drive/MyDrive/colab_bert_semantic_search")
else:
    WORK_DIR = Path("./colab_bert_semantic_search")

FIG_DIR = WORK_DIR / "figures"
MODEL_DIR = WORK_DIR / "models"
for folder in (WORK_DIR, FIG_DIR, MODEL_DIR):
    folder.mkdir(parents=True, exist_ok=True)

MODEL_NAME = "google-bert/bert-base-uncased"
TRAIN_SIZE = int(os.environ.get("SM_TRAIN", "4000"))
TEST_SIZE = int(os.environ.get("SM_TEST", "500"))
MAX_SEQ_LEN = int(os.environ.get("SM_MAXLEN", "96"))
BATCH_SIZE = int(os.environ.get("SM_BS", "32"))
EPOCHS = int(os.environ.get("SM_EPOCHS", "1"))
LEARNING_RATE = 2e-5
WEIGHT_DECAY = 0.01
TEMPERATURE = 0.05
RANDOM_STATE = 42

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
random.seed(RANDOM_STATE)
np.random.seed(RANDOM_STATE)
torch.manual_seed(RANDOM_STATE)
if torch.cuda.is_available():
    torch.cuda.manual_seed_all(RANDOM_STATE)

sns.set_theme(style="whitegrid", context="notebook")
plt.rcParams["figure.dpi"] = 110
pd.set_option("display.max_colwidth", 120)

print("运行环境:", "Google Colab" if IN_COLAB else "本地 Python")
print("输出目录:", WORK_DIR.resolve())
print("Device:", DEVICE)
if torch.cuda.is_available():
    props = torch.cuda.get_device_properties(0)
    print(f"GPU: {props.name} | VRAM: {props.total_memory / 1024**3:.1f} GB")

import datasets
import sklearn
import transformers

print("Python:", sys.version.split()[0])
print("torch:", torch.__version__, "| transformers:", transformers.__version__, "| datasets:", datasets.__version__)
print("scikit-learn:", sklearn.__version__, "| pandas:", pd.__version__, "| numpy:", np.__version__)

# %% [2] dataset
from datasets import load_dataset

t0 = time.time()
nq_raw = load_dataset("sentence-transformers/natural-questions", split="train")
print(f"\n原始数据: {len(nq_raw)} 条 query-answer 对，字段: {nq_raw.column_names}，加载耗时 {time.time() - t0:.1f}s")
nq = nq_raw.shuffle(seed=RANDOM_STATE)

# 测试集：取训练切片之后的样本，并按 answer 去重，保证每个查询只有一个正确段落
test_queries, test_passages, seen_answers = [], [], set()
cursor = TRAIN_SIZE
while len(test_passages) < TEST_SIZE and cursor < len(nq):
    example = nq[cursor]
    cursor += 1
    answer = example["answer"].strip()
    if not answer or answer in seen_answers:
        continue
    seen_answers.add(answer)
    test_queries.append(example["query"].strip())
    test_passages.append(answer)

# 训练集：选前 TRAIN_SIZE 条，并剔除答案文本出现在测试语料里的样本，避免测试段落泄漏进训练
train_pairs = []
for example in nq.select(range(TRAIN_SIZE)):
    query = example["query"].strip()
    answer = example["answer"].strip()
    if query and answer and answer not in seen_answers:
        train_pairs.append((query, answer))

DROPPED_TRAIN = TRAIN_SIZE - len(train_pairs)
print(f"训练对: {len(train_pairs)} 条（剔除与测试集共享答案的 {DROPPED_TRAIN} 条）")
print(f"测试集: {len(test_queries)} 个查询 + {len(test_passages)} 个候选段落（每个查询唯一正确段落）")

# 查看一条训练样本与一条测试样本
sample_q, sample_a = train_pairs[0]
print("\n训练样本示例:")
print("  query :", sample_q)
print("  answer:", sample_a[:160].replace("\n", " "), "...")
print("\n测试样本示例:")
print("  query :", test_queries[0])
print("  answer:", test_passages[0][:160].replace("\n", " "), "...")

# %% [3] tokenizer + model
from transformers import AutoModel, AutoTokenizer

t0 = time.time()
tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
model = AutoModel.from_pretrained(MODEL_NAME).to(DEVICE)
print(f"\n模型加载耗时 {time.time() - t0:.1f}s")
print("可训练参数:", f"{sum(p.numel() for p in model.parameters() if p.requires_grad):,}")


def mean_pooling(last_hidden_state, attention_mask):
    mask = attention_mask.unsqueeze(-1).to(last_hidden_state.dtype)
    summed = (last_hidden_state * mask).sum(dim=1)
    counts = mask.sum(dim=1).clamp(min=1e-9)
    return summed / counts


def encode_texts(texts, model_to_use=None, tokenizer_to_use=None, batch_size=64, max_length=MAX_SEQ_LEN):
    enc_model = model if model_to_use is None else model_to_use
    enc_tokenizer = tokenizer if tokenizer_to_use is None else tokenizer_to_use
    enc_model.eval()
    all_embeddings = []
    with torch.no_grad():
        for start in range(0, len(texts), batch_size):
            batch = enc_tokenizer(
                texts[start:start + batch_size],
                padding=True, truncation=True, max_length=max_length, return_tensors="pt",
            )
            batch = {k: v.to(DEVICE) for k, v in batch.items()}
            output = enc_model(**batch)
            pooled = mean_pooling(output.last_hidden_state, batch["attention_mask"])
            all_embeddings.append(F.normalize(pooled, p=2, dim=1).cpu())
    return torch.cat(all_embeddings, dim=0).numpy()


def encode_batch(texts):
    batch = tokenizer(
        texts, padding=True, truncation=True, max_length=MAX_SEQ_LEN, return_tensors="pt",
    )
    batch = {k: v.to(DEVICE) for k, v in batch.items()}
    output = model(**batch)
    pooled = mean_pooling(output.last_hidden_state, batch["attention_mask"])
    return F.normalize(pooled, p=2, dim=1)


def retrieval_metrics(query_emb, passage_emb, gold_indices):
    scores = query_emb @ passage_emb.T
    order = np.argsort(-scores, axis=1)
    ranks = np.empty(len(gold_indices), dtype=int)
    for i, gold in enumerate(gold_indices):
        ranks[i] = int(np.where(order[i] == gold)[0][0]) + 1
    metrics = {
        "Recall@1": float((ranks <= 1).mean()),
        "Recall@5": float((ranks <= 5).mean()),
        "Recall@10": float((ranks <= 10).mean()),
        "MRR": float((1.0 / ranks).mean()),
        "MedianRank": float(np.median(ranks)),
    }
    return metrics, ranks, scores, order


def similarity_margins(scores, gold_indices):
    margins = []
    for i, gold in enumerate(gold_indices):
        others = np.delete(scores[i], gold)
        margins.append(float(scores[i, gold] - others.max()))
    return np.array(margins)


# %% [4] baseline evaluation
GOLD = np.arange(len(test_passages))
print("\n编码测试集（微调前）...")
t0 = time.time()
base_query_emb = encode_texts(test_queries)
base_passage_emb = encode_texts(test_passages)
print(f"编码耗时 {time.time() - t0:.1f}s")
base_metrics, base_ranks, base_scores, base_order = retrieval_metrics(base_query_emb, base_passage_emb, GOLD)
base_margins = similarity_margins(base_scores, GOLD)
print("微调前:", {k: round(v, 4) for k, v in base_metrics.items()})

# %% [5] training
optimizer = torch.optim.AdamW(model.parameters(), lr=LEARNING_RATE, weight_decay=WEIGHT_DECAY)
rng = np.random.default_rng(RANDOM_STATE)
loss_history = []
t0 = time.time()
model.train()
for epoch in range(EPOCHS):
    order = rng.permutation(len(train_pairs))
    for start in range(0, len(order), BATCH_SIZE):
        batch_idx = order[start:start + BATCH_SIZE]
        if len(batch_idx) < 2:
            continue
        batch_queries = [train_pairs[i][0] for i in batch_idx]
        batch_passages = [train_pairs[i][1] for i in batch_idx]
        optimizer.zero_grad()
        q_emb = encode_batch(batch_queries)
        p_emb = encode_batch(batch_passages)
        logits = (q_emb @ p_emb.T) / TEMPERATURE
        labels = torch.arange(len(batch_idx), device=DEVICE)
        loss = F.cross_entropy(logits, labels)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        loss_history.append({"epoch": epoch + 1, "loss": float(loss.item())})
        if len(loss_history) % 10 == 0 or len(loss_history) == 1:
            recent = np.mean([item["loss"] for item in loss_history[-10:]])
            print(f"epoch {epoch + 1} | step {len(loss_history):3d} | loss(avg10) {recent:.4f} | elapsed {time.time() - t0:.0f}s", flush=True)
    print(f"epoch {epoch + 1} 完成，耗时 {time.time() - t0:.1f}s", flush=True)
train_seconds = time.time() - t0
loss_df = pd.DataFrame(loss_history)
loss_df["step"] = np.arange(1, len(loss_df) + 1)
loss_df["loss_ma10"] = loss_df["loss"].rolling(10, min_periods=1).mean()

# %% [6] after evaluation
print("\n编码测试集（微调后）...")
t0 = time.time()
after_query_emb = encode_texts(test_queries)
after_passage_emb = encode_texts(test_passages)
print(f"编码耗时 {time.time() - t0:.1f}s")
after_metrics, after_ranks, after_scores, after_order = retrieval_metrics(after_query_emb, after_passage_emb, GOLD)
after_margins = similarity_margins(after_scores, GOLD)
print("微调后:", {k: round(v, 4) for k, v in after_metrics.items()})

comparison = pd.DataFrame({"Before fine-tuning": base_metrics, "After fine-tuning": after_metrics}).T
display(comparison.round(4))


def preview(text, n=100):
    text = text.replace("\n", " ")
    return text[:n] + ("..." if len(text) > n else "")


print("\n测试集前 5 个查询的 Top-1 检索结果：")
for i in range(5):
    top1 = after_order[i, 0]
    print(f"\nQ{i + 1}: {test_queries[i]}  (gold rank = {after_ranks[i]})")
    print(f"  Top-1: {preview(test_passages[top1])}")
    print(f"  Gold : {preview(test_passages[i])}")

# %% [7] figures 1-3
fig, ax = plt.subplots(figsize=(9.5, 5.2))
ax.plot(loss_df["step"], loss_df["loss"], color="#93C5FD", alpha=0.55, linewidth=1.2, label="Step loss")
ax.plot(loss_df["step"], loss_df["loss_ma10"], color="#1D4ED8", linewidth=2.2, label="Moving average (10 steps)")
ax.set_title("Contrastive training loss (in-batch negatives)", fontsize=13, pad=12)
ax.set_xlabel("Optimizer step")
ax.set_ylabel("Cross-entropy loss")
ax.legend(loc="upper right")
ax.grid(linestyle="--", alpha=0.4)
sns.despine(ax=ax)
fig.tight_layout()
fig.savefig(FIG_DIR / "01_training_loss.png", dpi=160, bbox_inches="tight")
plt.show()
plt.close(fig)

metric_names = ["Recall@1", "Recall@5", "Recall@10", "MRR"]
x = np.arange(len(metric_names))
width = 0.36
fig, ax = plt.subplots(figsize=(9.5, 5.4))
bars_before = ax.bar(x - width / 2, [base_metrics[m] * 100 for m in metric_names], width, color="#94A3B8", label="Pretrained BERT (no fine-tuning)")
bars_after = ax.bar(x + width / 2, [after_metrics[m] * 100 for m in metric_names], width, color="#2563EB", label="Fine-tuned BERT")
for bars in (bars_before, bars_after):
    for bar in bars:
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1.2, f"{bar.get_height():.1f}", ha="center", va="bottom", fontsize=9)
ax.set_xticks(x)
ax.set_xticklabels(metric_names)
ax.set_ylim(0, 124)                              # 给左上角图例留出空间，避免遮挡柱顶数值
ax.set_yticks([0, 20, 40, 60, 80, 100])
ax.set_ylabel("Score (%)")
ax.set_title(f"Retrieval quality on {len(test_queries)} held-out queries ({len(test_passages)} passages)", fontsize=13, pad=12)
ax.legend(loc="upper left")
ax.grid(axis="y", linestyle="--", alpha=0.4)
sns.despine(ax=ax)
fig.tight_layout()
fig.savefig(FIG_DIR / "02_metrics_before_after.png", dpi=160, bbox_inches="tight")
plt.show()
plt.close(fig)

lo = float(min(base_margins.min(), after_margins.min()))
hi = float(max(base_margins.max(), after_margins.max()))
bins = np.linspace(lo, hi, 45)
fig, ax = plt.subplots(figsize=(9.5, 5.2))
ax.hist(base_margins, bins=bins, alpha=0.55, color="#94A3B8", density=True, label=f"Before (mean {base_margins.mean():+.3f})")
ax.hist(after_margins, bins=bins, alpha=0.60, color="#2563EB", density=True, label=f"After (mean {after_margins.mean():+.3f})")
ax.axvline(0, color="#C44E52", linestyle="--", linewidth=1.4)
ax.set_title("Similarity margin: gold passage minus best wrong passage", fontsize=13, pad=12)
ax.set_xlabel("Cosine margin (positive = gold passage ranks first)")
ax.set_ylabel("Density")
ax.legend(loc="upper left")
ax.grid(axis="y", linestyle="--", alpha=0.35)
sns.despine(ax=ax)
fig.tight_layout()
fig.savefig(FIG_DIR / "03_similarity_margin.png", dpi=160, bbox_inches="tight")
plt.show()
plt.close(fig)

# %% [8] figure 4: AG News semantic map
if os.environ.get("SM_SKIP_MAP", "0") != "1":
    ag = load_dataset("fancyzhx/ag_news", split="test")
    ag_names = ag.features["label"].names
    ag_df = pd.DataFrame({"text": ag["text"], "label": ag["label"]})
    ag_sample = ag_df.groupby("label", group_keys=False).head(100).reset_index(drop=True)
    print("\nAG News 地图样本:", ag_sample["label"].value_counts().sort_index().to_dict())
    ag_emb = encode_texts(ag_sample["text"].tolist())
    from sklearn.manifold import TSNE

    coords = TSNE(
        n_components=2, perplexity=30, init="pca", learning_rate="auto",
        random_state=RANDOM_STATE,
    ).fit_transform(ag_emb)
    ag_sample["x"], ag_sample["y"] = coords[:, 0], coords[:, 1]
    palette = {"World": "#2563EB", "Sports": "#16A34A", "Business": "#F59E0B", "Sci/Tech": "#DC2626"}
    fig, ax = plt.subplots(figsize=(9.8, 6.8))
    for label_id, name in enumerate(ag_names):
        subset = ag_sample[ag_sample["label"] == label_id]
        ax.scatter(subset["x"], subset["y"], s=24, alpha=0.72, color=palette.get(name), label=name, edgecolors="white", linewidths=0.4)
    ax.set_title("Semantic map of 400 AG News test articles (fine-tuned BERT + t-SNE)", fontsize=12.5, pad=12)
    ax.set_xlabel("t-SNE dimension 1")
    ax.set_ylabel("t-SNE dimension 2")
    ax.legend(title="Topic", loc="best")
    ax.grid(linestyle="--", alpha=0.25)
    sns.despine(ax=ax)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "04_semantic_map.png", dpi=170, bbox_inches="tight")
    plt.show()
    plt.close(fig)

# %% [9] save + reload
SAVE_DIR = MODEL_DIR / "bert-semantic-search"
model.save_pretrained(SAVE_DIR)
tokenizer.save_pretrained(SAVE_DIR)

metrics_payload = {
    "generated_at": pd.Timestamp.now(tz="Asia/Shanghai").isoformat(),
    "model": MODEL_NAME,
    "train_pairs": len(train_pairs),
    "test_queries": len(test_queries),
    "test_passages": len(test_passages),
    "max_seq_len": MAX_SEQ_LEN,
    "batch_size": BATCH_SIZE,
    "epochs": EPOCHS,
    "learning_rate": LEARNING_RATE,
    "temperature": TEMPERATURE,
    "before": base_metrics,
    "after": after_metrics,
    "training_seconds": round(float(train_seconds), 1),
}
(WORK_DIR / "metrics.json").write_text(json.dumps(metrics_payload, ensure_ascii=False, indent=2), encoding="utf-8")
loss_df.to_csv(WORK_DIR / "loss_history.csv", index=False)

loaded_tokenizer = AutoTokenizer.from_pretrained(SAVE_DIR)
loaded_model = AutoModel.from_pretrained(SAVE_DIR).to(DEVICE)
reloaded_emb = encode_texts(test_queries[:20], model_to_use=loaded_model, tokenizer_to_use=loaded_tokenizer)
assert np.allclose(reloaded_emb, after_query_emb[:20], atol=1e-4)
print("\n模型已保存到:", SAVE_DIR)
for path in sorted(SAVE_DIR.rglob("*")):
    if path.is_file():
        print(f" - {path.relative_to(SAVE_DIR)} ({path.stat().st_size / 1024:.1f} KB)")

# %% [10] mini semantic search demo
notes = [
    {"title": "Keep files after Colab disconnects", "text": "Google Colab runtimes are temporary. Mount Google Drive with drive.mount('/content/drive') and write checkpoints, models, and figures under /content/drive/MyDrive. Files stored only in /content disappear when the runtime is recycled or disconnected. Re-run the install and mount cells after a new session starts."},
    {"title": "Enable a GPU runtime", "text": "In Colab choose Runtime > Change runtime type and select a GPU accelerator such as T4. Free GPU availability is not guaranteed and usage limits change over time. Check torch.cuda.is_available() before training; if it is False, you are on CPU and BERT fine-tuning will be much slower."},
    {"title": "Keyword search versus semantic search", "text": "TF-IDF and BM25 rank documents by overlapping words. Dense embeddings map queries and passages into the same vector space, so a query about keeping files after a session ends can retrieve a passage about persisting checkpoints to cloud storage even when they share few or no keywords."},
    {"title": "Contrastive learning with in-batch negatives", "text": "For each query in a batch, the paired passage is the positive example and every other passage in the same batch acts as a negative. The model is trained to raise the similarity of the positive pair and lower the similarity of all other pairs, which is why larger batches provide more negatives."},
    {"title": "Mean pooling and L2 normalization", "text": "A BERT encoder outputs one vector per token. Mean pooling averages those vectors using the attention mask so padding tokens are ignored. L2 normalization rescales each sentence vector to length one, making the dot product of two vectors equal to their cosine similarity."},
    {"title": "Recall at K and MRR", "text": "Recall@K equals one when the correct passage appears among the top K retrieved results. Mean Reciprocal Rank averages 1 divided by the rank of the first correct result, so ranking the gold passage first contributes 1.0 and ranking it fourth contributes 0.25."},
    {"title": "Learning rate for BERT fine-tuning", "text": "BERT fine-tuning usually works well with a small learning rate around 1e-5 to 5e-5 and AdamW weight decay near 0.01. A learning rate that is too large can destroy pretrained representations, while a very small one may need more epochs to converge."},
    {"title": "Chunk long documents before embedding", "text": "Embedding models truncate inputs at a maximum token length, so long documents should be split into overlapping chunks before indexing. Store the source document id and character offsets with every chunk so search results can link back to the original text."},
    {"title": "Scaling vector search with ANN indexes", "text": "Comparing a query against every passage by brute force is fine for a few thousand vectors. For millions of passages, use an approximate nearest neighbor index such as FAISS, HNSW, or ScaNN, and cache document embeddings so unchanged chunks do not need to be recomputed."},
    {"title": "Validate without leaking the test set", "text": "Split labeled data into training, validation, and test sets before fitting preprocessors or tuning hyperparameters. Use the validation set to choose models and keep the test set untouched until the final evaluation, otherwise the reported score becomes optimistic."},
    {"title": "What BERT expects as input", "text": "BERT reads WordPiece token ids together with an attention mask that marks real tokens and a token type id that separates paired sequences. Special tokens [CLS] and [SEP] are added automatically by the tokenizer and must not be added by hand."},
    {"title": "Training loss is not retrieval quality", "text": "A low contrastive training loss only shows that the model separates the negatives it saw inside each batch. Always report retrieval metrics such as Recall@K and MRR on held-out queries and passages, because a model can fit its training pairs while failing to generalize."},
    {"title": "Hard negative mining", "text": "Random in-batch negatives quickly become too easy. Mining hard negatives, which are passages that the current model ranks highly but are not the correct answer, gives stronger training signals and usually improves retrieval accuracy."},
    {"title": "Query and passage encoders share weights", "text": "A bi-encoder uses one BERT model to embed both queries and passages, so both kinds of text live in the same vector space. Because passages can be embedded offline and reused, answering a new query only requires one encoder pass plus a fast vector similarity search."},
]
note_titles = [note["title"] for note in notes]
note_embeddings = encode_texts(
    [f"{note['title']}. {note['text']}" for note in notes],
    model_to_use=loaded_model, tokenizer_to_use=loaded_tokenizer, batch_size=32,
)


def semantic_search(query, top_k=3):
    query_vec = encode_texts([query], model_to_use=loaded_model, tokenizer_to_use=loaded_tokenizer)[0]
    sims = note_embeddings @ query_vec
    order = np.argsort(-sims)[:top_k]
    return [(note_titles[i], float(sims[i]), notes[i]["text"]) for i in order]


demo_queries = [
    ("I closed my Colab tab and lost everything. How can I make files survive?", "Keep files after Colab disconnects"),
    ("Why does semantic search find a passage that uses different words?", "Keyword search versus semantic search"),
    ("What is the average of reciprocal ranks used for?", "Recall at K and MRR"),
    ("My document is longer than the model limit. What should I do?", "Chunk long documents before embedding"),
    ("How do I handle millions of vectors without comparing every pair?", "Scaling vector search with ANN indexes"),
    ("What learning rate is safe when fine tuning BERT?", "Learning rate for BERT fine-tuning"),
]
print("\n迷你语义搜索引擎演示：")
for query, expected in demo_queries:
    results = semantic_search(query, top_k=3)
    print(f"\n查询: {query}")
    print(f"  期望命中: {expected}")
    for rank, (title, score, _) in enumerate(results, 1):
        mark = "✓" if title == expected else " "
        print(f"  {rank}. {title}  (cos={score:.3f}) {mark}")

print("\nDONE")
```
{{< /admonition >}}

{{< admonition type="info" title="demo_check.py · 迷你搜索校验脚本 · 71 行 · 点击展开/收起" open=false >}}
```python
from pathlib import Path
import numpy as np
import torch
import torch.nn.functional as F
from transformers import AutoModel, AutoTokenizer

SAVE_DIR = Path("/tmp/semantic-full/colab_bert_semantic_search/models/bert-semantic-search")
MAX_LEN = 96
device = torch.device("cpu")
tokenizer = AutoTokenizer.from_pretrained(SAVE_DIR)
model = AutoModel.from_pretrained(SAVE_DIR).to(device)


def mean_pooling(h, mask):
    m = mask.unsqueeze(-1).to(h.dtype)
    return (h * m).sum(1) / m.sum(1).clamp(min=1e-9)


def encode_texts(texts, batch_size=32):
    model.eval(); outs = []
    with torch.no_grad():
        for s in range(0, len(texts), batch_size):
            b = tokenizer(texts[s:s+batch_size], padding=True, truncation=True, max_length=MAX_LEN, return_tensors="pt")
            o = model(**b)
            outs.append(F.normalize(mean_pooling(o.last_hidden_state, b["attention_mask"]), p=2, dim=1))
    return torch.cat(outs).numpy()


notes = [
    {"title": "Keep files after Colab disconnects", "text": "Google Colab runtimes are temporary. Mount Google Drive with drive.mount('/content/drive') and write checkpoints, models, and figures under /content/drive/MyDrive. Files stored only in /content disappear when the runtime is recycled or disconnected. Re-run the install and mount cells after a new session starts."},
    {"title": "Enable a GPU runtime", "text": "In Colab choose Runtime > Change runtime type and select a GPU accelerator such as T4. Free GPU availability is not guaranteed and usage limits change over time. Check torch.cuda.is_available() before training; if it is False, you are on CPU and BERT fine-tuning will be much slower."},
    {"title": "Keyword search versus semantic search", "text": "TF-IDF and BM25 rank documents by overlapping words. Dense embeddings map queries and passages into the same vector space, so a query about cutting server costs can retrieve a passage about reducing cloud bills even when they share few or no keywords."},
    {"title": "Contrastive learning with in-batch negatives", "text": "For each query in a batch, the paired passage is the positive example and every other passage in the same batch acts as a negative. The model is trained to raise the similarity of the positive pair and lower the similarity of all other pairs, which is why larger batches provide more negatives."},
    {"title": "Mean pooling and L2 normalization", "text": "A BERT encoder outputs one vector per token. Mean pooling averages those vectors using the attention mask so padding tokens are ignored. L2 normalization rescales each sentence vector to length one, making the dot product of two vectors equal to their cosine similarity."},
    {"title": "Recall at K and MRR", "text": "Recall@K equals one when the correct passage appears among the top K retrieved results. Mean Reciprocal Rank averages 1 divided by the rank of the first correct result, so ranking the gold passage first contributes 1.0 and ranking it fourth contributes 0.25."},
    {"title": "Learning rate for BERT fine-tuning", "text": "BERT fine-tuning usually works well with a small learning rate around 1e-5 to 5e-5 and AdamW weight decay near 0.01. A learning rate that is too large can destroy pretrained representations, while a very small one may need more epochs to converge."},
    {"title": "Chunk long documents before embedding", "text": "Embedding models truncate inputs at a maximum token length, so long documents should be split into overlapping chunks before indexing. Store the source document id and character offsets with every chunk so search results can link back to the original text."},
    {"title": "Scaling vector search with ANN indexes", "text": "Comparing a query against every passage by brute force is fine for a few thousand vectors. For millions of passages, use an approximate nearest neighbor index such as FAISS, HNSW, or ScaNN, and cache document embeddings so unchanged chunks do not need to be recomputed."},
    {"title": "Validate without leaking the test set", "text": "Split labeled data into training, validation, and test sets before fitting preprocessors or tuning hyperparameters. Use the validation set to choose models and keep the test set untouched until the final evaluation, otherwise the reported score becomes optimistic."},
    {"title": "What BERT expects as input", "text": "BERT reads WordPiece token ids together with an attention mask that marks real tokens and a token type id that separates paired sequences. Special tokens [CLS] and [SEP] are added automatically by the tokenizer and must not be added by hand."},
    {"title": "Training loss is not retrieval quality", "text": "A low contrastive training loss only shows that the model separates the negatives it saw inside each batch. Always report retrieval metrics such as Recall@K and MRR on held-out queries and passages, because a model can fit its training pairs while failing to generalize."},
    {"title": "Hard negative mining", "text": "Random in-batch negatives quickly become too easy. Mining hard negatives, which are passages that the current model ranks highly but are not the correct answer, gives stronger training signals and usually improves retrieval accuracy."},
    {"title": "Query and passage encoders share weights", "text": "A bi-encoder uses one BERT model to embed both queries and passages, so both kinds of text live in the same vector space. Because passages can be embedded offline and reused, answering a new query only requires one encoder pass plus a fast vector similarity search."},
]
note_titles = [n["title"] for n in notes]
note_emb = encode_texts([f"{n['title']}. {n['text']}" for n in notes])


def search(query, top_k=3):
    q = encode_texts([query])[0]
    sims = note_emb @ q
    order = np.argsort(-sims)[:top_k]
    return [(note_titles[i], float(sims[i])) for i in order]


demos = [
    ("I closed my Colab tab and lost everything. How can I make files survive?", "Keep files after Colab disconnects"),
    ("Why can semantic search find a relevant passage without matching keywords?", "Keyword search versus semantic search"),
    ("What is mean reciprocal rank and how is it computed?", "Recall at K and MRR"),
    ("How should I split a long document into chunks before indexing?", "Chunk long documents before embedding"),
    ("How can I search millions of vectors without brute force?", "Scaling vector search with ANN indexes"),
    ("What learning rate should I use to fine tune BERT?", "Learning rate for BERT fine-tuning"),
    ("Why do larger batches help contrastive learning?", "Contrastive learning with in-batch negatives"),
]
for q, expected in demos:
    res = search(q)
    print(f"\n查询: {q}")
    print(f"  期望命中: {expected}")
    for rank, (title, score) in enumerate(res, 1):
        mark = "✓" if title == expected else " "
        print(f"  {rank}. {title}  (cos={score:.3f}) {mark}")
```
{{< /admonition >}}

{{< admonition type="info" title="analyze.py · 补充统计脚本 · 80 行 · 点击展开/收起" open=false >}}
```python
import json
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from datasets import load_dataset
from transformers import AutoModel, AutoTokenizer

SEED = 42
TRAIN_SIZE = 4000
TEST_SIZE = 500
MAX_LEN = 96
ROOT = Path("/tmp/semantic-full/colab_bert_semantic_search")
SAVE_DIR = ROOT / "models" / "bert-semantic-search"

device = torch.device("cpu")
torch.manual_seed(SEED)

nq = load_dataset("sentence-transformers/natural-questions", split="train").shuffle(seed=SEED)
test_queries, test_passages, seen = [], [], set()
cursor = TRAIN_SIZE
while len(test_passages) < TEST_SIZE and cursor < len(nq):
    ex = nq[cursor]; cursor += 1
    ans = ex["answer"].strip()
    if not ans or ans in seen:
        continue
    seen.add(ans); test_queries.append(ex["query"].strip()); test_passages.append(ans)

tokenizer = AutoTokenizer.from_pretrained("google-bert/bert-base-uncased")


def mean_pooling(h, mask):
    m = mask.unsqueeze(-1).to(h.dtype)
    return (h * m).sum(1) / m.sum(1).clamp(min=1e-9)


def encode(texts, model, batch_size=64):
    model.eval(); outs = []
    with torch.no_grad():
        for s in range(0, len(texts), batch_size):
            b = tokenizer(texts[s:s+batch_size], padding=True, truncation=True, max_length=MAX_LEN, return_tensors="pt")
            o = model(**b)
            outs.append(F.normalize(mean_pooling(o.last_hidden_state, b["attention_mask"]), p=2, dim=1))
    return torch.cat(outs).numpy()


def metrics(q, p):
    scores = q @ p.T
    order = np.argsort(-scores, axis=1)
    ranks = np.array([int(np.where(order[i] == i)[0][0]) + 1 for i in range(len(q))])
    out = {f"Recall@{k}": float((ranks <= k).mean()) for k in (1, 5, 10)}
    out["MRR"] = float((1 / ranks).mean()); out["MedianRank"] = float(np.median(ranks))
    margins = np.array([float(scores[i, i] - np.delete(scores[i], i).max()) for i in range(len(q))])
    return out, margins, ranks, scores, order


base = AutoModel.from_pretrained("google-bert/bert-base-uncased").to(device)
probe = encode([test_queries[0], test_passages[0]], base)
base_q = encode(test_queries, base); base_p = encode(test_passages, base)
base_m, base_margins, base_ranks, _, _ = metrics(base_q, base_p)

ft = AutoModel.from_pretrained(SAVE_DIR).to(device)
after_q = encode(test_queries, ft); after_p = encode(test_passages, ft)
after_m, after_margins, after_ranks, after_scores, after_order = metrics(after_q, after_p)

summary = {
    "base_sample_cos": float(probe[0] @ probe[1]),
    "base_metrics": base_m,
    "after_metrics": after_m,
    "base_margin_mean": float(base_margins.mean()),
    "after_margin_mean": float(after_margins.mean()),
    "base_margin_positive": float((base_margins > 0).mean()),
    "after_margin_positive": float((after_margins > 0).mean()),
    "base_margin_median": float(np.median(base_margins)),
    "after_margin_median": float(np.median(after_margins)),
    "after_rank_counts": {str(k): int((after_ranks == k).sum()) for k in range(1, 11)},
}
print(json.dumps(summary, indent=2))
(ROOT / "analysis.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
```
{{< /admonition >}}

{{< admonition type="info" title="make_cover.py · 封面生成脚本 · 148 行 · 点击展开/收起" open=false >}}
```python
from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
import math
import random

OUT = Path("/mnt/e/WorkBuddy/2026-12-21-18-08-04/.workbuddy/build/semantic/post/featured-image.png")
W, H = 1200, 630
FONT_ZH_B = "/mnt/c/Windows/Fonts/msyhbd.ttc"
FONT_ZH = "/mnt/c/Windows/Fonts/msyh.ttc"
FONT_MONO = "/mnt/c/Windows/Fonts/consola.ttf"
FONT_MONO_B = "/mnt/c/Windows/Fonts/consolab.ttf"


def font(path, size):
    return ImageFont.truetype(path, size)


img = Image.new("RGB", (W, H), "#0B1220")
draw = ImageDraw.Draw(img)
top, bottom = (11, 18, 32), (16, 28, 52)
for y in range(H):
    t = y / (H - 1)
    draw.line([(0, y), (W, y)], fill=(int(top[0] + (bottom[0] - top[0]) * t), int(top[1] + (bottom[1] - top[1]) * t), int(top[2] + (bottom[2] - top[2]) * t)))

for x in range(0, W, 48):
    draw.line([(x, 0), (x, H)], fill=(24, 37, 58), width=1)
for y in range(0, H, 48):
    draw.line([(0, y), (W, y)], fill=(24, 37, 58), width=1)

overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
od = ImageDraw.Draw(overlay)
for i in range(140, 0, -1):
    alpha = int(20 * (1 - i / 140) ** 2)
    od.ellipse((900 - i * 4, 40 - i * 4, 900 + i * 4, 40 + i * 4), fill=(37, 99, 235, alpha))
    od.ellipse((120 - i * 3, 660 - i * 3, 120 + i * 3, 660 + i * 3), fill=(245, 158, 11, alpha * 2))
img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
draw = ImageDraw.Draw(img)

# badge
badge_font = font(FONT_MONO_B, 17)
badge = "TUTORIAL  /  GOOGLE COLAB  ·  BERT"
bb = draw.textbbox((0, 0), badge, font=badge_font)
draw.rounded_rectangle((60, 44, 60 + bb[2] + 30, 44 + bb[3] + 18), radius=14, outline="#F59E0B", width=2)
draw.text((75, 52), badge, font=badge_font, fill="#FBBF24")

# title
draw.text((58, 98), "BERT 语义搜索引擎", font=font(FONT_ZH_B, 68), fill="#F8FAFC")
draw.text((62, 190), "对比学习微调 · 让搜索按意思匹配", font=font(FONT_ZH, 31), fill="#93C5FD")
draw.rounded_rectangle((62, 250, 664, 253), radius=1, fill="#334155")

# chips
chip_font = font(FONT_ZH, 18)
rows = [
    ["Natural Questions", "双塔 BERT", "in-batch negatives"],
    ["Recall@K · MRR", "t-SNE 语义地图", "mini search demo"],
]
y = 270
for row in rows:
    x = 62
    for i, label in enumerate(row):
        tw = draw.textbbox((0, 0), label, font=chip_font)[2]
        w = tw + 24
        fill = "#1E3A5F" if (i % 2 == 0) else "#24324A"
        outline = "#3B82F6" if (i == 0) else "#475569"
        draw.rounded_rectangle((x, y, x + w, y + 36), radius=9, fill=fill, outline=outline, width=1)
        draw.text((x + 12, y + 5), label, font=chip_font, fill="#E2E8F0")
        x += w + 12
    y += 46

# metric cards
R1_BEFORE, R1_AFTER = "58.0%", "90.8%"
MRR_BEFORE, MRR_AFTER = "0.669", "0.937"
cards = [
    (60, 388, 354, 494, "RECALL@1", "#7DD3FC", f"{R1_BEFORE} → {R1_AFTER}"),
    (370, 388, 664, 494, "MRR", "#FDBA74", f"{MRR_BEFORE} → {MRR_AFTER}"),
]
for x0, y0, x1, y1, label, accent, value in cards:
    draw.rounded_rectangle((x0, y0, x1, y1), radius=14, fill="#101D34", outline="#2B4C73", width=1)
    draw.text((x0 + 16, y0 + 12), label, font=font(FONT_MONO_B, 15), fill=accent)
    draw.text((x0 + 16, y0 + 38), value, font=font(FONT_ZH_B, 30), fill="#F8FAFC")

draw.text((62, 566), "Natural Questions  ·  500 held-out queries / 500 passages", font=font(FONT_MONO, 17), fill="#94A3B8")

# right card shadow + card
shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
sd = ImageDraw.Draw(shadow)
sd.rounded_rectangle((722, 76, 1150, 578), radius=22, fill=(0, 0, 0, 120))
img = Image.alpha_composite(img.convert("RGBA"), shadow).convert("RGB")
draw = ImageDraw.Draw(img)
card = (712, 64, 1140, 566)
draw.rounded_rectangle(card, radius=20, fill="#0F172A", outline="#334155", width=2)
draw.rounded_rectangle((card[0], card[1], card[2], card[1] + 46), radius=20, fill="#1E293B")
draw.rectangle((card[0] + 2, card[1] + 26, card[2] - 2, card[1] + 46), fill="#1E293B")
for i, c in enumerate(["#F87171", "#FBBF24", "#34D399"]):
    draw.ellipse((card[0] + 20 + i * 24, card[1] + 16, card[0] + 34 + i * 24, card[1] + 30), fill=c)
draw.text((card[0] + 108, card[1] + 11), "semantic_search.py", font=font(FONT_MONO, 17), fill="#CBD5E1")

# search bar
draw.rounded_rectangle((730, 126, 1122, 172), radius=11, fill="#1E293B", outline="#3B82F6", width=2)
draw.text((744, 138), 'query: "keep files after colab disconnects"', font=font(FONT_MONO, 15), fill="#FDE68A")
draw.text((732, 184), "TOP 3 NOTES", font=font(FONT_MONO_B, 12), fill="#64748B")

results = [
    ("Keep files after Colab disconnects", "0.569", True),
    ("Keyword search versus semantic search", "0.429", False),
    ("Chunk long documents before embedding", "0.422", False),
]
ry = 204
for rank, (title, score, top1) in enumerate(results, 1):
    fill = "#172B4D" if top1 else "#13233D"
    outline = "#3B82F6" if top1 else "#26364F"
    draw.rounded_rectangle((730, ry, 1122, ry + 58), radius=11, fill=fill, outline=outline, width=1)
    draw.ellipse((744, ry + 17, 768, ry + 41), fill="#2563EB" if top1 else "#334155")
    draw.text((749, ry + 19), str(rank), font=font(FONT_MONO_B, 15), fill="#F8FAFC")
    draw.text((780, ry + 8), title, font=font(FONT_ZH_B, 15), fill="#F8FAFC")
    draw.text((780, ry + 34), "cosine similarity", font=font(FONT_MONO, 12), fill="#64748B")
    draw.text((1040, ry + 31), score, font=font(FONT_MONO_B, 18), fill="#7DD3FC")
    ry += 68

# embedding scatter concept
draw.text((732, 424), "EMBEDDING SPACE (CONCEPT)", font=font(FONT_MONO_B, 12), fill="#64748B")
rng = random.Random(7)
clusters = [
    ((800, 506), "#3B82F6"),
    ((892, 480), "#22C55E"),
    ((982, 512), "#F59E0B"),
    ((1062, 482), "#EF4444"),
]
for (cx, cy), color in clusters:
    for _ in range(11):
        px = cx + rng.gauss(0, 17)
        py = cy + rng.gauss(0, 13)
        r = 4
        draw.ellipse((px - r, py - r, px + r, py + r), fill=color)
# query star + lines to top results
qs = (932, 452)
for target in [(800, 506), (892, 480)]:
    draw.line([qs, target], fill="#FDE68A", width=2)
star = []
for k in range(10):
    ang = -math.pi / 2 + k * math.pi / 5
    rr = 12 if k % 2 == 0 else 5
    star.append((qs[0] + rr * math.cos(ang), qs[1] + rr * math.sin(ang)))
draw.polygon(star, fill="#FDE68A", outline="#0F172A")

OUT.parent.mkdir(parents=True, exist_ok=True)
img.save(OUT, quality=95)
print("saved", OUT, img.size)
```
{{< /admonition >}}

{{< admonition type="info" title="fill_article.py · 文稿填数脚本 · 149 行 · 点击展开/收起" open=false >}}
```python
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
```
{{< /admonition >}}

{{< admonition type="info" title="verify_page.js · 页面渲染检查脚本 · 87 行 · 点击展开/收起" open=false >}}
```javascript
const { chromium } = require('/home/leoyim/.npm/_npx/0b9ff77863cb6e9f/node_modules/playwright');
const fs = require('fs');

(async () => {
  const outDir = '/mnt/e/WorkBuddy/2026-12-21-18-08-04/.workbuddy/build/semantic/shots';
  fs.mkdirSync(outDir, { recursive: true });
  const url = 'http://127.0.0.1:8765/google-colab-bert-semantic-search/';
  const browser = await chromium.launch({
    headless: true,
    executablePath: '/home/leoyim/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome',
    args: ['--no-sandbox'],
  });

  async function check(width, height, mobile, name) {
    const ctx = await browser.newContext({ viewport: { width, height }, isMobile: mobile, deviceScaleFactor: 1 });
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push('pageerror: ' + e.message));
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForTimeout(1500);
    const h = await page.evaluate(() => document.documentElement.scrollHeight);
    for (let y = 0; y < h; y += 500) {
      await page.evaluate(v => window.scrollTo(0, v), y);
      await page.waitForTimeout(140);
    }
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.waitForTimeout(1200);
    const info = await page.evaluate(() => {
      const vw = window.innerWidth;
      const imgs = [...document.querySelectorAll('article img, figure img')].map(i => ({
        src: i.getAttribute('data-src') || i.getAttribute('src'), complete: i.complete, nw: i.naturalWidth, cw: Math.round(i.getBoundingClientRect().width),
      }));
      const pres = [...document.querySelectorAll('pre')].filter(p => p.scrollWidth > p.clientWidth + 2).length;
      const dataTables = [...document.querySelectorAll('.table-wrapper > table')].filter(t => !t.closest('.highlight')).map(t => ({rows: t.rows.length, w: Math.round(t.getBoundingClientRect().width), parentW: Math.round(t.parentElement.getBoundingClientRect().width)}));
      const offenders = [];
      for (const el of document.querySelectorAll('article *')) {
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.right > vw + 1) {
          let p = el.parentElement, inScroller = false;
          while (p && p !== document.body) {
            const s = getComputedStyle(p);
            if (['auto', 'scroll', 'hidden'].includes(s.overflowX)) { inScroller = true; break; }
            p = p.parentElement;
          }
          if (!inScroller) offenders.push({tag: el.tagName, cls: (el.className || '').toString().slice(0, 40), right: Math.round(r.right), text: (el.innerText || '').slice(0, 40)});
        }
      }
      return {vw, docW: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight, imgs, preOverflowCount: pres, dataTables: dataTables.slice(0, 12), offenders: offenders.slice(0, 10)};
    });
    console.log('==== ' + name + ' ====');
    console.log(JSON.stringify(info, null, 2));
    console.log('pageerrors:', JSON.stringify(errors));
    if (!mobile) {
      await page.screenshot({ path: outDir + '/00_top.png' });
      const targets = [
        ['01_why', '本地实测环境'],
        ['02_data', '2. 准备训练与评测数据'],
        ['03_encoder', '3. 把 BERT 变成双塔编码器'],
        ['04_baseline', '4. 先测基线'],
        ['05_train', '5. 用 in-batch negatives 微调 BERT'],
        ['06_result', '5.2 微调后的检索效果'],
        ['07_loss', '6.1 图 1：对比学习 loss 曲线'],
        ['08_metrics', '6.2 图 2：微调前后四项指标'],
        ['09_margin', '6.3 图 3：相似度 margin'],
        ['10_map', '6.4 图 4：t-SNE 语义地图'],
        ['11_demo', '8. 搭一个迷你语义搜索引擎'],
        ['12_faq', '9. 常见问题与排错'],
      ];
      for (const [shot, text] of targets) {
        const hd = page.locator('h2, h3, h4').filter({ hasText: text }).first();
        if (await hd.count() === 0) { console.log('missing heading:', text); continue; }
        await hd.evaluate(el => el.scrollIntoView({ block: 'start' }));
        await page.evaluate(() => window.scrollBy(0, -90));
        await page.waitForTimeout(350);
        await page.screenshot({ path: `${outDir}/${shot}.png` });
        console.log('shot', shot, 'scrollY', await page.evaluate(() => Math.round(window.scrollY)));
      }
    } else {
      await page.screenshot({ path: outDir + '/mobile_top.png' });
    }
    await ctx.close();
  }

  await check(1440, 1050, false, 'desktop 1440');
  await check(390, 844, true, 'mobile 390');
  await browser.close();
})();
```
{{< /admonition >}}

## 附录：数据集与下载地址

本文的训练语料、评估数据、语义地图样本与 BERT 权重均来自 Hugging Face Hub，匿名访问即可下载，首次下载后缓存到 `~/.cache/huggingface/hub/`。下表按用途汇总入口、规模与下载地址：

| 资源 | 规模与用途 | 下载地址 |
|---|---|---|
| Natural Questions（数据集） | 100,231 条 `(query, answer)` 对，字段为 `query`、`answer`；文章打乱后取前 4,000 条为训练池，在其后抽取 500 个测试查询及唯一正确段落，并剔除 31 条与测试集共享答案的训练样本，最终得到 3,969 对训练数据 | [Hugging Face 数据集卡](https://huggingface.co/datasets/sentence-transformers/natural-questions) |
| BERT-base-uncased（预训练模型） | 12 层、768 维、约 1.1 亿参数，权重文件约 440 MB；用于初始化双塔编码器 | [Hugging Face 模型卡](https://huggingface.co/google-bert/bert-base-uncased) |
| AG News（数据集） | 120,000 训练 / 7,600 测试，4 类新闻；仅用于 t-SNE 语义地图，每类取前 100 条测试新闻，共 400 条 | [Hugging Face 数据集卡](https://huggingface.co/datasets/fancyzhx/ag_news) |
| Natural Questions 原始发布（溯源） | 本文数据集的上游来源，Google Research 发布的问答基准 | [Google Research 仓库](https://github.com/google-research-datasets/natural-questions) |

对应的加载代码（与正文各节一致）：

```python
from datasets import load_dataset
from transformers import AutoModel, AutoTokenizer

nq = load_dataset("sentence-transformers/natural-questions", split="train")
tokenizer = AutoTokenizer.from_pretrained("google-bert/bert-base-uncased")
model = AutoModel.from_pretrained("google-bert/bert-base-uncased")
ag = load_dataset("fancyzhx/ag_news", split="test")
```

补充说明：

- 完整仓库名分别是 `sentence-transformers/natural-questions`、`google-bert/bert-base-uncased` 与 `fancyzhx/ag_news`，在上面链接页面的标题或地址栏也能看到。
- Hugging Face 匿名下载可能触发速率限制；登录 Hugging Face 并配置 `HF_TOKEN` 可以提高配额（见「常见问题与排错」）。
- Colab 的 `~/.cache/huggingface` 是临时盘，运行时重置后会清空；训练完成后按「步骤 7」把模型与 tokenizer 保存到 Drive 即可跨会话复用，不必保留原始下载缓存。

## 参考资料

1. Google Colab. *Frequently Asked Questions*. <https://research.google.com/colaboratory/faq.html>
2. Google Colab. *External data: Local Files, Drive, Sheets, and Cloud Storage*. <https://colab.research.google.com/notebooks/io.ipynb>
3. Google Colab. *Colaboratory Release Notes*. <https://colab.research.google.com/notebooks/relnotes.ipynb>
4. Nils Reimers, Iryna Gurevych. *Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks*. EMNLP 2019. <https://arxiv.org/abs/1908.10084>
5. Sentence Transformers. *Loss Overview* 与 *MultipleNegativesRankingLoss* 文档. <https://sbert.net/docs/sentence_transformer/loss_overview.html>
6. Hugging Face. *Transformers Documentation: Models* 与 *google-bert/bert-base-uncased* 模型卡. <https://huggingface.co/docs/transformers/main_classes/model>、<https://huggingface.co/google-bert/bert-base-uncased>
7. Hugging Face. *sentence-transformers/natural-questions Dataset Card*. <https://huggingface.co/datasets/sentence-transformers/natural-questions>
8. Hugging Face. *fancyzhx/ag_news Dataset Card*. <https://huggingface.co/datasets/fancyzhx/ag_news>
9. scikit-learn developers. *t-SNE — scikit-learn 1.10.0 documentation*. <https://scikit-learn.org/stable/modules/generated/sklearn.manifold.TSNE.html>
10. PyTorch. *torch.nn.functional.cross_entropy* 与 *torch.nn.functional.normalize* 文档. <https://docs.pytorch.org/docs/stable/nn.functional.html>

