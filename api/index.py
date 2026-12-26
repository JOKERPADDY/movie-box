import os
import sys

try:
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root_dir not in sys.path:
        sys.path.insert(0, root_dir)
    from main import app
except Exception as exc:
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    import traceback

    app = FastAPI()

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
    def catch_all_init_error(path: str):
        return JSONResponse(
            status_code=200,
            content={"init_error": str(exc), "traceback": traceback.format_exc()}
        )
