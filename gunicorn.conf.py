# Read automatically by "gunicorn app:app" (Render start command).
#
# A photo or voice message needs a file download, a Gemini call and
# Google Sheets calls in one webhook request. gunicorn's default limit
# of 30 s could stop the worker in the middle of that, so allow 60 s.
# Everything else is unchanged (one sync worker, as before).
timeout = 60
