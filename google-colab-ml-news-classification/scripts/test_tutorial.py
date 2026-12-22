from pathlib import Path
import json
import random
import re
import sys
import time

import joblib
import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

# Colab 专有模块只在云端存在：本地 Python 执行时自动走 else 分支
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
    # 首次运行会弹出 Google 授权；勾选允许后才能在 /content/drive 下读写
    drive.mount("/content/drive")
    WORK_DIR = Path("/content/drive/MyDrive/colab_ml_tutorial")
else:
    WORK_DIR = Path("./colab_ml_tutorial")

FIG_DIR = WORK_DIR / "figures"
MODEL_DIR = WORK_DIR / "models"
for folder in (WORK_DIR, FIG_DIR, MODEL_DIR):
    folder.mkdir(parents=True, exist_ok=True)

RANDOM_STATE = 42
random.seed(RANDOM_STATE)
np.random.seed(RANDOM_STATE)
sns.set_theme(style="whitegrid", context="notebook")
plt.rcParams["figure.dpi"] = 110
pd.set_option("display.max_colwidth", 120)

print("运行环境:", "Google Colab" if IN_COLAB else "本地 Python")
print("输出目录:", WORK_DIR.resolve())

import datasets
import kagglehub
import sklearn

print("Python:", sys.version.split()[0])
print("numpy:", np.__version__, "| pandas:", pd.__version__, "| scikit-learn:", sklearn.__version__)
print("matplotlib:", matplotlib.__version__, "| seaborn:", sns.__version__)
print("datasets:", datasets.__version__, "| kagglehub:", kagglehub.__version__)

# %% [section 2.2] sklearn toy dataset
from sklearn.datasets import load_digits

digits = load_digits()
print("\nload_digits 特征矩阵:", digits.data.shape)   # (1797, 64)
print("标签:", digits.target.shape, "| 类别:", np.unique(digits.target).tolist())
print("像素取值范围:", int(digits.data.min()), "~", int(digits.data.max()))
print(digits.images[0].astype(int))

# %% [section 2.3] 20 Newsgroups
from sklearn.datasets import fetch_20newsgroups

t0 = time.time()
# remove 去掉邮件头、签名和引用，避免模型靠元数据“作弊”；官方文档说明这些启发式规则并非 100% 精确
train_raw = fetch_20newsgroups(
    subset="train", remove=("headers", "footers", "quotes"),
    shuffle=True, random_state=RANDOM_STATE,
)
test_raw = fetch_20newsgroups(
    subset="test", remove=("headers", "footers", "quotes"),
    shuffle=True, random_state=RANDOM_STATE,
)
LABEL_NAMES = train_raw.target_names

print(f"\n加载耗时 {time.time() - t0:.1f}s | 训练集 {len(train_raw.data)} 条 | 测试集 {len(test_raw.data)} 条 | 类别 {len(LABEL_NAMES)} 个")
for i in (0, 1):
    snippet = train_raw.data[i].replace("\n", " ")[:150]
    print(f"\n[{LABEL_NAMES[train_raw.target[i]]}] {snippet}...")

# %% [section 2.4] Kaggle via kagglehub
kaggle_dir = Path(kagglehub.dataset_download("amananandrai/ag-news-classification-dataset"))
print("\nKaggle 数据集缓存目录:", kaggle_dir)
print("目录内文件:", sorted(p.name for p in kaggle_dir.rglob("*") if p.is_file()))

kaggle_train_csv = next(kaggle_dir.rglob("train.csv"))
ag_kaggle = pd.read_csv(kaggle_train_csv)
print("AG News (Kaggle) 训练集形状:", ag_kaggle.shape)
print("列名:", ag_kaggle.columns.tolist())
print(ag_kaggle.head(3).to_string())

# %% [section 2.5] Hugging Face AG News
from datasets import load_dataset

# 只取 2000 条训练样本做快速练习；测试集 7600 条留作评估
hf_train = load_dataset("fancyzhx/ag_news", split="train[:2000]")
hf_test = load_dataset("fancyzhx/ag_news", split="test")
AG_LABEL_NAMES = hf_train.features["label"].names
print("\nHF train:", hf_train)
print("HF test:", hf_test)
print("标签映射:", AG_LABEL_NAMES)
print("第一条样本:", hf_train[0]["label"], AG_LABEL_NAMES[hf_train[0]["label"]], "|", hf_train[0]["text"][:100], "...")

