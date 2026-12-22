# Google Colab 机器学习入门：从零跑通新闻文本分类

<!--more-->

这篇教程面向**没有机器学习基础**、但会一点点 Python 的读者。我们不从公式推导开始，而是直接在 Google Colab 里完成一个完整项目：**给英文新闻帖子自动分类**。

最终成果不是“跑通一行 `import sklearn`”，而是一条能复现的链路：挂载 Google Drive → 安装依赖 → 从 sklearn、Kaggle、Hugging Face 加载数据 → 体检与清洗 → 划分训练/验证/测试集 → 训练 TF-IDF + 逻辑回归 → 在测试集上评估 → 画混淆矩阵、逐类 F1 和学习曲线 → 把模型与结果保存回 Drive。

- **主案例**：20 Newsgroups，20 个新闻组主题、18,846 篇英文帖子，来自 scikit-learn 公开数据集。
- **迁移练习**：AG News，4 类新闻，分别用 Kaggle 与 Hugging Face 两种渠道加载。
- **硬件要求**：不需要 GPU。免费 Colab 的 CPU 运行时足够，官方 FAQ 也说明免费版 GPU 资源受限且不保证可用。
- **实测环境**：WSL2 Ubuntu 24.04、Python 3.12.3、16 vCPU、7.4 GiB 内存、无 GPU。缓存命中后，核心训练/评估/画图约 3–4 分钟；Colab 分配的 CPU 与预装库版本不同，耗时会浮动。

## 本地实测环境

| 项目 | 实测值 |
|---|---|
| 时间 | 2026-12-21 |
| 环境 | WSL2 Ubuntu 24.04 · 16 vCPU · 7.4 GiB 内存 · 无 GPU |
| Python | 3.12.3 |
| 关键库 | scikit-learn 1.10.0 · pandas 3.1.2 · numpy 2.5.5 · matplotlib 3.11.2 · seaborn 0.13.2 · datasets 5.2.0 · kagglehub 1.0.3 · joblib 1.6.0 |

文中数字以本地实测为准；Colab 预装的库版本通常不同，出现 ±1 个百分点左右的差异属正常。

## 先看全貌：我们到底在做什么

机器学习分类任务可以拆成一句话：**从带答案的历史数据里找规律，再用规律给新数据贴标签。** 这里“历史数据”是 20 个新闻组的帖子，“答案”是帖子所属的新闻组，“规律”由 TF-IDF 向量化器加逻辑回归模型表示。

整条流水线如下：

```text
原始帖子
  │  fetch_20newsgroups(subset="train"/"test")
  ▼
体检与清洗：缺失值、空白文本、重复样本
  │
  ├── 训练集 85% ──► 网格搜索 / 交叉验证选超参数 ──► 最终模型（在 100% 训练集上重拟合）
  ├── 验证集 15% ──► 比较候选模型，不碰测试集
  └── 官方测试集 ──► 只在最后评估一次
                         │
                         ▼
       TF-IDF 向量化 ──► 逻辑回归 ──► 预测概率 ──► 指标 + 可视化 + 模型持久化
```

零基础先记住 7 个词就够了：

| 名词 | 在本文里的意思 |
|---|---|
| 样本（sample） | 一篇新闻帖子 |
| 特征（feature） | 帖子经过 TF-IDF 转换后的词权重向量 |
| 标签（label） | 帖子所属的 20 个新闻组之一，例如 `sci.space` |
| 训练集 | 用来拟合模型参数的数据；本文为 9,361 条训练子集 + 1,653 条验证集，最终重拟合用 11,014 条 |
| 验证集 | 用来比较超参数组合、选模型；不参与最终评分 |
| 测试集 | 模拟“未来新数据”，只评估一次；本文为 7,317 条 |
| 超参数 | 训练前要人设定的旋钮，例如 n-gram 范围、`min_df` |

## 1. 配置 Colab 环境

### 1.1 新建笔记本并选择 CPU 运行时

1. 打开 <https://colab.research.google.com/>，登录 Google 账号，点击“新建笔记本”（New notebook）。
2. 把标题改成 `colab_ml_tutorial`。笔记本默认保存在 Google Drive 的 `Colab Notebooks` 文件夹。
3. 菜单 **运行时 → 更改运行时类型**（Runtime → Change runtime type），硬件加速器选择 **CPU**，保存。
4. 本文全程不需要 GPU；选择 GPU 不仅用不上，还会更快消耗免费版的加速器配额。

### 1.2 安装额外依赖

在第一个代码单元粘贴并运行：

```python
# 在 Colab 中安装本文额外用到的库；Colab 已自带 numpy / pandas / scikit-learn / matplotlib / seaborn / joblib。
# 这里只补装 datasets（Hugging Face）和 kagglehub（Kaggle），版本下限保证 API 可用。
%pip install -q "scikit-learn>=1.4" "seaborn>=0.13" "datasets>=3.0" "kagglehub>=0.3"
```

说明：

- 用 `%pip` 而不是 `!pip`，它会把包装进当前 notebook 的 kernel 环境。
- 不要盲目加 `-U` 或写死精确版本：Colab 预装包与 CUDA 栈有配套关系，强制升级可能触发“需要重启运行时”的提示。上面的下限约束在已满足时不会改动预装版本。
- 如果 Colab 弹出 **Restart runtime**，点重启，然后从 1.3 继续按顺序运行。

### 1.3 挂载 Google Drive 并创建输出目录

Colab 运行时里的 `/content` 是临时磁盘：断开或回收后会清空。Google Drive 才是持久化存储。挂载后，Drive 的“我的云端硬盘”出现在 `/content/drive/MyDrive`。

```python
from pathlib import Path

# Colab 专有模块只在云端存在；本地 Python 执行时自动走 else 分支，便于离线复现
try:
    from google.colab import drive
    IN_COLAB = True
except ImportError:
    IN_COLAB = False

if IN_COLAB:
    # 首次运行会弹出 Google 授权；选择与当前 Colab 相同的账号并允许访问
    drive.mount("/content/drive")
    WORK_DIR = Path("/content/drive/MyDrive/colab_ml_tutorial")
else:
    WORK_DIR = Path("./colab_ml_tutorial")

FIG_DIR = WORK_DIR / "figures"
MODEL_DIR = WORK_DIR / "models"
for folder in (WORK_DIR, FIG_DIR, MODEL_DIR):
    folder.mkdir(parents=True, exist_ok=True)

print("运行环境:", "Google Colab" if IN_COLAB else "本地 Python")
print("输出目录:", WORK_DIR.resolve())
```

预期输出（Colab）：

```text
Mounted at /content/drive
运行环境: Google Colab
输出目录: /content/drive/MyDrive/colab_ml_tutorial
```

注意两点：

- 挂载 Drive 等于把整个 Drive 的读写权限交给这个 notebook 里的代码。不要运行来源不明的 notebook。
- 不要把成千上万个小文件堆在“我的云端硬盘”根目录。官方 FAQ 指出，单个文件夹超过约 10,000 项可能导致 `drive.mount()` 超时或读取时报 `Input/output error`；数据缓存放在临时盘 `/content`，最终产物写到 Drive 的子目录即可。

### 1.4 导入库、固定随机种子、核对版本

```python
import json
import random
import sys
import time

import joblib
import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

# Colab 里 IPython.display.display 会渲染成富表格；本地没有 IPython 时退化为 print
try:
    from IPython.display import display
except ImportError:
    display = print

RANDOM_STATE = 42
random.seed(RANDOM_STATE)
np.random.seed(RANDOM_STATE)
sns.set_theme(style="whitegrid", context="notebook")
plt.rcParams["figure.dpi"] = 110
pd.set_option("display.max_colwidth", 120)

# 这两个包由 1.2 的 %pip 安装；如果在 Colab 里报 ModuleNotFoundError，回到 1.2 重跑并重启运行时
import datasets
import kagglehub
import sklearn

print("Python:", sys.version.split()[0])
print("numpy:", np.__version__, "| pandas:", pd.__version__, "| scikit-learn:", sklearn.__version__)
print("matplotlib:", matplotlib.__version__, "| seaborn:", sns.__version__)
print("datasets:", datasets.__version__, "| kagglehub:", kagglehub.__version__)
```

`RANDOM_STATE = 42` 会贯穿数据打乱、数据划分和模型训练。固定它能让每次运行得到可对比的结果；并行计算或库版本差异仍可能带来小数点后的细微波动。

## 2. 获取并加载公开数据集

### 2.1 三种来源怎么选

| 来源 | 获取方式 | 认证 | 适合场景 |
|---|---|---|---|
| sklearn 自带 / 可下载 | `load_digits()`、`load_breast_cancer()` 本地自带；`fetch_20newsgroups()` 首次联网下载 | 不需要 | 教学、冒烟测试、快速验证流程 |
| Kaggle | `kagglehub.dataset_download("owner/dataset")`；首次联网，之后读缓存 | 公开且无需同意的数据集通常免认证；私有/需同意条款的数据集要 token | 表格、图像、竞赛类真实数据 |
| Hugging Face | `datasets.load_dataset("owner/name", split=...)`；首次联网，之后读缓存 | 公开数据集通常不需要；受限/私有需要 token | 文本、图像、音频，生态最全，适合换数据集练习 |

