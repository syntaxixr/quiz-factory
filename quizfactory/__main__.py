import os

import uvicorn

from .app import create_app

if __name__ == "__main__":
    port = int(os.getenv("PORT", "8090"))
    print(f"Фабрика опросников: http://127.0.0.1:{port}")
    uvicorn.run(create_app(), host=os.getenv("HOST", "127.0.0.1"), port=port, log_level="warning")