# %% [section 3.1] audit and clean
train_df = pd.DataFrame({"text": list(train_raw.data), "label": np.asarray(train_raw.target)})
test_df = pd.DataFrame({"text": list(test_raw.data), "label": np.asarray(test_raw.target)})

def audit(df, name):
    text = df["text"]
    missing = int(text.isna().sum())
    empty = int((text.fillna("").astype(str).str.strip() == "").sum())
    print(f"{name}: {len(df)} 条 | 缺失 {missing} | 空白文本 {empty}")

audit(train_df, "训练集(原始)")
audit(test_df, "测试集(原始)")

def clean_frame(df):
    out = df.copy()
    out["text"] = out["text"].fillna("").astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
    before = len(out)
    out = out[out["text"] != ""].reset_index(drop=True)
    duplicate = int(out.duplicated(subset=["text", "label"]).sum())
    print(f"清洗：删除空白文本 {before - len(out)} 条，保留 {len(out)} 条，其中完全重复(文本+标签) {duplicate} 条")
    return out

train_df = clean_frame(train_df)
test_df = clean_frame(test_df)

# %% [section 3.2] split
from sklearn.model_selection import train_test_split

train_part, val_part = train_test_split(
    train_df, test_size=0.15, stratify=train_df["label"], random_state=RANDOM_STATE
)
train_part = train_part.reset_index(drop=True)
val_part = val_part.reset_index(drop=True)

print("\n训练子集:", len(train_part), "| 验证集:", len(val_part), "| 测试集:", len(test_df))
print("验证集类别数:", val_part["label"].nunique(), "/ 20")

# %% [section 3.3] tabular missing values + scaling
from sklearn.datasets import load_breast_cancer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

# 真实数据没有缺失值；为演示缺失值处理，随机把 10% 的单元格设为 NaN
cancer = load_breast_cancer(as_frame=True)
X_tab = cancer.data.copy()
y_tab = cancer.target.to_numpy()
rng = np.random.default_rng(RANDOM_STATE)
X_tab = X_tab.mask(rng.random(X_tab.shape) < 0.10)

X_tab_train, X_tab_test, y_tab_train, y_tab_test = train_test_split(
    X_tab, y_tab, test_size=0.2, stratify=y_tab, random_state=RANDOM_STATE
)

tabular_pipeline = Pipeline([
    ("imputer", SimpleImputer(strategy="median")),  # 只用训练集的中位数填补
    ("scaler", StandardScaler()),                   # 只用训练集的均值和标准差
    ("clf", LogisticRegression(max_iter=1000)),
])
tabular_pipeline.fit(X_tab_train, y_tab_train)
print("\n注入 10% 缺失值后，测试集准确率:", round(accuracy_score(y_tab_test, tabular_pipeline.predict(X_tab_test)), 3))

# %% [section 4.1] baseline
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import accuracy_score, f1_score

def build_pipeline(ngram_range=(1, 1), min_df=2, max_df=0.5):
    return Pipeline([
        ("tfidf", TfidfVectorizer(
            stop_words="english", ngram_range=ngram_range,
            min_df=min_df, max_df=max_df, sublinear_tf=True,
        )),
        ("clf", LogisticRegression(max_iter=1000)),
    ])

def score(model, df):
    pred = model.predict(df["text"])
    return {
        "accuracy": accuracy_score(df["label"], pred),
        "macro_f1": f1_score(df["label"], pred, average="macro"),
    }

baseline = build_pipeline()
t0 = time.time()
baseline.fit(train_part["text"], train_part["label"])
print(f"\n基线训练耗时 {time.time() - t0:.1f}s")
print("验证集 baseline:", {k: round(v, 4) for k, v in score(baseline, val_part).items()})

# %% [section 4.2] grid search
from sklearn.model_selection import GridSearchCV

param_grid = {
    "tfidf__ngram_range": [(1, 1), (1, 2)],
    "tfidf__min_df": [2, 5],
}
grid = GridSearchCV(
    estimator=build_pipeline(),
    param_grid=param_grid,
    scoring="f1_macro",   # 20 类等权看待，避免只看多数类
    cv=3,
    n_jobs=-1,
    verbose=1,
    return_train_score=True,
)
t0 = time.time()
grid.fit(train_part["text"], train_part["label"])
print(f"\n网格搜索耗时 {time.time() - t0:.1f}s")
print("最佳参数:", grid.best_params_)
print("交叉验证最佳 macro-F1:", round(grid.best_score_, 4))
print("对应验证集:", {k: round(v, 4) for k, v in score(grid.best_estimator_, val_part).items()})

