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
