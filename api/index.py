import os
import sys

root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from scraper.app import app

@app.middleware("http")
async def strip_vercel_prefix_middleware(request, call_next):
    path = request.scope.get("path", "")
    if path.startswith("/api/index"):
        request.scope["path"] = path[10:] or "/"
    elif path.startswith("/api") and not path.startswith("/api/v1"):
        request.scope["path"] = path[4:] or "/"
    return await call_next(request)
