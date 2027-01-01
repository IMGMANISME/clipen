"""The MCP server of one film: the tools of a table (table.py), over one folder and nothing else."""

from __future__ import annotations

import argparse
import signal
import sys

from clipen import errorlog, trial
from clipen.i18n import speaking
from clipen.mcp_editing import EditingMcpServer, run_stdio

from . import drawing
from .table import Table, listed


class FilmMcpServer(EditingMcpServer):
    def __init__(self, table):
        super().__init__(table, listed(), "clipen-film", "Start with see_footage and end with hand_over.")


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--folder", required=True)
    parser.add_argument("--language", default="zh-TW")
    parser.add_argument("--set", action="append", default=[])
    parser.add_argument("--room")
    arguments = parser.parse_args()
    trial.taken_by_the_tools(arguments.set)
    drawing.ROOM = arguments.room
    # Whoever started this may end it with a signal; what it is still making has to end with it.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    table = Table(arguments.folder)
    errorlog.listener = table.broke
    try:
        with speaking(arguments.language):
            return run_stdio(FilmMcpServer(table))
    finally:
        table.close()


if __name__ == "__main__":
    raise SystemExit(main())
