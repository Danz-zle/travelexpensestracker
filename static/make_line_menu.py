# Draws static/line_menu.png (LINE rich menu, 2500x843). Run: python3 static/make_line_menu.py
# Needs Pillow and the Noto Sans CJK fonts; run from the repository root.
from PIL import Image, ImageDraw, ImageFont
W, H = 2500, 843
FONT = '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'
FONT_R = '/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc'
big = ImageFont.truetype(FONT, 96, index=3)
small = ImageFont.truetype(FONT_R, 40, index=3)
img = Image.new('RGB', (W, H), '#F4EFE8')
d = ImageDraw.Draw(img)
tiles = [
    ("今天", "TODAY", "#1F8A70", "calendar"),
    ("本趟", "THIS TRIP", "#E07A3F", "suitcase"),
    ("本月", "THIS MONTH", "#4C5FD5", "chart"),
    ("最近", "RECENT", "#5B6770", "list"),
    ("比價", "PRICE CHECK", "#D1495B", "search"),
    ("說明", "HELP", "#B8862B", "help"),
]
cols, rows = 3, 2
cw, rh = W / cols, H / rows
m = 16
def icon(kind, cx, cy, r, color):
    d.ellipse([cx-r, cy-r, cx+r, cy+r], fill=color)
    w = 'white'; s = r*0.5; lw = 9
    if kind == "calendar":
        d.rounded_rectangle([cx-s, cy-s*0.8, cx+s, cy+s], 10, outline=w, width=lw)
        d.line([cx-s, cy-s*0.3, cx+s, cy-s*0.3], fill=w, width=lw)
        for dx in (-s*0.5, s*0.5): d.line([cx+dx, cy-s*1.1, cx+dx, cy-s*0.6], fill=w, width=lw)
        d.ellipse([cx-12, cy+s*0.25-12, cx+12, cy+s*0.25+12], fill=w)
    if kind == "suitcase":
        d.rounded_rectangle([cx-s*1.05, cy-s*0.55, cx+s*1.05, cy+s*0.95], 14, outline=w, width=lw)
        d.rounded_rectangle([cx-s*0.4, cy-s*1.0, cx+s*0.4, cy-s*0.55], 8, outline=w, width=lw)
        d.line([cx-s*1.05, cy+s*0.15, cx+s*1.05, cy+s*0.15], fill=w, width=lw)
    if kind == "chart":
        for i, hgt in enumerate((0.6, 1.2, 0.9)):
            x = cx - s*0.9 + i*s*0.9
            d.rounded_rectangle([x-16, cy+s*0.95-hgt*s*1.4, x+16, cy+s*0.95], 6, fill=w)
    if kind == "list":
        for i in range(3):
            y = cy - s*0.7 + i*s*0.7
            d.ellipse([cx-s-10, y-10, cx-s+10, y+10], fill=w)
            d.line([cx-s*0.5, y, cx+s, y], fill=w, width=lw)
    if kind == "search":
        rr = s*0.65
        d.ellipse([cx-s*0.3-rr, cy-s*0.3-rr, cx-s*0.3+rr, cy-s*0.3+rr], outline=w, width=lw+2)
        d.line([cx+s*0.2, cy+s*0.2, cx+s*0.9, cy+s*0.9], fill=w, width=lw+6)
    if kind == "help":
        f = ImageFont.truetype(FONT, int(r*1.1), index=3)
        d.text((cx, cy+4), "?", font=f, fill=w, anchor="mm")
for i, (zh, en, color, kind) in enumerate(tiles):
    c, rr = i % cols, i // cols
    x0, y0 = c*cw + m, rr*rh + m
    x1, y1 = (c+1)*cw - m, (rr+1)*rh - m
    d.rounded_rectangle([x0, y0, x1, y1], 36, fill='white')
    cx = x0 + 150; cy = (y0+y1)/2
    icon(kind, cx, cy, 92, color)
    d.text((cx + 150, cy - 26), zh, font=big, fill='#22262A', anchor="lm")
    d.text((cx + 152, cy + 66), en, font=small, fill='#8A9097', anchor="lm")
img.save('static/line_menu.png', optimize=True)
import os; print(os.path.getsize('static/line_menu.png'), 'bytes')