### 2.2 sklearn 自带小数据集：先认识数据长什么样

`load_digits` 是 sklearn 打包的 8×8 手写数字数据集，共 1,797 条、64 个像素特征、10 个类别，不联网也能用。它常被拿去和 MNIST 对比，但只是缩小版，不能代表真实 OCR 难度。

```python
from sklearn.datasets import load_digits

digits = load_digits()
print("load_digits 特征矩阵:", digits.data.shape)   # (1797, 64)
print("标签:", digits.target.shape, "| 类别:", np.unique(digits.target).tolist())
print("像素取值范围:", int(digits.data.min()), "~", int(digits.data.max()))

# 看一眼第一条样本：8×8 的灰度矩阵，数字 0 的像素强度
print(digits.images[0].astype(int))
```

输出：

```text
load_digits 特征矩阵: (1797, 64)
标签: (1797,) | 类别: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]
像素取值范围: 0 ~ 16
[[ 0  0  5 13  9  1  0  0]
 [ 0  0 13 15 10 15  5  0]
 [ 0  3 15  2  0 11  8  0]
 [ 0  4 12  0  0  8  8  0]
 [ 0  5  8  0  0  9  8  0]
 [ 0  4 11  0  1 12  7  0]
 [ 0  2 14  5 10 12  0  0]
 [ 0  0  6 13 10  0  0  0]]
```

### 2.3 主案例：加载 20 Newsgroups

20 Newsgroups 是 20 个新闻组主题的英文帖子集合，官方数据说明为 18,846 篇、20 个类别；官方划分是 11,314 条训练、7,532 条测试。`fetch_20newsgroups` 首次运行会下载约 14 MB 压缩包并缓存到 `~/scikit_learn_data`。

```python
from sklearn.datasets import fetch_20newsgroups

t0 = time.time()
# remove 去掉邮件头、签名和引用，避免模型靠元数据“作弊”；
# 官方文档同时说明：这些是启发式规则，并非 100% 精确，可能误删正文内容。
train_raw = fetch_20newsgroups(
    subset="train", remove=("headers", "footers", "quotes"),
    shuffle=True, random_state=RANDOM_STATE,
)
test_raw = fetch_20newsgroups(
    subset="test", remove=("headers", "footers", "quotes"),
    shuffle=True, random_state=RANDOM_STATE,
)
LABEL_NAMES = train_raw.target_names

print(f"加载耗时 {time.time() - t0:.1f}s | 训练集 {len(train_raw.data)} 条 | 测试集 {len(test_raw.data)} 条 | 类别 {len(LABEL_NAMES)} 个")
for i in (0, 1):
    snippet = train_raw.data[i].replace("\n", " ")[:150]
    print(f"\n[{LABEL_NAMES[train_raw.target[i]]}] {snippet}...")
```

首次运行预期输出（下载耗时取决于网络，本地首次 29.2 秒，缓存命中后 1.8 秒）：

```text
加载耗时 1.8s | 训练集 11314 条 | 测试集 7532 条 | 类别 20 个

[rec.autos] I was wondering if anyone out there could enlighten me on this car I saw the other day. It was a 2-door sports car, looked to be from the late 60s/ ea...

[comp.sys.mac.hardware] A fair number of brave souls who upgraded their SI clock oscillator have shared their experiences for this poll. Please send a brief message detailing...
```

三个关键点：

- `subset="train"` 与 `subset="test"` 是数据集自带的官方划分，先保留原样。
- `remove=("headers", "footers", "quotes")` 会尝试去掉邮件头、签名和引用。不去掉时，模型可能从发件人域名、签名里直接猜出类别；去掉后任务更难，但更接近“只看正文判断主题”。
- 这个 `remove` 规则会误删：正文几乎全是引用的帖子会被清成空字符串。这不是 bug，下一节的数据体检会处理。

### 2.4 Kaggle：用 kagglehub 下载 AG News

Kaggle 目前官方推荐两种编程接口：Python 库 **`kagglehub`** 与命令行 **`kaggle` CLI**。认证方式也比旧教程丰富：API token、交互式 `kaggle auth login`（OAuth），以及仍可使用的旧版 `~/.kaggle/kaggle.json`（官方标为 Legacy API Credentials）。

在 Colab 里最省事的做法：

1. 登录 Kaggle，打开 **Settings → API → Generate New Token**，复制生成的 API token；页面下方仍有 Legacy API Credentials 区域，可下载旧版 `kaggle.json`。
2. 在 Colab 左侧栏点击钥匙图标 **Secrets**，新建名称 `KAGGLE_API_TOKEN`，粘贴 token，打开 **Notebook access**。
3. `kagglehub` 会自动读取这个 Colab Secret；公开且无需同意条款的数据集甚至不需要认证。

下面下载的是 AG News 分类数据集的 Kaggle 版本：120,000 条训练、7,600 条测试，4 类新闻，压缩包约 11.4 MB。

```python
# 公开且无需同意条款的数据集可直接下载；私有/需同意条款的数据集需先配置 Colab Secret：KAGGLE_API_TOKEN
kaggle_dir = Path(kagglehub.dataset_download("amananandrai/ag-news-classification-dataset"))
print("Kaggle 数据集缓存目录:", kaggle_dir)
print("目录内文件:", sorted(p.name for p in kaggle_dir.rglob("*") if p.is_file()))

kaggle_train_csv = next(kaggle_dir.rglob("train.csv"))
ag_kaggle = pd.read_csv(kaggle_train_csv)
print("AG News (Kaggle) 训练集形状:", ag_kaggle.shape)
print("列名:", ag_kaggle.columns.tolist())
print(ag_kaggle.head(3).to_string())
```

输出（缓存目录带版本号，因机器而异）：

```text
Kaggle 数据集缓存目录: /home/leoyim/.cache/kagglehub/datasets/amananandrai/ag-news-classification-dataset/versions/2
目录内文件: ['test.csv', 'train.csv']
AG News (Kaggle) 训练集形状: (120000, 3)
列名: ['Class Index', 'Title', 'Description']
   Class Index                                                Title                                            Description
0            3    Wall St. Bears Claw Back Into the Black (Reuters)     Reuters - Short-sellers, Wall Street's dwindling\band ...
1            3  Carlyle Looks Toward Commercial Aerospace (Reuters)     Reuters - Private investment firm Carlyle Group,\which has ...
2            3        Oil and Economy Cloud Stocks' Outlook (Reuters)     Reuters - Soaring crude prices plus worries\about the economy ...
```

补充：

- Kaggle 的 `Class Index` 是 1–4，对应 World、Sports、Business、Sci/Tech。后面如果要用它训练，记得把标签减 1 或用映射表转成 0–3。
- 如果下载报 401/403：确认 Secret 名称是 `KAGGLE_API_TOKEN`、已开启 Notebook access；若数据集页面要求先接受条款，先去网页点同意，再重试。也可以在 Colab 单元里执行 `kagglehub.login()` 按提示粘贴 token，但不建议把 token 明文写进代码。
- 如果更习惯命令行：`pip install kaggle` 后，交互环境可用 `kaggle auth login`；自动化环境用环境变量 `KAGGLE_API_TOKEN`。旧教程的 `~/.kaggle/kaggle.json` 仍然可用，但已不是唯一方式。
- `kagglehub` 默认把文件缓存到 `~/.cache/kagglehub`，Colab 里属于临时盘，运行时回收后会重新下载。

### 2.5 Hugging Face：用 load_dataset 加载同一份 AG News

Hugging Face 上的 `fancyzhx/ag_news` 是 AG News 的 Parquet 版本，包含 `text` 与 `label` 两列，标签名为 `World`、`Sports`、`Business`、`Sci/Tech`。`datasets.load_dataset` 支持直接按 split 切片，例如 `train[:2000]` 只取前 2,000 条，适合快速练习。

```python
from datasets import load_dataset

# 只取 2000 条训练样本做快速练习；测试集 7600 条留作评估
hf_train = load_dataset("fancyzhx/ag_news", split="train[:2000]")
hf_test = load_dataset("fancyzhx/ag_news", split="test")
AG_LABEL_NAMES = hf_train.features["label"].names
print("HF train:", hf_train)
print("HF test:", hf_test)
print("标签映射:", AG_LABEL_NAMES)
print("第一条样本:", hf_train[0]["label"], AG_LABEL_NAMES[hf_train[0]["label"]], "|", hf_train[0]["text"][:100], "...")
```

输出：

```text
HF train: Dataset({
    features: ['text', 'label'],
    num_rows: 2000
})
HF test: Dataset({
    features: ['text', 'label'],
    num_rows: 7600
})
标签映射: ['World', 'Sports', 'Business', 'Sci/Tech']
第一条样本: 2 Business | Wall St. Bears Claw Back Into the Black (Reuters) Reuters - Short-sellers, Wall Street's dwindling\b ...
```

