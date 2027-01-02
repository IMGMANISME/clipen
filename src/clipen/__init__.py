"""Clipen product package."""

__version__ = "1.1.13"

from clipen import in_use as _in_use  # noqa: E402
from clipen import programs as _programs  # noqa: E402

_programs.settle()
_in_use.settle()

from clipen import trial  # noqa: E402 - it reads the version above

trial.leave_out()
