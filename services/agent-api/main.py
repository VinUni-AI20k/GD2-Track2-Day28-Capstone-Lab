from fastapi import FastAPI

from routes.auth import router
from routes.tools import router as tools_router

app = FastAPI(title="Day 28 Agent API")
app.include_router(router)
app.include_router(tools_router)


@app.get("/health")
def health():
    return {"status": "ok"}
