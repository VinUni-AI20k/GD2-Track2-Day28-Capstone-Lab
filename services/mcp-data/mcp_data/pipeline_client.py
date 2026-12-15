import httpx


class Pipeline:
    def __init__(self, settings):
        self.client = httpx.AsyncClient(
            base_url=settings.pipeline_url, timeout=15, trust_env=False,
            headers={"Authorization": "Bearer " + settings.pipeline_token.get_secret_value()},
        )

    async def get(self, path, **params):
        response = await self.client.get(path, params=params)
        response.raise_for_status()
        return response.json()
