"""python run.py  ->  starts Relay on http://localhost:8000 (API + built frontend)."""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:get_app", factory=True, host=os.environ.get("HOST", "127.0.0.1"),
                port=int(os.environ.get("PORT", "8000")), log_level="info")
