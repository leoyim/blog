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
