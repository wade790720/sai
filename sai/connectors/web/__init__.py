"""Web page reading for Read-Now (RUNTIME-CHAT-002).

`fetch` is the only way Sai touches an arbitrary URL: public hosts only,
bounded in time, size and redirects. `extract` turns HTML into readable text
so a whole DOM never reaches a model.
"""

from sai.connectors.web.extract import ExtractedPage, extract_page
from sai.connectors.web.fetch import FetchError, FetchResult, SafeFetcher, check_url

__all__ = ["ExtractedPage", "FetchError", "FetchResult", "SafeFetcher", "check_url", "extract_page"]
