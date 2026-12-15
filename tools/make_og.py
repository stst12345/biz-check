#!/usr/bin/env python3
"""og:image (1200×630) 생성 — 사업자 안심체크.

실행: python3 tools/make_og.py
"""
import pathlib

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
FONT = "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf"
FONT_BOLD = "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Bold.ttf"
W, H = 1200, 630
NAVY = (16, 35, 63)
NAVY2 = (27, 58, 99)
INK = (255, 255, 255)
MUTED = (176, 196, 222)
GREEN = (74, 210, 165)
BLUE_SOFT = (147, 197, 253)


def font(size, bold=False):
    path = FONT_BOLD if bold and pathlib.Path(FONT_BOLD).exists() else FONT
    return ImageFont.truetype(path, size)


def grad():
    img = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        c = tuple(int(NAVY[i] + (NAVY2[i] - NAVY[i]) * t) for i in range(3))
        d.line([(0, y), (W, y)], fill=c)
    return img


def main():
    img = grad()
    d = ImageDraw.Draw(img)

    # 브랜드 배지
    d.rounded_rectangle([72, 66, 396, 118], radius=26, fill=(38, 66, 108))
    d.ellipse([88, 80, 116, 108], fill=GREEN)
    d.text((130, 82), "사업자 안심체크", font=font(26, True), fill=INK)

    # 헤드라인
    d.text((72, 168), "거래 전 10초,", font=font(62, True), fill=INK)
    d.text((72, 246), "사업자 상태부터", font=font(62, True), fill=INK)
    d.text((72, 324), "지원금까지", font=font(62, True), fill=GREEN)

    # 설명
    d.text((76, 424), "국세청 사업자등록정보 상태조회 · 2026 정부지원금 매칭",
           font=font(28), fill=MUTED)

    # 체크 카드 (흰 카드 + 남색 글씨)
    d.rounded_rectangle([760, 168, 1128, 452], radius=22, fill=(247, 249, 253))
    d.text((792, 196), "사업자등록번호", font=font(22), fill=(93, 107, 128))
    d.text((792, 228), "124-81-00998", font=font(34, True), fill=NAVY)
    d.rounded_rectangle([792, 292, 1096, 352], radius=14, fill=GREEN)
    d.text((812, 308), "계속사업자", font=font(28, True), fill=(9, 46, 37))
    d.text((792, 372), "과세유형  부가가치세 일반과세자", font=font(21), fill=(37, 99, 235))
    d.text((792, 404), "국세청 공공데이터 실시간 조회", font=font(21), fill=(93, 107, 128))

    # 푸터
    d.line([(72, 540), (1128, 540)], fill=(255, 255, 255, 40), width=1)
    d.text((72, 560), "biz.1yeol.com", font=font(24, True), fill=INK)
    d.text((980, 560), "무료 · 회원가입 없음", font=font(22), fill=MUTED)

    out = ROOT / "og-image.png"
    img.save(out, optimize=True)
    print(f"saved {out} ({out.stat().st_size:,}B, {W}×{H})")


if __name__ == "__main__":
    main()