首次运行会出现 `Warning: You are sending unauthenticated requests to the HF Hub...`，这是未登录提示，不影响公开数据集下载；配置 `HF_TOKEN` 只是提高速率限制。数据集体积很大时，改用 `load_dataset("...", split="train", streaming=True)` 可以流式读取，不把整个数据集落盘，但返回的是可迭代数据集，不能直接用 `len()` 或随机索引。公开数据集第一次下载后会进入 `~/.cache/huggingface/datasets`，同样属于 Colab 临时盘。

## 3. 数据预处理

### 3.1 数据体检：缺失值、空白文本与重复样本

先把原始数据装进 DataFrame，检查三件事：文本缺失（`NaN`）、清洗后为空白、以及“文本 + 标签”完全相同的重复记录。

```python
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
    # fillna + astype(str) 兜住缺失值；正则把换行/制表符/连续空格压成单个空格，再去首尾空白
    out["text"] = out["text"].fillna("").astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
    before = len(out)
    out = out[out["text"] != ""].reset_index(drop=True)  # 丢掉空文本，标签同步删除
    duplicate = int(out.duplicated(subset=["text", "label"]).sum())
    print(f"清洗：删除空白文本 {before - len(out)} 条，保留 {len(out)} 条，其中完全重复(文本+标签) {duplicate} 条")
    return out

train_df = clean_frame(train_df)
test_df = clean_frame(test_df)
```

输出：

```text
训练集(原始): 11314 条 | 缺失 0 | 空白文本 300
测试集(原始): 7532 条 | 缺失 0 | 空白文本 215
清洗：删除空白文本 300 条，保留 11014 条，其中完全重复(文本+标签) 34 条
清洗：删除空白文本 215 条，保留 7317 条，其中完全重复(文本+标签) 16 条
```

这里有两个值得注意的结果：

- `fetch_20newsgroups` 本身不会返回 `None`，所以 `缺失 0`；但去掉引用后，训练集有 300 条、测试集有 215 条变成空字符串。空文本没有可学信息，直接删除并同步删除标签，是最稳妥的处理。
- 清洗后仍有 34 / 16 条完全重复的“文本 + 标签”（约占 0.2%–0.3%），本文保留它们以维持官方数据划分。真实业务里应在**划分数据集之前**去重，否则同一篇文档可能同时出现在训练和测试中，造成数据泄漏。

文本数据用“删除空文本”处理缺失；表格数据的数值缺失不能直接删，需要填补，见 3.4。

### 3.2 划分训练集、验证集与测试集

20 Newsgroups 已经给了官方训练/测试划分。我们**不碰测试集**，只从训练集里分层切出 15% 做验证集：

```python
from sklearn.model_selection import train_test_split

# stratify=label：保证训练子集和验证集里 20 个类别的比例与原始训练集一致
train_part, val_part = train_test_split(
    train_df, test_size=0.15, stratify=train_df["label"], random_state=RANDOM_STATE
)
train_part = train_part.reset_index(drop=True)
val_part = val_part.reset_index(drop=True)

print("训练子集:", len(train_part), "| 验证集:", len(val_part), "| 测试集:", len(test_df))
print("验证集类别数:", val_part["label"].nunique(), "/ 20")
```

输出：

```text
训练子集: 9361 | 验证集: 1653 | 测试集: 7317
验证集类别数: 20 / 20
```

三个集合的职责必须分清：

| 集合 | 数量 | 用途 | 能不能用来调参 |
|---|---|---|---|
| 训练子集 `train_part` | 9,361 | 拟合模型、交叉验证 | 可以 |
| 验证集 `val_part` | 1,653 | 比较候选超参数、观察是否过拟合 | 可以（有限度） |
| 测试集 `test_df` | 7,317 | 最终一次性评估泛化能力 | **不可以** |

如果反复根据测试集分数改模型，测试集就变成了验证集，最后报出的分数会偏乐观。

### 3.3 文本特征与“特征缩放”的关系

TF-IDF 把每篇文档变成一个稀疏向量：词在某篇文档中出现得越多、在整个语料中出现得越少，权重越高。`TfidfVectorizer` 默认 `norm="l2"`，会把**每个样本的向量缩放到单位长度**，所以它的输出已经做过行归一化。

这就是本文主流程不再套 `StandardScaler` 的原因：

- 文本特征稀疏且已经 L2 归一化，逻辑回归在正则化下能正常收敛；
- `StandardScaler` 默认要按列减均值，会把稀疏矩阵变成稠密矩阵，内存暴涨，而且没有必要；
- 真正需要逐特征缩放的是**表格数值特征**：年龄、收入、面积、像素值等量纲差异大的列。逻辑回归、SVM、KNN、神经网络、PCA 对尺度敏感；树模型通常不需要。

| 数据与模型 | 需要额外特征缩放吗 | 本文做法 |
|---|---|---|
| 文本 TF-IDF + 逻辑回归 | 不需要 `StandardScaler`；TF-IDF 自带 L2 归一化 | 放进 `Pipeline`，只在训练数据上 `fit` |
| 表格数值特征 + 逻辑回归 / SVM / KNN / 神经网络 | 需要 | `SimpleImputer` + `StandardScaler` |
| 表格数值特征 + 决策树 / 随机森林 / 梯度提升树 | 通常不需要 | 可省略缩放 |
| 含大量离群点的数值特征 | 需要稳健缩放 | `RobustScaler` |

不管哪类数据，铁律只有一条：**预处理器只在训练集上 `fit`，先划分再缩放。** 下面的代码用 `Pipeline` 自动保证这一点。

### 3.4 表格数据通用模板：缺失值填补与标准化

为了让你能把同样的预处理用到表格数据上，这里用 sklearn 自带的乳腺癌数据集做一个小实验：30 个数值特征、569 条样本、二分类。真实数据没有缺失值，代码随机把 10% 的单元格设为 `NaN` 来演示填补流程。

```python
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
X_tab = X_tab.mask(rng.random(X_tab.shape) < 0.10)   # 仅用于教学演示

X_tab_train, X_tab_test, y_tab_train, y_tab_test = train_test_split(
    X_tab, y_tab, test_size=0.2, stratify=y_tab, random_state=RANDOM_STATE
)

tabular_pipeline = Pipeline([
    ("imputer", SimpleImputer(strategy="median")),  # 用训练集每列的中位数填补缺失
    ("scaler", StandardScaler()),                   # 用训练集的均值和标准差做标准化
    ("clf", LogisticRegression(max_iter=1000)),
])
tabular_pipeline.fit(X_tab_train, y_tab_train)
print("注入 10% 缺失值后，测试集准确率:", round(accuracy_score(y_tab_test, tabular_pipeline.predict(X_tab_test)), 3))
```

输出：

```text
注入 10% 缺失值后，测试集准确率: 0.956
```

怎么选：

| 预处理 | 做法 | 适用情况 |
|---|---|---|
| `SimpleImputer(strategy="median")` | 用训练集每列中位数填补 | 数值列，有离群点或分布偏斜；本文模板 |
| `SimpleImputer(strategy="mean")` | 用训练集每列均值填补 | 数值列，近似正态、无明显离群点 |
| `SimpleImputer(strategy="most_frequent")` | 用众数填补 | 类别列或离散数值列；再配合 `OneHotEncoder` |
| `StandardScaler` | 变成均值 0、方差 1 | 通用默认，逻辑回归 / SVM / KNN / 神经网络 |
| `MinMaxScaler` | 线性压缩到 `[0, 1]` | 神经网络图像输入等；对离群点敏感 |
| `RobustScaler` | 用中位数和四分位距缩放 | 离群点很多时 |

如果表格里同时有数值列和类别列，用 `ColumnTransformer` 分别处理，再统一接模型；思路与这里的三步 `Pipeline` 相同。

## 4. 模型训练与评估的完整流程

### 4.1 建立基线模型

先用最朴素的配置跑一版：TF-IDF 只取单词（unigram）、`min_df=2`、`max_df=0.5`、`sublinear_tf=True`，分类器用逻辑回归。`Pipeline` 把向量化器和分类器串在一起，交叉验证时每个折都会重新拟合自己的向量化器，避免词表或 IDF 从验证折泄漏。

```python
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score

def build_pipeline(ngram_range=(1, 1), min_df=2, max_df=0.5):
    return Pipeline([
        ("tfidf", TfidfVectorizer(
            stop_words="english",      # 去掉英文停用词；官方文档也提示内置表有局限，所以后面还会靠 min_df/max_df 过滤
            ngram_range=ngram_range,   # (1,1) 只看单词；(1,2) 同时看单词和相邻两词
            min_df=min_df,             # 至少在 min_df 篇文档中出现过的词才保留
            max_df=max_df,             # 出现在超过一半文档里的词视为通用词丢弃
            sublinear_tf=True,         # 用 1+log(tf) 抑制高频词，避免长文档主导
        )),
        ("clf", LogisticRegression(max_iter=1000)),  # max_iter 提高上限，确保收敛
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
print(f"基线训练耗时 {time.time() - t0:.1f}s")
print("验证集 baseline:", {k: round(v, 4) for k, v in score(baseline, val_part).items()})
```

