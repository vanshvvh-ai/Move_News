"""ALIP command-line entry point for Scikit-routed news scans."""

import argparse
import sys

from alip.core import pipeline_v2


def run(
    progress_callback=None,
    limit=None,
    mode="movement",
    export_classifier=False,
) -> dict:
    """Run the selected Scikit-routed pipeline mode."""
    return pipeline_v2.run(
        progress_callback=progress_callback,
        limit=limit,
        mode=mode,
        export_classifier=export_classifier,
    )


def _choose_mode() -> str:
    while True:
        try:
            answer = input("Choose scan mode: [news/movement] (default movement): ")
        except EOFError:
            return "movement"
        mode = answer.strip().lower()
        if not mode:
            return "movement"
        if mode in ("news", "movement"):
            return mode
        print("Please enter 'news' or 'movement'.")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=("news", "movement"),
        help="scan mode (prompted when omitted in an interactive terminal)",
    )
    parser.add_argument("--limit", type=int, help="limit candidates processed this run")
    parser.add_argument(
        "--export-classifier",
        action="store_true",
        help="write classifier decisions to a local CSV in exports/",
    )
    args = parser.parse_args(argv)

    mode = args.mode
    if mode is None:
        mode = _choose_mode() if sys.stdin.isatty() else "movement"
    run(
        limit=args.limit,
        mode=mode,
        export_classifier=args.export_classifier,
    )


if __name__ == "__main__":
    main()
