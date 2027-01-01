"""The captions read through once as a viewer would, over the pictures they stand on, before a film is delivered.

What gives a misheard line away is seldom in the line alone. It is a word nobody would say there, the same thing
written two ways a moment apart, a sound put down in characters that mean nothing. Clipen lays out what it knows of
every line and the AI, which reads languages and sees the picture, says of each whether it holds. One that does not
comes off the film and waits for the person, beside what the AI thinks was said.
"""

import json


def _path(tools):
    return tools.repository.projects.root / tools.project_id / f"caption-doubts-{tools.run_id}.json"


def utterance(cue):
    """What a line is told by however its shot is cut: the piece of recognised speech it comes from."""
    return f"{cue.get('source_revision_id')}:{cue.get('segment_id')}"


def doubts(tools):
    """Lines the AI read and did not believe: {utterance: {"guess": …, "because": …}}."""
    path = _path(tools)
    if path.is_symlink() or not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