输出如下（代码输出中的耗时是其中一次本地实测，随 CPU 负载浮动；指标与数据划分是确定的）：

```text
基线训练耗时 16.7s
验证集 baseline: {'accuracy': 0.7798, 'macro_f1': 0.7675}
```

基线在验证集上准确率 0.7798、macro-F1 0.7675。接下来看调参能否带来实质提升。

### 4.2 网格搜索：只用训练子集与交叉验证

要比较的超参数只有两个：`ngram_range` 取 `(1,1)` 或 `(1,2)`，`min_df` 取 2 或 5，共 4 种组合。`GridSearchCV` 在 `train_part` 上做 3 折分层交叉验证，以 `f1_macro` 为选择标准。

```python
from sklearn.model_selection import GridSearchCV

param_grid = {
    "tfidf__ngram_range": [(1, 1), (1, 2)],
    "tfidf__min_df": [2, 5],
}
grid = GridSearchCV(
    estimator=build_pipeline(),
    param_grid=param_grid,
    scoring="f1_macro",   # 20 类等权看待，避免只看多数类
    cv=3,                 # 3 折分层交叉验证
    n_jobs=-1,            # 用满可用 CPU 核；sklearn 不吃 GPU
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
```

输出：

```text
网格搜索耗时 74.9s
最佳参数: {'tfidf__min_df': 2, 'tfidf__ngram_range': (1, 2)}
交叉验证最佳 macro-F1: 0.7284
对应验证集: {'accuracy': 0.7792, 'macro_f1': 0.7664}
param_tfidf__ngram_range  param_tfidf__min_df  mean_train_score  mean_test_score  std_test_score  rank_test_score
                  (1, 2)                    2            0.9613           0.7284          0.0008                1
                  (1, 1)                    2            0.9486           0.7266          0.0030                2
                  (1, 2)                    5            0.9412           0.7184          0.0016                3
                  (1, 1)                    5            0.9343           0.7171          0.0025                4
```

结果解读：

- 最佳组合是单词 + 双词、`min_df=2`；但 4 组配置的交叉验证 macro-F1 只在 0.717–0.728 之间，调参收益有限。
- 交叉验证最佳 0.7284 看起来比验证集 0.7664 低不少，是因为 **3 折交叉验证每折只用约 2/3 的训练子集（约 6,240 条）拟合**，而验证集评估用的是在全部 9,361 条上拟合的模型。训练样本量不同，分数不能直接横比；5.4 的学习曲线会在 6,240 条处复现约 0.7285 的分数。
- 初学阶段不要一上来堆几十个超参数。先用小网格确认方向，再决定是否值得扩大搜索。

### 4.3 重拟合最终模型，并一次性评估测试集

选定超参数后，把训练子集和验证集合并成完整训练集（11,014 条）重拟合最终模型，再在从未参与选择的测试集上评估。

```python
best = grid.best_params_
final_model = build_pipeline(
    ngram_range=best["tfidf__ngram_range"],
    min_df=best["tfidf__min_df"],
)

# 只用“训练+验证”数据重新拟合最终模型；测试集此前从未参与任何选择
t0 = time.time()
final_model.fit(train_df["text"], train_df["label"])
print(f"最终模型拟合耗时 {time.time() - t0:.1f}s，训练样本 {len(train_df)} 条")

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
```

核心输出（`classification_report` 会打印全部 20 行，这里只摘录汇总行）：

```text
最终模型拟合耗时 41.9s，训练样本 11014 条
测试集最终指标: {'accuracy': 0.7156, 'macro_f1': 0.6966, 'weighted_f1': 0.7092}
                accuracy                          0.716      7317
               macro avg      0.715     0.700     0.697      7317
            weighted avg      0.720     0.716     0.709      7317
```

| 指标 | 数值 | 怎么理解 |
|---|---|---|
| Accuracy（准确率） | 0.7156 | 7,317 条里猜对 5,236 条；类别不均衡时会掩盖少数类表现 |
| Macro-F1 | 0.6966 | 先算每个类别的 F1，再等权平均；小类和高分大类权重一样，本文主指标 |
| Weighted-F1 | 0.7092 | 按每个类别的样本数加权平均 F1；更接近“按样本算”的总体表现 |

F1 最低与最高的类别（完整 20 行见 notebook 输出）：

| 类别 | Precision | Recall | F1 | Support | 位置 |
|---|---:|---:|---:|---:|---|
| `talk.religion.misc` | 0.639 | 0.159 | 0.255 | 245 | 最低 |
| `alt.atheism` | 0.481 | 0.444 | 0.462 | 311 | 倒数第二 |
| `talk.politics.misc` | 0.637 | 0.446 | 0.524 | 303 | 倒数第三 |
| `rec.sport.hockey` | 0.907 | 0.897 | 0.902 | 390 | 最高 |
| `rec.sport.baseball` | 0.812 | 0.849 | 0.830 | 383 | 第二 |
| `talk.politics.mideast` | 0.841 | 0.773 | 0.806 | 370 | 第三 |

两个必须理解的边界：

- **测试集 0.7156 低于验证集 0.7792，并不矛盾。** 验证集是从训练集里随机分层切出来的，和训练子集同分布；测试集是官方独立划分，类别构成不同（例如 `talk.religion.misc` 测试集只有 245 条，清洗后的训练集有 361 条），且每个类别只有两三百到四百条，波动更大。这种差距正说明必须保留独立测试集，也不能拿测试集反复调参。
- **0.7156 不是“模型很差”。** 去掉邮件头、签名、引用后，20 个主题高度重叠，线性模型能做到七成左右是正常水平；真正的提升空间来自更多数据、更好的文本表示，或后续章节的误差分析。

### 4.4 看混淆矩阵与错例：模型到底错在哪

整体分数告诉你“错了 28.4%”，但不告诉你错在哪。下面统计被分错的样本，并找出最常混淆的类别对。

```python
from sklearn.metrics import confusion_matrix

cm_counts = confusion_matrix(test_df["label"], y_pred, labels=np.arange(len(LABEL_NAMES)))
cm_norm = cm_counts / cm_counts.sum(axis=1, keepdims=True)  # 每行除以该真实类别的样本数
pairs = []
for i in range(len(LABEL_NAMES)):
    for j in range(len(LABEL_NAMES)):
        if i != j and cm_counts[i, j] > 0:
            pairs.append((cm_norm[i, j], cm_counts[i, j], LABEL_NAMES[i], LABEL_NAMES[j]))
pairs.sort(reverse=True)
print("最容易被混淆的 8 对类别（真实 → 预测）:")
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
```

输出（节选）：

```text
最容易被混淆的 8 对类别（真实 → 预测）:
          talk.religion.misc → soc.religion.christian        35.5% (87 条)
          talk.politics.misc → talk.politics.guns            30.7% (93 条)
                 alt.atheism → soc.religion.christian        25.1% (78 条)
          talk.religion.misc → alt.atheism                   17.1% (42 条)
              comp.windows.x → comp.graphics                 12.3% (48 条)
          talk.religion.misc → talk.politics.guns            10.2% (25 条)
     comp.os.ms-windows.misc → comp.sys.ibm.pc.hardware       9.8% (37 条)
    comp.sys.ibm.pc.hardware → comp.os.ms-windows.misc        9.3% (36 条)
测试集错分 2081 / 7317 条；下面看 3 条模型最没把握的错例：

真实: comp.os.ms-windows.misc | 预测: alt.atheism | 置信度: 6.1%
^^^^^^^^^^^ Exquise me!? Since when does mankind consider twice to be equal?? ...
```

主要错误模式：

- `talk.religion.misc` 有 35.5% 被判成 `soc.religion.christian`，17.1% 被判成 `alt.atheism`，自己只对了 15.9%。宗教类三个标签语义重叠，这是主要失分点。
- `talk.politics.misc` 有 30.7% 被判成 `talk.politics.guns`；综合讨论与具体议题的边界模糊。
- 计算机类互相混淆：`comp.windows.x` 与 `comp.graphics`、Windows 杂项与 IBM PC 硬件之间都有 9%–12% 的串类。

错例打印里，模型对错误预测的“置信度”只有 6% 左右。多分类逻辑回归输出的是 20 类上的 softmax 概率，类别多时最高概率天然偏低，而且未必经过概率校准；它更适合用来比较“模型更倾向哪几类”，不要直接当作“模型有 6% 把握”解释。

## 5. 可视化查看训练结果与指标

四张图分别回答四个问题：

| 图 | 回答的问题 | 保存文件 |
|---|---|---|
| 类别分布 | 三个划分的类别比例是否一致？有没有类别严重缺样本？ | `figures/01_class_distribution.png` |
| 混淆矩阵 | 模型具体把 A 类错判成了哪一类？ | `figures/02_confusion_matrix.png` |
| 逐类 F1 | 哪些类别拖了后腿？离 macro-F1 有多远？ | `figures/03_per_class_f1.png` |
| 学习曲线 | 模型是过拟合还是欠拟合？再加数据有没有用？ | `figures/04_learning_curve.png` |

