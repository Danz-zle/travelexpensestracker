#!/bin/sh
# Renders the LINE rich menu picture version 3 (dark theme; 3 Dec 2026:
# 比價 became 換算・比價) from static/line_menu_v3.html to
# static/line_menu_v3.jpg (2500x843, JPEG: LINE's limit is 1 MB).
# Run from the repository root: sh static/make_line_menu_v3.sh
google-chrome --headless=new --no-sandbox --disable-gpu --hide-scrollbars \
  --force-device-scale-factor=1 --window-size=2500,843 \
  --screenshot=/tmp/line_menu_v3.png "file://$PWD/static/line_menu_v3.html#dark"
python3 -c "from PIL import Image; Image.open('/tmp/line_menu_v3.png').convert('RGB').save('static/line_menu_v3.jpg', quality=92, optimize=True)"
