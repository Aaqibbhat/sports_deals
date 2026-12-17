"""Stage names from the plan. The hand-in command calls the same functions."""

from __future__ import annotations

from sports_deals.pipeline import run_pipeline


def run_brand_batch(refresh: bool = False) -> dict:
    """Run the hand-in pipeline, optionally as a Prefect flow."""
    return run_pipeline(refresh=refresh)


def main() -> None:
    """Entry point that uses Prefect when installed."""
    try:
        from prefect import flow
    except ImportError:
        run_brand_batch()
        return

    @flow(name="run_brand_batch")
    def _flow(refresh: bool = False) -> dict:
        """Prefect entrypoint that delegates to run_brand_batch."""
        return run_brand_batch(refresh=refresh)

    _flow()
