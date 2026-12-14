"""Run the project-scoped Clipen editing MCP server."""

from __future__ import annotations

import argparse
from pathlib import Path

from clipen.editing import EditAgentRepository, EditAgentTools
from clipen.i18n import speaking
from clipen.projects import ProjectRepository

from .server import EditingMcpServer, run_stdio


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--projects-root", required=True)
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root")
    parser.add_argument("--asr-requirements")
    parser.add_argument("--language", default="zh-TW")
    # A designer of a new film's effects, given only these to make (comma-separated element ids).
    parser.add_argument("--effects")
    # Which turn of a new film this server serves; it lists only that turn's tools.
    parser.add_argument("--phase")
    arguments = parser.parse_args()
    # Tool messages read in the language of the person the AI works for.
    with speaking(arguments.language):
        return _serve(arguments)


def _serve(arguments: argparse.Namespace) -> int:
    projects = ProjectRepository(Path(arguments.projects_root))
    repository = EditAgentRepository(projects)
    tools = EditAgentTools(repository, arguments.project_id, arguments.run_id)
    if arguments.effects:
        tools.assigned_effects = frozenset(arguments.effects.split(","))
    setup = None
    if arguments.data_root and arguments.asr_requirements:
        from clipen.analysis.setup import ASRSetupManager

        setup = ASRSetupManager(Path(arguments.data_root), Path(arguments.asr_requirements))
        tools.local_data_root = Path(arguments.data_root)
        tools.transcriber_binding = setup.runtime_binding
        tools.asr_setup_manager = setup
    try:
        from clipen.editing.turn_tools import PHASE_TOOLS

        return run_stdio(EditingMcpServer(tools, PHASE_TOOLS.get(arguments.phase)))
    finally:
        tools.close_production()
        if setup:
            setup.close()


if __name__ == "__main__":
    raise SystemExit(main())
