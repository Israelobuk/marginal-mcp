"""Command-line interface for Marginal."""

from argparse import ArgumentParser
from importlib.metadata import version


def main() -> None:
    """Display package information."""
    parser = ArgumentParser(prog="marginal", description="Local-first benchmarking.")
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version('marginal-mcp')}"
    )
    parser.parse_args()
    parser.print_help()


if __name__ == "__main__":
    main()
