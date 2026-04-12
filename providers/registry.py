"""
Provider registry — maps provider names to their search functions.

Each provider module must expose a function with signature:
    def search(quote_request: dict, max_results: int = 5) -> dict

The returned dict must have:
    {"source": "provider_name", "results": [...], "errors": [...]}

Where each result follows the shape in providers/schema.py.
"""

# Import provider search functions as they're built.
# TravelInn uses the existing browser_agent.py (hand-coded Playwright).
# All others use Browser-use (AI-driven).


def _travelinn_search(quote_request, max_results=5):
    """Wrapper around the existing TravelInn scraper."""
    from browser_agent import search_travelinn
    return search_travelinn(quote_request, max_results=max_results)


def _hoteldo_search(quote_request, max_results=5):
    """HotelDO — hand-coded Playwright scraper (zero LLM cost)."""
    from providers.hoteldo_scraper import search_hoteldo_scraper
    return search_hoteldo_scraper(quote_request, max_results=max_results)


def _xiinbal_search(quote_request, max_results=5):
    """Xiinbal — hand-coded Playwright scraper (zero LLM cost)."""
    from providers.xiinbal_scraper import search_xiinbal
    return search_xiinbal(quote_request, max_results=max_results)

# Uncomment as each provider is built:
# def _expedia_search(quote_request, max_results=5):
#     from providers.expedia import search_expedia
#     return search_expedia(quote_request, max_results=max_results)

def _azabache_search(quote_request, max_results=5):
    """Azabache — hand-coded Playwright scraper (zero LLM cost)."""
    from providers.azabache_scraper import search_azabache
    return search_azabache(quote_request, max_results=max_results)


PROVIDER_REGISTRY = {
    "travelinn": _travelinn_search,
    "hoteldo": _hoteldo_search,
    "xiinbal": _xiinbal_search,
    "azabache": _azabache_search,
    # "expedia": _expedia_search,
}
