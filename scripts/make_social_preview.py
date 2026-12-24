"""生成 GitHub 仓库 Social preview 封面图（1280×640）。

用法：python scripts/make_social_preview.py
输出：docs/images/social-preview.png
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOT = ROOT / "docs" / "images" / "console-new-run.png"
OUT = ROOT / "docs" / "images" / "social-preview.png"

W, H = 1280, 640
FONT_REGULAR = "C:/Windows/Fonts/msyh.ttc"
FONT_BOLD = "C:/Windows/Fonts/msyhbd.ttc"

BG = (246, 247, 249)
TEXT = (17, 24, 39)
MUTED = (100, 106, 115)
PRIMARY = (43, 92, 255)
PRIMARY_SOFT = (232, 239, 255)
BORDER = (226, 229, 234)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REGULAR, size)


def rounded_mask(size: tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255
    )
    return mask


def main() -> None:
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    # 背景：左上淡蓝光晕 + 细网格
    glow = Image.new("L", (W, H), 0)
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-260, -320, 700, 560), fill=90)
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    blue = Image.new("RGB", (W, H), (214, 226, 255))
    img = Image.composite(blue, img, glow)
    draw = ImageDraw.Draw(img)
    for x in range(0, W, 48):
        draw.line((x, 0, x, H), fill=(238, 241, 246), width=1)
    for y in range(0, H, 48):
        draw.line((0, y, W, y), fill=(238, 241, 246), width=1)

    # 左侧文字区
    left = 64
    pill_text = "RAG 知识库质量体检 · CI 门禁"
    pf = font(20, bold=True)
    tw = draw.textlength(pill_text, font=pf)
    draw.rounded_rectangle((left, 74, left + tw + 40, 118), radius=22, fill=PRIMARY_SOFT)
    draw.text((left + 20, 82), pill_text, font=pf, fill=PRIMARY)

    draw.text((left - 4, 140), "KB Lint", font=font(92, bold=True), fill=TEXT)
    draw.text(
        (left, 268),
        "本地优先的 RAG 知识库体检工具",
        font=font(32, bold=True),
        fill=TEXT,
    )
    draw.text(
        (left, 318),
        "Local-first RAG knowledge-base linter & CI gate",
        font=font(19),
        fill=MUTED,
    )

    bullets = [
        "7 类确定性规则 + 本地 Ollama 小模型判官",
        "中文 HTML 报告 · JSON · 修复队列 · SARIF",
        "Web 控制台 · 一键 Docker · GitHub Action",
    ]
    by = 376
    for line in bullets:
        draw.ellipse((left, by + 10, left + 12, by + 22), fill=PRIMARY)
        draw.text((left + 24, by), line, font=font(22), fill=TEXT)
        by += 42

    draw.text(
        (left, 566),
        "github.com/Duron204/kb-lint",
        font=font(21, bold=True),
        fill=MUTED,
    )

    # 右侧截图卡片
    shot = Image.open(SCREENSHOT).convert("RGB")
    card_w = 600
    card_h = int(shot.height * card_w / shot.width)
    shot = shot.resize((card_w, card_h), Image.LANCZOS)
    card_x, card_y = W - card_w - 44, (H - card_h) // 2 + 10

    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle(
        (card_x - 8, card_y + 10, card_x + card_w + 8, card_y + card_h + 22),
        radius=24,
        fill=(31, 35, 41, 60),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(24))
    img = Image.alpha_composite(img.convert("RGBA"), shadow).convert("RGB")

    mask = rounded_mask((card_w, card_h), 20)
    img.paste(shot, (card_x, card_y), mask)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        (card_x, card_y, card_x + card_w - 1, card_y + card_h - 1),
        radius=20,
        outline=BORDER,
        width=2,
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT, "PNG", optimize=True)
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes, {W}x{H})")


if __name__ == "__main__":
    main()
