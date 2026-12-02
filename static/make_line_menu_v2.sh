#!/bin/sh
# Renders the LINE rich menu picture (dark theme, chosen by the owner on
# 2 Dec 2026) from static/line_menu_v2.html to static/line_menu_v2.jpg
# (2500x843, JPEG because the PNG is over LINE's 1 MB limit).
# Run from the repository root: sh static/make_line_menu_v2.sh
google-chrome --headless=new --no-sandbox --disable-gpu --hide-scrollbars \
  --force-device-scale-factor=1 --window-size=2500,843 \
  --screenshot=/tmp/line_menu_v2.png "file://$PWD/static/line_menu_v2.html#dark"
python3 -c "from PIL import Image; Image.open('/tmp/line_menu_v2.png').convert('RGB').save('static/line_menu_v2.jpg', quality=92, optimize=True)"
