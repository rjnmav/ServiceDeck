"""Generate man pages and shell completions from the real argument parsers.

Run at package build time with the staged runtime plus the build-only tools
(``argparse-manpage``, ``shtab``) on ``PYTHONPATH``::

    python gen_docs.py OUTPUT_ROOT

Writes ``usr/share/man/man1/*.1.gz`` and bash/zsh/fish completions under OUTPUT_ROOT.
"""

from __future__ import annotations

import argparse
import gzip
import sys
from collections.abc import Callable
from pathlib import Path

import shtab
from argparse_manpage.manpage import Manpage

from servicedeck import __version__
from servicedeck.app_info import HOMEPAGE_URL

#: One-line summaries for the man pages' NAME sections (``whatis``).
SUMMARIES = {
    "servicedeck": "manage systemd services on this computer and remote servers",
    "servicedeck-gui": "ServiceDeck desktop application",
    "servicedeck-backend": "per-user ServiceDeck background service",
    "servicedeck-remote": "ServiceDeck agent run on remote hosts over SSH",
}


def _parsers() -> dict[str, Callable[[], argparse.ArgumentParser]]:
    from servicedeck.backend.main import build_parser as backend_parser
    from servicedeck.cli import build_parser as cli_parser
    from servicedeck.gui.args import build_parser as gui_parser
    from servicedeck.remote_agent.main import build_parser as remote_parser

    return {
        "servicedeck": cli_parser,
        "servicedeck-gui": gui_parser,
        "servicedeck-backend": backend_parser,
        "servicedeck-remote": remote_parser,
    }


def write_man_page(name: str, parser: argparse.ArgumentParser, out_dir: Path) -> Path:
    parser.prog = name
    page = Manpage(
        parser,
        _data={
            "version": __version__,
            "url": HOMEPAGE_URL,
            "project_name": "ServiceDeck",
            "description": SUMMARIES[name],
        },
    )
    target = out_dir / f"{name}.1.gz"
    # A line starting with ' or . would be read as a roff request: escape it with \&.
    text = "\n".join(
        f"\\&{line}" if line.startswith("'") else line for line in str(page).splitlines()
    )
    with gzip.GzipFile(target, "wb", mtime=0) as handle:  # mtime 0: reproducible builds
        handle.write((text + "\n").encode("utf-8"))
    return target


def write_completions(name: str, parser: argparse.ArgumentParser, root: Path) -> None:
    targets = {
        "bash": root / "usr/share/bash-completion/completions" / name,
        "zsh": root / "usr/share/zsh/vendor-completions" / f"_{name}",
    }
    for shell, target in targets.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(shtab.complete(parser, shell=shell), encoding="utf-8")


def main(argv: list[str]) -> int:
    root = Path(argv[1])
    man_dir = root / "usr/share/man/man1"
    man_dir.mkdir(parents=True, exist_ok=True)
    for name, factory in _parsers().items():
        write_man_page(name, factory(), man_dir)
        if name == "servicedeck":
            write_completions(name, factory(), root)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