绘图统一用英文标签：Colab 默认的 Matplotlib 字体不包含中文字形，直接写中文标题会变成方块；用英文标签最稳，页面里的中文图注由博客渲染。

### 5.1 图 1：三个数据划分的类别分布

```python
# 按类别统计 Train / Validation / Test 的样本数，缺少的类别补 0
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
```

![图 1：三个数据划分的类别分布](figures/01_class_distribution.png "图 1：三个数据划分的类别分布（英文标签避免 Colab 缺少中文字体）")

怎么读：

- 20 个类别整体较均衡，但不是完全相等。`talk.religion.misc` 最少，训练子集约 300 多条；`comp.windows.x` 等大类接近 500 条。
- 橙色验证集按 15% 等比缩小，每个类别 50–100 条左右，20 个类别都有覆盖，说明分层划分生效。
- 绿色测试集来自官方划分，每个类别两三百到近五百条，整体比验证集大得多。它没有参与训练，所以分布细节与训练集略有差异是正常的。

### 5.2 图 2：行归一化混淆矩阵

```python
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
```

![图 2：20 类测试集的行归一化混淆矩阵](figures/02_confusion_matrix.png "图 2：20 类测试集的行归一化混淆矩阵；对角线是各类召回率，每行之和为 1")

怎么读：

- 行是真实类别，列是预测类别；每行除以该真实类别的样本数，因此**对角线数值就是该类的召回率（Recall）**，每行加起来等于 1。这种归一化比原始计数更容易横向比较。
- 对角线越深越好：`rec.sport.hockey` 0.90、`soc.religion.christian` 0.87、`rec.sport.baseball` 0.85，主题词明显的类别很容易分。
- 最下面一行 `talk.religion.misc` 只有 0.16 落在对角线上，0.36 流向 `soc.religion.christian`，0.17 流向 `alt.atheism`；`comp.windows.x` 有 0.12 被判成 `comp.graphics`。这与 4.4 的混淆对完全对应。

### 5.3 图 3：逐类 F1 排序条形图

```python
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
```

![图 3：测试集逐类 F1 分数](figures/03_per_class_f1.png "图 3：测试集逐类 F1 分数（升序）；红条低于 macro-F1，蓝条达到或高于 macro-F1")

怎么读：

- 虚线是 macro-F1 = 0.697。蓝条在均值以上，红条在均值以下。
- 头部是体育与政治/医学类，F1 在 0.79–0.90；尾部是宗教与综合政治讨论，`talk.religion.misc` 只有 0.25。这说明总体 0.70 的分数由少部分类别明显拖累，而不是所有类别都平均差。
- 如果业务更在意少数难类，可以尝试 `class_weight="balanced"`、针对混淆对补充特征或错误样本分析，而不是只盯着 accuracy。

### 5.4 图 4：学习曲线——过拟合还是缺数据？

```python
from sklearn.model_selection import learning_curve

t0 = time.time()
train_sizes_abs, train_scores, val_scores = learning_curve(
    estimator=build_pipeline(ngram_range=best["tfidf__ngram_range"], min_df=best["tfidf__min_df"]),
    X=train_part["text"], y=train_part["label"],
    train_sizes=np.linspace(0.2, 1.0, 5),   # 5 个训练规模：最大训练集的 20% 到 100%
    cv=3, scoring="f1_macro", n_jobs=-1,
)
print(f"学习曲线计算耗时 {time.time() - t0:.1f}s")
lc_df = pd.DataFrame({
    "train_size": train_sizes_abs,
    "train_mean": train_scores.mean(axis=1), "train_std": train_scores.std(axis=1),
    "val_mean": val_scores.mean(axis=1), "val_std": val_scores.std(axis=1),
})
display(lc_df.round(4))
```

输出：

```text
学习曲线计算耗时 54.8s
   train_size  train_mean  train_std  val_mean  val_std
0        1248      0.9624     0.0247    0.5780   0.0294
1        2496      0.9685     0.0008    0.6552   0.0071
2        3744      0.9693     0.0060    0.6927   0.0012
3        4992      0.9643     0.0025    0.7142   0.0044
4        6240      0.9615     0.0021    0.7285   0.0011
```

```python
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
```

![图 4：macro-F1 学习曲线](figures/04_learning_curve.png "图 4：macro-F1 学习曲线；阴影为 3 折交叉验证的标准差，蓝线为训练分，橙线为验证分")

怎么读：

- 横轴最大是 6,240，而不是整个训练子集的 9,361：`learning_curve` 内部做 3 折交叉验证，每折只用 2/3 的数据训练（9,361 × 2/3 ≈ 6,240）。
- 蓝线（训练集分数）一直在 0.96 左右，橙线（验证集分数）从 0.578 升到 0.729，两条线之间还有约 0.23 的差距。这是典型的**高方差 / 过拟合**信号：模型把训练集背得很熟，但对没见过的文档泛化不足。
- 橙线仍在小幅上升、没有完全走平，说明**增加标注数据仍可能带来收益**。可以配合更强正则、限制 `max_features`、特征选择，或换用能利用上下文语义的模型（如预训练 Transformer），再观察学习曲线是否抬升。
- 这也解释了为什么 4.2 的交叉验证分数（约 0.728）和这张图最后一个点（0.7285）几乎相同：两者都是在约 6,240 条训练样本上评估。

### 5.5 在 Colab 里查看与导出图片

- 每个绘图单元最后的 `plt.show()` 会把图直接显示在单元下方。
- 四张图同时用 `fig.savefig(...)` 写进了 Drive 的 `colab_ml_tutorial/figures/`。在 Colab 左侧点击文件夹图标，依次展开 `drive → MyDrive → colab_ml_tutorial → figures`，双击 PNG 即可查看；右键可下载到本地。
- 想在 notebook 里重新显示已保存的图片，可在代码单元执行：`from IPython.display import Image, display; display(Image(filename=str(FIG_DIR / "02_confusion_matrix.png"), width=880))`。
- 想直接触发浏览器下载到本机：`from google.colab import files; files.download(str(FIG_DIR / "02_confusion_matrix.png"))`。

## 6. 换一份数据复跑：Hugging Face 的 AG News

主案例走完后，用 2.5 加载的 AG News 子集验证同一套流程能否迁移。AG News 只有 4 类，文本较短，训练集只取 2,000 条，测试集 7,600 条。

```python
# 从 Hugging Face Dataset 取出文本列表和整数标签，直接喂给 sklearn Pipeline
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
print("AG News（仅 2000 条训练）测试集 accuracy:", round(accuracy_score(ag_test_y, ag_pred), 4))
print("AG News 测试集 macro-F1:", round(f1_score(ag_test_y, ag_pred, average="macro"), 4))

for i in range(3):
    print(f"  真实={AG_LABEL_NAMES[ag_test_y[i]]} | 预测={AG_LABEL_NAMES[ag_pred[i]]}")
```

输出：

```text
AG News（仅 2000 条训练）测试集 accuracy: 0.6991
AG News 测试集 macro-F1: 0.7040
  真实=Business | 预测=Business
  真实=Sci/Tech | 预测=Sci/Tech
  真实=Sci/Tech | 预测=Sci/Tech
```

与主案例对比：

| 项目 | 主案例：20 Newsgroups | 迁移练习：AG News |
|---|---|---|
| 数据来源 | sklearn `fetch_20newsgroups` | Hugging Face `datasets.load_dataset` |
| 类别数 | 20 | 4 |
| 训练样本 | 11,014 | 2,000 |
| 测试样本 | 7,317 | 7,600 |
| 测试集 Accuracy | 0.7156 | 0.6991 |
| 测试集 Macro-F1 | 0.6966 | 0.7040 |

两个分数**不能直接比较**：类别数、文本长度、训练样本量和数据来源都不同。这个练习只证明一件事：把数据换成 `datasets` 返回的列表，数据划分、Pipeline、评估和画图代码可以原样复用。Kaggle 版本 `ag_kaggle` 也可以按同样方式使用：令 `text = Title + " " + Description`，`label = Class Index - 1`，训练集有 12 万条，适合作为下一项练习。

## 7. 保存模型与结果到 Google Drive

### 7.1 保存模型、指标与逐类报表

```python
# 1) 保存模型（joblib 文件可能包含 pickle，只加载你信任的来源）
model_path = MODEL_DIR / "news_tfidf_logreg.joblib"
joblib.dump(final_model, model_path, compress=3)

# 2) 保存指标与实验信息，方便写报告或对比多次实验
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

# 3) 重新加载并做一次一致性检查
loaded_model = joblib.load(model_path)
assert np.array_equal(loaded_model.predict(test_df["text"].iloc[:50]), y_pred[:50])
print("\n已保存并在重新加载后校验通过：")
for path in sorted(WORK_DIR.rglob("*")):
    if path.is_file():
        print(f" - {path.relative_to(WORK_DIR)} ({path.stat().st_size / 1024:.1f} KB)")
```

