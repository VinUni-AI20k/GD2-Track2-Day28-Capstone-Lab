import httpx

# Research tasks have the same document visibility as viewer (TEAM-INTERFACES).
VISIBLE = {
    "viewer": ["viewer"],
    "research": ["viewer"],
    "analyst": ["viewer", "analyst"],
    "admin": ["viewer", "analyst", "admin"],
}


def document_filter(role, **criteria):
    must = [{"key": "min_role", "match": {"any": VISIBLE[role]}}]
    for field, value in criteria.items():
        if value is not None:
            must.append({"key": field, "match": {"value": value}})
    return {"must": must}


class Documents:
    def __init__(self, settings):
        self.embedding = httpx.AsyncClient(
            base_url=settings.litellm_url, trust_env=False, timeout=60,
            headers={"Authorization": "Bearer " + settings.knowledge_llm_key.get_secret_value()},
        )
        self.qdrant = httpx.AsyncClient(
            base_url=settings.qdrant_url, trust_env=False, timeout=15,
            headers={"api-key": settings.qdrant_api_key.get_secret_value()},
        )

    async def points(self, operation, **body):
        response = await self.qdrant.post(
            f"/collections/docs/points/{operation}",
            json={"with_payload": True, "with_vector": False, **body},
        )
        response.raise_for_status()
        return response.json()["result"]["points"]

    async def search(self, role, query, top_k, category):
        response = await self.embedding.post(
            "/v1/embeddings", json={"model": "embed", "input": [query]},
        )
        response.raise_for_status()
        vector = response.json()["data"][0]["embedding"]
        if len(vector) != 384:
            raise ValueError("Embedding phải có 384 chiều")
        points = await self.points("query", query=vector, limit=top_k,
                                   filter=document_filter(role, category=category))
        return {"documents": [{**p["payload"], "score": p["score"]} for p in points]}

    async def get(self, role, doc_id):
        points = await self.points("scroll", limit=1,
                                   filter=document_filter(role, doc_id=doc_id))
        if not points:
            raise ValueError("Không tìm thấy tài liệu trong phạm vi được phép")
        return points[0]["payload"]
