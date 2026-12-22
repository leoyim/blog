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