输出：

```text
已保存并在重新加载后校验通过：
 - cv_results.csv (0.4 KB)
 - figures/01_class_distribution.png (119.7 KB)
 - figures/02_confusion_matrix.png (471.1 KB)
 - figures/03_per_class_f1.png (143.1 KB)
 - figures/04_learning_curve.png (89.3 KB)
 - metrics.json (1.5 KB)
 - models/news_tfidf_logreg.joblib (21509.7 KB)
 - per_class_metrics.csv (1.5 KB)
```

保存后的目录结构：

```text
colab_ml_tutorial/
├── cv_results.csv
├── metrics.json
├── per_class_metrics.csv
├── figures/
│   ├── 01_class_distribution.png
│   ├── 02_confusion_matrix.png
│   ├── 03_per_class_f1.png
│   └── 04_learning_curve.png
└── models/
    └── news_tfidf_logreg.joblib
```

模型文件约 21 MB，主要是 TF-IDF 词表和逻辑回归系数。新会话里只要挂载 Drive，再 `joblib.load(...)` 就能继续用，不用重新训练。

### 7.2 重新加载并预测新文本

```python
new_texts = [
    "NASA launched a new space telescope to observe distant galaxies and study the early universe.",
    "The team won the championship after a dramatic overtime goal in the final game.",
    "The new graphics card supports hardware acceleration for OpenGL rendering and 3D games.",
    "The president signed a new law on taxes and government spending.",
]
new_proba = loaded_model.predict_proba(new_texts)

for text, probs in zip(new_texts, new_proba):
    top3 = np.argsort(probs)[::-1][:3]   # 取概率最高的 3 个类别
    labels = ", ".join(f"{LABEL_NAMES[i]} ({probs[i]:.1%})" for i in top3)
    print(f"{text[:64]}...\n  -> {labels}")
```

输出：

```text
NASA launched a new space telescope to observe distant galaxies ...
  -> sci.space (67.9%), sci.med (2.4%), rec.autos (2.2%)
The team won the championship after a dramatic overtime goal in ...
  -> rec.sport.hockey (67.7%), rec.sport.baseball (8.3%), sci.space (1.7%)
The new graphics card supports hardware acceleration for OpenGL ...
  -> comp.graphics (51.9%), comp.sys.ibm.pc.hardware (6.5%), misc.forsale (6.4%)
The president signed a new law on taxes and government spending....
  -> talk.politics.misc (40.6%), sci.crypt (13.6%), talk.politics.guns (7.5%)
```

注意这只是一个 20 类研究数据集上的演示模型：它没有单独的“商业/财经”类别，也不理解反讽和长上下文。真实业务中，先对齐标签体系，再用业务数据重训并做离线评估。

## 8. 常见问题排查

| 现象 | 常见原因 | 处理方式 |
|---|---|---|
| `drive.mount()` 超时、卡住，或读 Drive 报 `Input/output error` | “我的云端硬盘”根目录或某文件夹项数过多（官方建议单文件夹控制在约 1 万项以内）；配额或网络问题 | 把根目录文件移进子文件夹并清空回收站；数据放 `/content` 临时盘，只把最终产物放 Drive；必要时重启运行时再挂载 |
| 重启运行时后报缺包（如 `datasets`）或 `NameError` | Colab 重启会清空已安装的包和变量 | 从 1.2 开始按顺序重跑；Drive 里的文件不会丢，但 notebook 状态需要重建 |
| `fetch_20newsgroups` 下载很慢或超时 | 首次需从外部源下载约 14 MB 压缩包，受网络影响 | 重试、切换网络，或手动下载后上传到 Colab 再指定 `data_home`；下载成功后会在 `~/scikit_learn_data` 缓存 |
| Kaggle 下载返回 401 / 403 | 未配置 token，或数据集要求先同意条款 | 检查 Colab Secret 名称 `KAGGLE_API_TOKEN` 和 Notebook access；到数据集页面接受条款；也可在单元里用 `kagglehub.login()` |
| Hugging Face 提示 unauthenticated 或限流 | 未登录匿名访问，公开数据集可下载但限速 | 重试；或在 Colab Secret 配置 `HF_TOKEN`；超大数据集改用 `streaming=True` |
| 图表中文变方块 | Matplotlib 默认字体缺少中文字形 | 本文统一用英文图标签；如必须中文，安装 Noto Sans CJK 等字体、重启运行时，并设置 `plt.rcParams["font.sans-serif"]` |
| 网格搜索慢、运行时断开 | sklearn 只用 CPU；免费 Colab 的 CPU 与时长不保证，闲置也会超时 | 缩小网格或 `cv`；给 `TfidfVectorizer` 加 `max_features=50000`；保持标签页活跃；及时把结果写进 Drive |
| `MemoryError` | 同时加载全量 Kaggle 数据、词表过大或多个运行时占用内存 | 先用子集；提高 `min_df`、设置 `max_features`；关闭不用的 Colab 标签页；释放中间变量 |
| 结果和文中数字差一点 | 库版本、CPU 并行、浮点运算或 Colab 预装包不同 | 固定 `random_state=42`；记录 `sklearn.__version__`；差异在 ±0.01 左右通常正常 |
| 加载 `.joblib` 报错或行为异常 | 训练与加载环境版本差异，或文件来源不可信 | 尽量保持 sklearn 版本一致；**只加载你自己训练或信任的 joblib/pickle 文件** |

## 9. 总结与下一步

走完这一篇，你实际掌握了机器学习项目的最小闭环：

1. **环境**：Colab 挂载 Drive、装依赖、固定随机种子；分清楚 `/content` 临时盘与 Drive 持久盘。
2. **数据**：sklearn、Kaggle、Hugging Face 三种来源都能加载；先体检再清洗，空文本与缺失值不能混为一谈。
3. **预处理**：先划分再拟合预处理器；表格数据用 `SimpleImputer + StandardScaler`，文本数据用 TF-IDF 的 L2 归一化，全部塞进 `Pipeline` 防泄漏。
4. **训练与评估**：训练集拟合、验证集选参、测试集只评一次；accuracy 之外看 macro-F1、逐类指标与混淆矩阵。
5. **可视化与交付**：类别分布、混淆矩阵、逐类 F1、学习曲线四张图定位问题；模型、指标、图表保存到 Drive。

可以继续动手的三个练习：

- **限制特征规模**：在 `build_pipeline` 的 `TfidfVectorizer` 里加 `max_features=30000`，对比训练耗时、模型体积和测试集 macro-F1，看看学习曲线是否更接近。
- **处理类别不均衡**：把 `LogisticRegression(max_iter=1000, class_weight="balanced")` 试一遍，观察 `talk.religion.misc` 的召回率与整体 accuracy 如何取舍。
- **换成 OCR 手写数字识别**：用 `load_digits` 或 Hugging Face 的 `ylecun/mnist`（60,000 训练 / 10,000 测试，28×28 手写数字）。把图像展平成 784 维特征、除以 255 缩放到 `[0,1]`，沿用本文的划分、Pipeline、混淆矩阵与错例分析；如果想上卷积神经网络，再按需切换到 GPU，但记住免费版 GPU 不保证可用。

## 附录：配套脚本

正文的代码单元按讲解顺序拆分，适合在 Colab 里逐格运行。如果你想在本地一次跑完全部流程、复现文章里的指标和图表，或者查看封面生成与页面检查的脚本，可以直接下载同目录 `scripts/` 下的文件：

- `test_tutorial.py` 是主实验脚本，与正文的 21 个可执行代码单元逻辑一致，已在本地完整运行验证；它把常量集中在文件顶部、自动判断 Colab / 本地路径，运行后在 `colab_ml_tutorial/` 下生成图表、模型和 `metrics.json`。
- 运行主脚本前，请先按「步骤 1」安装依赖：`scikit-learn`、`pandas`、`matplotlib`、`seaborn`、`datasets`、`kagglehub`、`joblib`。
- 制作与验证脚本（`make_cover.py`、`shoot.js`、`check_layout.js`）保留了作者本机的字体、Playwright 与输出目录绝对路径，换机器运行前需要改成自己的路径。
- 按约定，超过 50 行的脚本默认折叠显示；点击标题栏展开，再次点击收起。

| 脚本 | 行 | 用途 |
|---|---:|---|
| [test_tutorial.py](scripts/test_tutorial.py) | 463 | 主实验：20 Newsgroups 训练与评估、AG News 迁移练习、4 张图表与模型保存（Python，依赖见步骤 1） |
| [make_cover.py](scripts/make_cover.py) | 126 | 生成文章封面 `featured-image.png`（1200×630） |
| [check_layout.js](scripts/check_layout.js) | 64 | 用 Playwright 检查桌面与移动端的图片加载、表格宽度与横向溢出 |
| [shoot.js](scripts/shoot.js) | 60 | 对构建后的文章页分区截图，供人工逐段检查渲染 |

{{< admonition type="info" title="test_tutorial.py · 主实验脚本 · 463 行 · 点击展开/收起" open=false >}}
```python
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
```
{{< /admonition >}}