cv_results = pd.DataFrame(grid.cv_results_)[
    ["param_tfidf__ngram_range", "param_tfidf__min_df", "mean_train_score", "mean_test_score", "std_test_score", "rank_test_score"]
].sort_values("rank_test_score")
cv_results.to_csv(WORK_DIR / "cv_results.csv", index=False)
print(cv_results.round(4).to_string(index=False))

# %% [section 4.3] final fit + test evaluation
best = grid.best_params_
final_model = build_pipeline(
    ngram_range=best["tfidf__ngram_range"],
    min_df=best["tfidf__min_df"],
)

# 只用“训练+验证”数据重新拟合最终模型；测试集此前从未参与任何选择
t0 = time.time()
final_model.fit(train_df["text"], train_df["label"])
print(f"\n最终模型拟合耗时 {time.time() - t0:.1f}s，训练样本 {len(train_df)} 条")

y_pred = final_model.predict(test_df["text"])
y_proba = final_model.predict_proba(test_df["text"])
final_scores = {
    "accuracy": accuracy_score(test_df["label"], y_pred),
    "macro_f1": f1_score(test_df["label"], y_pred, average="macro"),
    "weighted_f1": f1_score(test_df["label"], y_pred, average="weighted"),
}
print("测试集最终指标:", {k: round(v, 4) for k, v in final_scores.items()})

from sklearn.metrics import classification_report

report_text = classification_report(
    test_df["label"], y_pred, target_names=LABEL_NAMES, digits=3, zero_division=0
)
print(report_text)

from sklearn.metrics import precision_recall_fscore_support

precision, recall, f1, support = precision_recall_fscore_support(
    test_df["label"], y_pred, labels=np.arange(len(LABEL_NAMES)),
    average=None, zero_division=0  # 显式指定 average，避免 1.10+ 的默认值变更警告
)
report_df = pd.DataFrame({
    "class": LABEL_NAMES, "precision": precision, "recall": recall, "f1": f1, "support": support
}).sort_values("f1")

print("\nF1 最低的 5 个类别:")
display(report_df.head(5).round(3))
print("\nF1 最高的 5 个类别:")
display(report_df.tail(5).sort_values("f1", ascending=False).round(3))

from sklearn.metrics import confusion_matrix

cm_counts = confusion_matrix(test_df["label"], y_pred, labels=np.arange(len(LABEL_NAMES)))
cm_norm = cm_counts / cm_counts.sum(axis=1, keepdims=True)  # 每行除以该真实类别的样本数
pairs = []
for i in range(len(LABEL_NAMES)):
    for j in range(len(LABEL_NAMES)):
        if i != j and cm_counts[i, j] > 0:
            pairs.append((cm_norm[i, j], cm_counts[i, j], LABEL_NAMES[i], LABEL_NAMES[j]))
pairs.sort(reverse=True)
print("\n最容易被混淆的 8 对类别（真实 → 预测）:")
for rate, count, true_name, pred_name in pairs[:8]:
    print(f"{true_name:>28} → {pred_name:<28} {rate:6.1%} ({count} 条)")

wrong_idx = np.where(y_pred != test_df["label"].to_numpy())[0]
low_conf_wrong = wrong_idx[np.argsort(y_proba[wrong_idx].max(axis=1))[:3]]
print(f"\n测试集错分 {len(wrong_idx)} / {len(test_df)} 条；下面看 3 条模型最没把握的错例：")
for idx in low_conf_wrong:
    true_name = LABEL_NAMES[test_df["label"].iloc[idx]]
    pred_name = LABEL_NAMES[y_pred[idx]]
    print(f"\n真实: {true_name} | 预测: {pred_name} | 置信度: {y_proba[idx].max():.1%}")
    print(test_df["text"].iloc[idx][:280], "...")

# %% [section 5.1] class distribution
dist = pd.DataFrame({
    "Train": train_part["label"].value_counts().reindex(range(len(LABEL_NAMES)), fill_value=0),
    "Validation": val_part["label"].value_counts().reindex(range(len(LABEL_NAMES)), fill_value=0),
    "Test": test_df["label"].value_counts().reindex(range(len(LABEL_NAMES)), fill_value=0),
})
dist.index = LABEL_NAMES
dist = dist.sort_values("Train", ascending=True)

