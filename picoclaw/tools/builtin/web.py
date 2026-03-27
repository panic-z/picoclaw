import httpx

from picoclaw.tools.decorator import tool
from picoclaw.tools.base import SafetyLevel


@tool(safety=SafetyLevel.SAFE)
def fetch_url(url: str, timeout: int = 30) -> str:
    """Fetch content from a URL."""
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
            return response.text[:50000]
    except httpx.TimeoutException:
        return f"Error: Request timed out after {timeout} seconds"
    except httpx.HTTPStatusError as e:
        return f"Error: HTTP {e.response.status_code}"
    except Exception as e:
        return f"Error fetching URL: {e}"


@tool(safety=SafetyLevel.SAFE)
def web_search(query: str) -> str:
    """Search the web for information. (Placeholder - not implemented)"""
    return f"Web search is a placeholder. Query: {query}\nTo implement, integrate with a search API."
