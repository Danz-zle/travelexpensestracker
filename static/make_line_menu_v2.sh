#!/bin/sh
# Renders static/line_menu_v2.html to static/line_menu_v2.png (2500x843)
# with headless Chrome. Run from the repository root:
#   sh static/make_line_menu_v2.sh
google-chrome --headless=new --no-sandbox --disable-gpu --hide-scrollbars \
  --force-device-scale-factor=1 --window-size=2500,843 \
  --screenshot="$PWD/static/line_menu_v2.png" "file://$PWD/static/line_menu_v2.html"