fig, ax = plt.subplots(figsize=(11, 7.5))
dist.plot.barh(ax=ax, color=["#4C72B0", "#DD8452", "#55A868"], width=0.78)
ax.set_title("Class distribution across the three splits", fontsize=13, pad=34)
ax.set_xlabel("Number of documents")
ax.set_ylabel("")
ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.01), ncol=3, frameon=False)
ax.grid(axis="x", linestyle="--", alpha=0.45)
ax.grid(axis="y", visible=False)
sns.despine(ax=ax)
fig.tight_layout()
fig.savefig(FIG_DIR / "01_class_distribution.png", dpi=160, bbox_inches="tight")
plt.show()
plt.close(fig)

# %% [section 5.2] confusion matrix
fig, ax = plt.subplots(figsize=(13.5, 11.5))
sns.heatmap(
    cm_norm, annot=True, fmt=".2f", cmap="Blues", vmin=0, vmax=1,
    xticklabels=LABEL_NAMES, yticklabels=LABEL_NAMES,
    annot_kws={"fontsize": 7}, linewidths=0.3, linecolor="white",
    cbar_kws={"label": "Row-normalized rate (recall by true class)", "shrink": 0.82},
    ax=ax,
)
ax.set_title("Confusion matrix on the 20-class test set (row-normalized)", fontsize=14, pad=14)
ax.set_xlabel("Predicted label", fontsize=11)
ax.set_ylabel("True label", fontsize=11)
ax.tick_params(axis="x", rotation=55, labelsize=8)
ax.tick_params(axis="y", rotation=0, labelsize=8)
fig.tight_layout()
fig.savefig(FIG_DIR / "02_confusion_matrix.png", dpi=180, bbox_inches="tight")
plt.show()
plt.close(fig)

# %% [section 5.3] per-class F1
from matplotlib.patches import Patch

f1_sorted = report_df.sort_values("f1", ascending=True)
macro_f1 = final_scores["macro_f1"]
colors = ["#C44E52" if v < macro_f1 else "#4C72B0" for v in f1_sorted["f1"]]

fig, ax = plt.subplots(figsize=(10.5, 7.5))
bars = ax.barh(f1_sorted["class"], f1_sorted["f1"], color=colors, height=0.72)
ax.axvline(macro_f1, color="#333333", linestyle="--", linewidth=1.4, label=f"Macro-F1 = {macro_f1:.3f}")
ax.set_xlim(0, 1.08)
ax.set_xticks(np.arange(0, 1.01, 0.2))
ax.set_title("Per-class F1 score on the test set (sorted)", fontsize=13, pad=12)
ax.set_xlabel("F1 score")
for bar, value in zip(bars, f1_sorted["f1"]):
    ax.text(value + 0.012, bar.get_y() + bar.get_height() / 2, f"{value:.2f}", va="center", fontsize=8.5)
handles, _ = ax.get_legend_handles_labels()
handles += [
    Patch(facecolor="#4C72B0", label="At / above macro-F1"),
    Patch(facecolor="#C44E52", label="Below macro-F1"),
]
ax.legend(handles=handles, loc="lower right", fontsize=8.5)
ax.grid(axis="x", linestyle="--", alpha=0.45)
ax.grid(axis="y", visible=False)
sns.despine(ax=ax)
fig.tight_layout()
fig.savefig(FIG_DIR / "03_per_class_f1.png", dpi=160, bbox_inches="tight")
plt.show()
plt.close(fig)

# %% [section 5.4] learning curve
from sklearn.model_selection import learning_curve

t0 = time.time()
train_sizes_abs, train_scores, val_scores = learning_curve(
    estimator=build_pipeline(ngram_range=best["tfidf__ngram_range"], min_df=best["tfidf__min_df"]),
    X=train_part["text"], y=train_part["label"],
    train_sizes=np.linspace(0.2, 1.0, 5),
    cv=3, scoring="f1_macro", n_jobs=-1,
)
print(f"\n学习曲线计算耗时 {time.time() - t0:.1f}s")
lc_df = pd.DataFrame({
    "train_size": train_sizes_abs,
    "train_mean": train_scores.mean(axis=1), "train_std": train_scores.std(axis=1),
    "val_mean": val_scores.mean(axis=1), "val_std": val_scores.std(axis=1),
})
display(lc_df.round(4))

