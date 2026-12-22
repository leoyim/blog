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
