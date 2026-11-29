"""Command-line options of ``servicedeck-gui`` (kept free of Qt imports).

Man pages are generated from this parser at build time, where no display or GL
libraries are available.
"""

import argparse


def build_parser() -> argparse.ArgumentParser:
    """The `servicedeck-gui` argument parser."""
    parser = argparse.ArgumentParser(
        prog="servicedeck-gui",
        description="ServiceDeck 2.0 — PySide6 Desktop GUI Client",
    )
    parser.add_argument(
        "--url",
        type=str,
        default=None,
        help="Backend URL: unix:///path/api.sock or http://host:port "
        "(default: $SERVICEDECK_BACKEND_URL, else the per-user socket)",
    )
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    return build_parser().parse_args(argv)


__all__ = ["build_parser", "parse_args"]