{{< admonition type="info" title="make_cover.py · 封面生成脚本 · 126 行 · 点击展开/收起" open=false >}}
```python
from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
import math

OUT = Path("/mnt/e/WorkBuddy/2026-12-21-18-08-04/.workbuddy/build/featured-image.png")
W, H = 1200, 630
FONT_ZH_B = "/mnt/c/Windows/Fonts/msyhbd.ttc"
FONT_ZH = "/mnt/c/Windows/Fonts/msyh.ttc"
FONT_MONO = "/mnt/c/Windows/Fonts/consola.ttf"
FONT_MONO_B = "/mnt/c/Windows/Fonts/consolab.ttf"


def font(path, size):
    return ImageFont.truetype(path, size)


# 背景：从深海军蓝到略亮的蓝黑渐变
img = Image.new("RGB", (W, H), "#0B1220")
draw = ImageDraw.Draw(img)
top = (11, 18, 32)
bottom = (16, 28, 52)
for y in range(H):
    t = y / (H - 1)
    r = int(top[0] + (bottom[0] - top[0]) * t)
    g = int(top[1] + (bottom[1] - top[1]) * t)
    b = int(top[2] + (bottom[2] - top[2]) * t)
    draw.line([(0, y), (W, y)], fill=(r, g, b))

# 细网格
for x in range(0, W, 48):
    draw.line([(x, 0), (x, H)], fill=(24, 37, 58), width=1)
for y in range(0, H, 48):
    draw.line([(0, y), (W, y)], fill=(24, 37, 58), width=1)

# 左上与右下的柔和光斑
overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
od = ImageDraw.Draw(overlay)
for i in range(120, 0, -1):
    alpha = int(16 * (1 - i / 120) ** 2)
    od.ellipse((820 - i * 4, -260 - i * 4, 820 + i * 4, -260 + i * 4), fill=(76, 114, 176, alpha))
    od.ellipse((120 - i * 3, 680 - i * 3, 120 + i * 3, 680 + i * 3), fill=(221, 132, 82, alpha))
img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
draw = ImageDraw.Draw(img)

# 顶部徽标
badge_font = font(FONT_MONO_B, 19)
badge_text = "TUTORIAL  /  GOOGLE COLAB"
bbox = draw.textbbox((0, 0), badge_text, font=badge_font)
bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
draw.rounded_rectangle((64, 56, 64 + bw + 34, 56 + bh + 20), radius=16, outline="#F9AB00", width=2)
draw.text((64 + 17, 56 + 9), badge_text, font=badge_font, fill="#F9AB00")

# 主标题
draw.text((62, 128), "Google Colab", font=font(FONT_ZH_B, 78), fill="#F8FAFC")
draw.text((62, 220), "机器学习入门", font=font(FONT_ZH_B, 78), fill="#F8FAFC")
draw.text((66, 330), "从零跑通新闻文本分类", font=font(FONT_ZH, 42), fill="#93C5FD")

# 分隔线
draw.rounded_rectangle((66, 406, 590, 409), radius=1, fill="#334155")

# 流程标签
chips = ["加载数据", "预处理", "TF-IDF", "逻辑回归", "评估可视化"]
x, y = 66, 438
chip_font = font(FONT_ZH, 19)
for i, label in enumerate(chips):
    tw = draw.textbbox((0, 0), label, font=chip_font)[2]
    w = tw + 24
    fill = "#1E3A5F" if i % 2 == 0 else "#24324A"
    outline = "#3B82F6" if i in (0, 4) else "#475569"
    draw.rounded_rectangle((x, y, x + w, y + 38), radius=10, fill=fill, outline=outline, width=1)
    draw.text((x + 12, y + 6), label, font=chip_font, fill="#E2E8F0")
    if i < len(chips) - 1:
        draw.text((x + w + 8, y + 4), "›", font=font(FONT_ZH_B, 22), fill="#64748B")
    x += w + 30

# 底部信息
meta_font = font(FONT_MONO, 19)
draw.text((66, 566), "20 Newsgroups  ·  scikit-learn  ·  Kaggle  ·  Hugging Face", font=meta_font, fill="#94A3B8")

# 右侧：Notebook / 终端卡片
card = (720, 92, 1140, 538)
shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
sd = ImageDraw.Draw(shadow)
sd.rounded_rectangle((card[0] + 10, card[1] + 16, card[2] + 10, card[3] + 16), radius=20, fill=(0, 0, 0, 110))
img = Image.alpha_composite(img.convert("RGBA"), shadow).convert("RGB")
draw = ImageDraw.Draw(img)

draw.rounded_rectangle(card, radius=20, fill="#0F172A", outline="#334155", width=2)
# 窗口栏
draw.rounded_rectangle((card[0], card[1], card[2], card[1] + 48), radius=20, fill="#1E293B")
draw.rectangle((card[0] + 2, card[1] + 28, card[2] - 2, card[1] + 48), fill="#1E293B")
for i, c in enumerate(["#F87171", "#FBBF24", "#34D399"]):
    draw.ellipse((card[0] + 20 + i * 24, card[1] + 17, card[0] + 34 + i * 24, card[1] + 31), fill=c)
draw.text((card[0] + 110, card[1] + 12), "colab_ml_tutorial.ipynb", font=font(FONT_MONO, 18), fill="#CBD5E1")

# 代码行
code_font = font(FONT_MONO, 16)
code_bold = font(FONT_MONO_B, 16)
lines = [
    ("# 1  environment", "#64748B"),
    ("drive.mount('/content/drive')", "#E2E8F0"),
    ("", "#E2E8F0"),
    ("# 2  data & features", "#64748B"),
    ("tfidf = TfidfVectorizer(ngram_range=(1,2))", "#93C5FD"),
    ("", "#E2E8F0"),
    ("# 3  train & evaluate", "#64748B"),
    ("model.fit(X_train, y_train)", "#FBBF24"),
    ("print(classification_report(...))", "#E2E8F0"),
]
cy = card[1] + 66
for text, color in lines:
    if text:
        draw.text((card[0] + 26, cy), text, font=code_bold if text.startswith(("model.fit", "tfidf =")) else code_font, fill=color)
    cy += 27

# 卡片下方的迷你指标面板
metric_y = 412
draw.rounded_rectangle((746, metric_y, 946, 510), radius=12, fill="#13233D", outline="#2B4C73", width=1)
draw.text((762, metric_y + 14), "TEST ACCURACY", font=font(FONT_MONO_B, 14), fill="#7DD3FC")
draw.text((762, metric_y + 40), "0.716", font=font(FONT_ZH_B, 32), fill="#F8FAFC")
draw.rounded_rectangle((964, metric_y, 1114, 510), radius=12, fill="#13233D", outline="#2B4C73", width=1)
draw.text((980, metric_y + 14), "MACRO-F1", font=font(FONT_MONO_B, 14), fill="#FDBA74")
draw.text((980, metric_y + 40), "0.697", font=font(FONT_ZH_B, 32), fill="#F8FAFC")

img.save(OUT, quality=95)
print("saved", OUT, img.size)
```
{{< /admonition >}}

{{< admonition type="info" title="check_layout.js · 页面布局检查脚本 · 64 行 · 点击展开/收起" open=false >}}
```javascript
const { chromium } = require('/home/leoyim/.npm/_npx/0b9ff77863cb6e9f/node_modules/playwright');

async function check(page, label) {
  // 逐步滚动触发懒加载
  const h = await page.evaluate(() => document.documentElement.scrollHeight);
  for (let y = 0; y < h; y += 700) {
    await page.evaluate(v => window.scrollTo(0, v), y);
    await page.waitForTimeout(60);
  }
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(500);
  const info = await page.evaluate(() => {
    const vw = window.innerWidth;
    const imgs = [...document.querySelectorAll('article img, .post-content img, figure img')].map(i => ({
      src: i.getAttribute('data-src') || i.getAttribute('src'),
      complete: i.complete, nw: i.naturalWidth, cw: Math.round(i.getBoundingClientRect().width),
    }));
    const tables = [...document.querySelectorAll('table')].map(t => {
      const r = t.getBoundingClientRect();
      const p = t.parentElement.getBoundingClientRect();
      return {rows: t.rows.length, w: Math.round(r.width), right: Math.round(r.right), vw, parentClass: t.parentElement.className, parentW: Math.round(p.width)};
    });
    const pres = [...document.querySelectorAll('pre')].filter(p => p.scrollWidth > p.clientWidth + 2).length;
    // 找出超出视口右边界的可见内容元素（排除有横向滚动容器的子元素）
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
    return {vw, docW: document.documentElement.scrollWidth, bodyW: document.body.scrollWidth, imgs, tables, preOverflowCount: pres, offenders: offenders.slice(0, 15)};
  });
  console.log('==== ' + label + ' ====');
  console.log(JSON.stringify(info, null, 2));
}

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: '/home/leoyim/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome',
    args: ['--no-sandbox'],
  });
  const url = 'http://127.0.0.1:8765/google-colab-ml-news-classification/';
  let ctx = await browser.newContext({ viewport: { width: 1440, height: 1050 } });
  let page = await ctx.newPage();
  await page.goto(url, { waitUntil: 'networkidle' });
  await check(page, 'desktop 1440');
  await ctx.close();

  ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, deviceScaleFactor: 1 });
  page = await ctx.newPage();
  await page.goto(url, { waitUntil: 'networkidle' });
  await check(page, 'mobile 390');
  await page.screenshot({ path: '/mnt/e/WorkBuddy/2026-12-21-18-08-04/.workbuddy/build/shots/mobile_top.png' });
  await ctx.close();
  await browser.close();
})();
```
{{< /admonition >}}

