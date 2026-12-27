"""Lightweight entry point for the installed command and python -m."""

import sys


def main(argv: list[str] | None = None) -> None:
    """Only load the full CLI for commands that need its parsers."""
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in ("-V", "--version"):
        from . import __version__

        print(__version__)
    elif args == ["version"]:
        from .shared.build_info import version_report

        print(version_report())
    else:
        from .cli import main as dispatch

        dispatch(args)


if __name__ == "__main__":
    main()
