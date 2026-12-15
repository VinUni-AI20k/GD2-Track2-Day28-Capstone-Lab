from fastapi import FastAPI

from routes.auth import router

app = FastAPI(title="Day 28 Agent API")
app.include_router(router)


@app.get("/health")
def health():
    return {"status": "ok"}
