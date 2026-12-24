import asyncio

import requests

TIMEOUT_SECONDS = 15


async def fetch(url: str, method: str = "GET", timeout: float = TIMEOUT_SECONDS, **kwargs) -> requests.Response:
    """Sends a request without blocking other commands. Raises an exception for error responses."""
    response = await asyncio.to_thread(requests.request, method, url, timeout=timeout, **kwargs)
    response.raise_for_status()
    return response