fig, ax = plt.subplots(figsize=(9.5, 5.8))
ax.plot(lc_df["train_size"], lc_df["train_mean"], marker="o", linewidth=2, color="#4C72B0", label="Training score (macro-F1)")
ax.fill_between(lc_df["train_size"], lc_df["train_mean"] - lc_df["train_std"], lc_df["train_mean"] + lc_df["train_std"], color="#4C72B0", alpha=0.15)
ax.plot(lc_df["train_size"], lc_df["val_mean"], marker="s", linewidth=2, color="#DD8452", label="Validation score (macro-F1)")
ax.fill_between(lc_df["train_size"], lc_df["val_mean"] - lc_df["val_std"], lc_df["val_mean"] + lc_df["val_std"], color="#DD8452", alpha=0.18)
ax.set_title("Learning curve: macro-F1 vs. number of training documents", fontsize=13, pad=12)
ax.set_xlabel("Number of training documents")
ax.set_ylabel("Macro-F1")
y_min = min(lc_df["train_mean"].min(), lc_df["val_mean"].min())
ax.set_ylim(max(0.0, y_min - 0.08), 1.02)
ax.legend(loc="lower right")
ax.grid(linestyle="--", alpha=0.45)
sns.despine(ax=ax)
fig.tight_layout()
fig.savefig(FIG_DIR / "04_learning_curve.png", dpi=160, bbox_inches="tight")
plt.show()
plt.close(fig)

# %% [section 6] AG News transfer
ag_train_text = list(hf_train["text"])
ag_train_y = np.asarray(hf_train["label"])
ag_test_text = list(hf_test["text"])
ag_test_y = np.asarray(hf_test["label"])

ag_model = Pipeline([
    ("tfidf", TfidfVectorizer(stop_words="english", ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
    ("clf", LogisticRegression(max_iter=1000)),
])
ag_model.fit(ag_train_text, ag_train_y)
ag_pred = ag_model.predict(ag_test_text)
print("\nAG News（仅 2000 条训练）测试集 accuracy:", round(accuracy_score(ag_test_y, ag_pred), 4))
print("AG News 测试集 macro-F1:", round(f1_score(ag_test_y, ag_pred, average="macro"), 4))

for i in range(3):
    print(f"  真实={AG_LABEL_NAMES[ag_test_y[i]]} | 预测={AG_LABEL_NAMES[ag_pred[i]]}")

# %% [section 7] save artifacts
model_path = MODEL_DIR / "news_tfidf_logreg.joblib"
joblib.dump(final_model, model_path, compress=3)

metrics_payload = {
    "generated_at": pd.Timestamp.now(tz="Asia/Shanghai").isoformat(),
    "dataset": "20 Newsgroups (headers/footers/quotes removed)",
    "n_train": int(len(train_df)),
    "n_validation": int(len(val_part)),
    "n_test": int(len(test_df)),
    "best_params": {k: list(v) if isinstance(v, tuple) else v for k, v in best.items()},
    "validation_scores": {k: round(float(v), 6) for k, v in score(grid.best_estimator_, val_part).items()},
    "test_scores": {k: round(float(v), 6) for k, v in final_scores.items()},
    "top_confusions": [
        {"true": t, "pred": p, "row_rate": round(float(r), 6), "count": int(c)}
        for r, c, t, p in pairs[:8]
    ],
}
metrics_path = WORK_DIR / "metrics.json"
metrics_path.write_text(json.dumps(metrics_payload, ensure_ascii=False, indent=2), encoding="utf-8")
report_df.to_csv(WORK_DIR / "per_class_metrics.csv", index=False)

loaded_model = joblib.load(model_path)
assert np.array_equal(loaded_model.predict(test_df["text"].iloc[:50]), y_pred[:50])
print("\n已保存并在重新加载后校验通过：")
for path in sorted(WORK_DIR.rglob("*")):
    if path.is_file():
        print(f" - {path.relative_to(WORK_DIR)} ({path.stat().st_size / 1024:.1f} KB)")

new_texts = [
    "NASA launched a new space telescope to observe distant galaxies and study the early universe.",
    "The team won the championship after a dramatic overtime goal in the final game.",
    "The new graphics card supports hardware acceleration for OpenGL rendering and 3D games.",
    "The president signed a new law on taxes and government spending.",
]
new_proba = loaded_model.predict_proba(new_texts)
print()
for text, probs in zip(new_texts, new_proba):
    top3 = np.argsort(probs)[::-1][:3]
    labels = ", ".join(f"{LABEL_NAMES[i]} ({probs[i]:.1%})" for i in top3)
    print(f"{text[:64]}...\n  -> {labels}")

print("\nDONE")
