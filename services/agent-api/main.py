from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from routes.chat import lifespan, router as chat_router

from routes.auth import router
from routes.tools import router as tools_router

app = FastAPI(title="Day 28 Agent API", lifespan=lifespan)
app.include_router(chat_router)
app.include_router(router)
app.include_router(tools_router)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
