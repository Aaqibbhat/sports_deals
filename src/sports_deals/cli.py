"""Command line. `uv run sports-deals` is the hand-in command."""

from __future__ import annotations

import argparse

from sports_deals.pipeline import run_pipeline


def main(argv: list[str] | None = None) -> None:
    """Dispatch sports-deals CLI commands."""
    parser = argparse.ArgumentParser(prog="sports-deals")
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=["run", "serve", "scheduler", "purge-data", "reset-admin"],
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Refetch known URLs and the last day of RSS. Skip Tavily.",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--once",
        action="store_true",
        help="With scheduler, run due jobs once and exit.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Do not show the fetch progress bar on stderr.",
    )
    parser.add_argument(
        "--brand",
        action="append",
        dest="brands",
        help="Limit the run to this legal name. Repeat for more than one brand.",
    )
    args = parser.parse_args(argv)
    if args.command == "reset-admin":
        from sports_deals.store import reset_admin_login

        reset_admin_login()
        print(
            "admin@localhost has role admin. "
            "Password is SPORTS_DEALS_ADMIN_PASSWORD in .env, or changeme if unset."
        )
        return
    if args.command == "purge-data":
        from sports_deals.data_reset import purge_dataset

        removed = purge_dataset()
        if removed:
            print("Removed:")
            for path in removed:
                print(f"  {path}")
        print(
            "Dataset cleared. Users and schedules were kept. "
            "Restart the API if it was running so it sees the empty deals tables."
        )
        return
    if args.command == "serve":
        import uvicorn

        from sports_deals.scheduler import start_loop

        start_loop()
        uvicorn.run("sports_deals.api:app", host=args.host, port=args.port, reload=False)
        return
    if args.command == "scheduler":
        _scheduler(once=args.once)
        return
    if args.brands:
        from sports_deals.registry import load_registry

        known = {brand.legal_name for brand in load_registry().brands}
        unknown = [name for name in args.brands if name not in known]
        if unknown:
            parser.error("Unknown brand: " + ", ".join(unknown))
    summary = run_pipeline(
        refresh=args.refresh,
        brands=args.brands,
        show_progress=not args.quiet,
    )
    print(
        f"{summary['status']}: {summary['verified']} verified of {summary['claims']} claims. "
        f"Estimated USD {summary['cost']['estimated_usd']}."
    )


def _scheduler(once: bool) -> None:
    """Run the refresh cron loop or a single due tick."""
    from sports_deals.scheduler import run_due, start_loop

    if once:
        fired = run_due()
        if fired:
            print(f"Refresh ran for {', '.join(fired)}.")
        else:
            print("No refresh is due.")
        return
    print("Refresh cron is running. Change the time from Settings.")
    start_loop()
    threading_wait()


def threading_wait() -> None:
    """Block the main thread while the cron daemon runs."""
    import threading

    threading.Event().wait()


if __name__ == "__main__":
    main()
