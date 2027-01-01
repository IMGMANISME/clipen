"""Local speech recognition, and what is measured of footage and films."""

from .audio import AudioPreparationError, PreparedAudio, inspect_normalized_audio
from .setup import ASRSetupError, ASRSetupManager, ASRSetupState, ASRSetupStatus
from .storage import PreparationRepository
from .transcription import (
    LocalModelSnapshot,
    LocalSpeechAdapter,
    TranscriptionError,
    TranscriptionResult,
    TranscriptSegment,
    TranscriptWord,
    hash_model_directory,
)

__all__ = [
    "ASRSetupError",
    "ASRSetupManager",
    "ASRSetupState",
    "ASRSetupStatus",
    "AudioPreparationError",
    "LocalModelSnapshot",
    "LocalSpeechAdapter",
    "PreparationRepository",
    "PreparedAudio",
    "TranscriptSegment",
    "TranscriptWord",
    "TranscriptionError",
    "TranscriptionResult",
    "hash_model_directory",
    "inspect_normalized_audio",
]
