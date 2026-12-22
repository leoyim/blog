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
