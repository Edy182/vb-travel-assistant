"""
Multi-provider search orchestrator.

Runs searches across all configured providers in PARALLEL and merges
results into a single list sorted by price. Each provider runs in its
own thread (Browser-use agents are async but we wrap them for thread
compatibility with the existing Flask app).

Usage:
    from providers.orchestrator import multi_provider_search
    results = multi_provider_search(quote_request, providers=["travelinn", "hoteldo"])
"""

import os
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed


def multi_provider_search(
    quote_request: dict,
    providers: list = None,
    max_results_per_provider: int = 15,
    on_provider_done=None,
) -> dict:
    """Search multiple providers in parallel and merge results.

    Args:
        quote_request: The standard quote request dict (destino, fechas, etc.)
        providers: List of provider names to search. Default: all available.
        max_results_per_provider: Max hotels per provider.

    Returns:
        {
            "source": "multi",
            "results": [...],   # merged, sorted by price
            "errors": [...],
            "providers_searched": ["travelinn", "hoteldo", ...],
            "search_time_seconds": 45.2,
        }
    """
    from providers.registry import PROVIDER_REGISTRY

    if providers is None:
        providers = list(PROVIDER_REGISTRY.keys())

    # Debug toggle: skip a provider entirely via env var. Set on Railway
    # like HOTELDO_DISABLED=1 to stop firing that scraper while iterating
    # on others. Saves ~$0.15 / minute per disabled agent-path provider
    # and shaves multi-provider search time. Tenant-level provider
    # selection is a separate (future) feature; this is dev-only.
    disabled = {
        name for name in PROVIDER_REGISTRY
        if os.getenv(f"{name.upper()}_DISABLED", "").strip().lower() in ("1", "true", "yes")
    }
    if disabled:
        skipped = sorted(disabled & set(providers))
        if skipped:
            print(f"[multi_search] disabled via env: {skipped}", flush=True)
            providers = [p for p in providers if p not in disabled]

    all_results = []
    all_errors = []
    t0 = time.time()

    def _run_provider(name):
        search_fn = PROVIDER_REGISTRY.get(name)
        if not search_fn:
            return name, [], [f"Unknown provider: {name}"]
        try:
            print(f"[multi_search] Starting {name}...", flush=True)
            t_start = time.time()
            result = search_fn(quote_request, max_results=max_results_per_provider)
            elapsed = time.time() - t_start
            results = result.get("results", [])
            errors = result.get("errors", [])
            raw_count = result.get("raw_count")
            # Tag each result with the source if not already set
            for r in results:
                if not r.get("supplier"):
                    r["supplier"] = name.capitalize()
            extra = f" (raw {raw_count})" if raw_count is not None else ""
            print(f"[multi_search] {name}: {len(results)} results{extra} in {elapsed:.1f}s", flush=True)
            return name, results, errors, raw_count
        except Exception as e:
            print(f"[multi_search] {name} FAILED: {e}", flush=True)
            traceback.print_exc()
            return name, [], [f"{name}: {str(e)[:200]}"], None

    # Run all providers in parallel. As each finishes, optionally invoke
    # on_provider_done so the caller can persist partial results and keep
    # the UI streaming (first results show as soon as fastest provider
    # returns, instead of waiting for all of them).
    provider_raw_counts = {}
    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        futures = {pool.submit(_run_provider, name): name for name in providers}
        for future in as_completed(futures):
            name, results, errors, raw_count = future.result()
            all_results.extend(results)
            all_errors.extend(errors)
            if raw_count is not None:
                provider_raw_counts[name] = raw_count
            if on_provider_done:
                try:
                    on_provider_done(name, results, errors, list(all_results), list(all_errors))
                except Exception as cb_err:
                    # Never let a callback failure break the search pipeline.
                    print(f"[multi_search] on_provider_done crashed for {name}: {cb_err}", flush=True)

    # Sort: matching-origin results first, then by price ascending.
    # origin_mismatch=True sorts BELOW origin_mismatch=False so a franchisee
    # scanning top-down always sees the cheapest correctly-routed option first.
    def _sort_key(r):
        price = (
            r.get("price_per_person") or
            r.get("price_total") or
            r.get("price_per_night") or
            999999
        )
        return (bool(r.get("origin_mismatch") or r.get("return_mismatch")), price)
    all_results.sort(key=_sort_key)

    total_time = time.time() - t0
    print(f"[multi_search] Done: {len(all_results)} results from {len(providers)} providers in {total_time:.1f}s", flush=True)

    return {
        "source": "multi" if len(providers) > 1 else (providers[0] if providers else "none"),
        "results": all_results,
        "errors": all_errors,
        "providers_searched": providers,
        "search_time_seconds": round(total_time, 1),
        "provider_raw_counts": provider_raw_counts,
    }