{{< admonition type="info" title="shoot.js · 页面截图脚本 · 60 行 · 点击展开/收起" open=false >}}
```javascript
const { chromium } = require('/home/leoyim/.npm/_npx/0b9ff77863cb6e9f/node_modules/playwright');

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: '/home/leoyim/.cache/ms-playwright/chromium-1234/chrome-linux64/chrome',
    args: ['--no-sandbox'],
  });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1050 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on('console', msg => { if (msg.type() === 'error') errors.push('console: ' + msg.text()); });
  page.on('pageerror', err => errors.push('pageerror: ' + err.message));
  page.on('requestfailed', req => errors.push('requestfailed: ' + req.url()));
  await page.goto('http://127.0.0.1:8765/google-colab-ml-news-classification/', { waitUntil: 'networkidle' });
  await page.waitForTimeout(800);
  const outDir = '/mnt/e/WorkBuddy/2026-12-21-18-08-04/.workbuddy/build/shots';
  require('fs').mkdirSync(outDir, { recursive: true });

  const info = await page.evaluate(() => {
    const imgs = [...document.querySelectorAll('.post-content img, article img')].map(i => ({
      src: i.getAttribute('src'), nw: i.naturalWidth, nh: i.naturalHeight,
      cw: Math.round(i.getBoundingClientRect().width), ch: Math.round(i.getBoundingClientRect().height),
    }));
    const overflow = [];
    for (const el of document.querySelectorAll('.post-content pre, .post-content table, .post-content figure, .post-content img')) {
      if (el.scrollWidth > el.clientWidth + 2) overflow.push({tag: el.tagName, cls: el.className, sw: el.scrollWidth, cw: el.clientWidth, text: (el.innerText || '').slice(0, 50)});
    }
    const tables = [...document.querySelectorAll('.post-content table')].map(t => ({sw: t.scrollWidth, cw: t.clientWidth, rows: t.rows.length}));
    return { title: document.title, height: document.documentElement.scrollHeight, imgs, overflow, tables };
  });
  console.log(JSON.stringify(info, null, 2));

  await page.screenshot({ path: outDir + '/00_top.png' });

  const targets = [
    ['01_setup', '1. 配置 Colab 环境'],
    ['02_datasets', '2. 获取并加载公开数据集'],
    ['03_preprocess', '3. 数据预处理'],
    ['04_train_a', '4. 模型训练与评估的完整流程'],
    ['04_train_b', '4.3 重拟合最终模型'],
    ['04_train_c', '4.4 看混淆矩阵与错例'],
    ['05_vis_a', '5. 可视化查看训练结果与指标'],
    ['05_vis_b', '5.2 图 2：行归一化混淆矩阵'],
    ['05_vis_c', '5.4 图 4：学习曲线'],
    ['06_agnews', '6. 换一份数据复跑'],
    ['07_save', '7. 保存模型与结果到 Google Drive'],
    ['08_faq', '8. 常见问题排查'],
  ];
  for (const [name, text] of targets) {
    const h = page.locator('h2, h3, h4').filter({ hasText: text }).first();
    if (await h.count() === 0) { console.log('missing heading:', text); continue; }
    await h.evaluate(el => el.scrollIntoView({ block: 'start' }));
    await page.evaluate(() => window.scrollBy(0, -90));
    await page.waitForTimeout(350);
    await page.screenshot({ path: `${outDir}/${name}.png` });
    console.log('shot', name, 'scrollY', await page.evaluate(() => Math.round(window.scrollY)));
  }
  console.log('errors:', JSON.stringify(errors, null, 2));
  await browser.close();
})();
```
{{< /admonition >}}

## 附录：数据集与下载地址

本文用到的数据全部是公开数据集，不需要注册账号或付费。下表按出现顺序汇总入口、规模与下载地址，加载代码与缓存位置见表格下方说明。

| 数据集 | 规模 | 下载地址 |
|---|---|---|
| 20 Newsgroups（主案例） | 18,846 篇英文帖子，20 个类别；官方划分 11,314 训练 / 7,532 测试 | [原始数据集主页](http://qwone.com/~jason/20Newsgroups/) · [原始归档（MIT）](https://people.csail.mit.edu/jrennie/20Newsgroups/20news-bydate.tar.gz) · [sklearn API 文档](https://scikit-learn.org/stable/modules/generated/sklearn.datasets.fetch_20newsgroups.html) |
| AG News（Kaggle 版） | 120,000 训练 / 7,600 测试，4 个类别 | [Kaggle 数据集页](https://www.kaggle.com/datasets/amananandrai/ag-news-classification-dataset) |
| AG News（Hugging Face 版） | 同上 | [Hugging Face 数据集卡](https://huggingface.co/datasets/fancyzhx/ag_news) |
| Digits 手写数字 | 1,797 样本，8×8 像素，10 个类别 | [sklearn API 文档](https://scikit-learn.org/stable/modules/generated/sklearn.datasets.load_digits.html) |
| Breast Cancer Wisconsin | 569 样本，30 个特征，2 个类别 | [sklearn API 文档](https://scikit-learn.org/stable/modules/generated/sklearn.datasets.load_breast_cancer.html) |
| MNIST（「下一步练习」可选） | 60,000 训练 / 10,000 测试，28×28，10 个类别 | [Hugging Face 数据集卡](https://huggingface.co/datasets/ylecun/mnist) |

加载方式与缓存位置：

- **20 Newsgroups**：`fetch_20newsgroups(subset="train"/"test", ...)` 首次运行自动下载，缓存在 `~/scikit_learn_data/`。sklearn 实际拉取的是 `20news-bydate.tar.gz`（figshare 镜像，带校验和验证），解析后缓存为 `~/scikit_learn_data/20news-bydate.pkz`。
- **AG News（Kaggle）**：`kagglehub.dataset_download("amananandrai/ag-news-classification-dataset")`，公开数据集免认证；缓存在 `~/.cache/kagglehub/`。
- **AG News（Hugging Face）**：`load_dataset("fancyzhx/ag_news")`，首次自动下载；缓存在 `~/.cache/huggingface/datasets/`。
- **Digits / Breast Cancer**：`load_digits()` 与 `load_breast_cancer(as_frame=True)` 随 scikit-learn 安装包提供，无需联网下载。
- **MNIST**：`load_dataset("ylecun/mnist")`，首次自动下载并缓存到 `~/.cache/huggingface/datasets/`。

在 Colab 中 `~/scikit_learn_data` 与 `~/.cache` 都属于临时盘，运行时重置后需要重新下载；需要跨会话复用时，可以按「步骤 1」挂载 Google Drive，再把 `data_home` 或缓存环境变量指到 Drive 上。

## 参考资料

1. Google Colab. *Frequently Asked Questions*. <https://research.google.com/colaboratory/faq.html>
2. Google Colab. *External data: Local Files, Drive, Sheets, and Cloud Storage*. <https://colab.research.google.com/notebooks/io.ipynb>
3. Google Colab. *Colaboratory Release Notes*. <https://colab.research.google.com/notebooks/relnotes.ipynb>
4. Kaggle. *How to Use Kaggle: Public API*. <https://www.kaggle.com/docs/api>
5. Kaggle. *kagglehub README*. <https://github.com/Kaggle/kagglehub>
6. Kaggle. *Kaggle CLI Documentation*. <https://github.com/Kaggle/kaggle-cli/blob/main/docs/README.md>
7. Hugging Face. *Datasets — Load*. <https://huggingface.co/docs/datasets/loading>
8. Hugging Face. *fancyzhx/ag_news Dataset Card*. <https://huggingface.co/datasets/fancyzhx/ag_news>
9. Hugging Face. *ylecun/mnist Dataset Card*. <https://huggingface.co/datasets/ylecun/mnist>
10. scikit-learn developers. *scikit-learn 1.10.0 Documentation*：`fetch_20newsgroups`、`TfidfVectorizer`、`LogisticRegression`、*Preprocessing data*、`train_test_split`、`learning_curve`、`ConfusionMatrixDisplay`、`classification_report`。<https://scikit-learn.org/stable/>
11. scikit-learn developers. *Classification of text documents using sparse features*. <https://scikit-learn.org/stable/auto_examples/text/plot_document_classification_20newsgroups.html>
12. Kaggle. *AG News Classification Dataset*. <https://www.kaggle.com/datasets/amananandrai/ag-news-classification-dataset>

