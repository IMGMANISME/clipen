"""The tools each turn of a new film is given.

Every tool's description and schema is sent to the AI with every single tool call it makes, so a turn
that carries all of them re-reads about 70 000 characters of tool documentation hundreds of times
(tests 14–16: roughly a third of a new film's usage). Each turn gets only the tools its job needs;
a revision of an existing film keeps every tool.
"""

from .effect_plan import DESIGNER_TOOLS, PLANNER_TOOLS

# Reading where the run stands and the Skills: every turn needs these.
_COMMON = frozenset(
    {
        "get_edit_status",
        "list_editing_tools",
        "list_production_skills",
        "read_production_skill",
        "read_story_plan",
        "inspect_sequence",
        "read_mutation_receipt",
    }
)
# Looking at footage and its sound, and finding speech in it.
_FOOTAGE = frozenset(
    {
        "list_source_media",
        "search_source_dialogue",
        "register_source_range",
        "sample_source",
        "inspect_candidates",
        "extract_audio",
        "transcribe_source_range",
        "align_source_speech",
        "read_evidence_job",
        "retry_evidence_job",
        "cancel_evidence_job",
        "prepare_local_speech",
        "list_transcripts",
        "list_audio_assets",
        "inspect_audio",
    }
)

PHASE_TOOLS = {
    "screen": _COMMON | _FOOTAGE | {"survey_source_media", "record_story_plan"},
    "cut": _COMMON
    | _FOOTAGE
    | {
        "record_story_plan",
        "plan_episode",
        "inspect_cut",
        "inspect_clip",
        "inspect_pacing",
        "search_media",
        "replace_sequence",
        "insert_clip",
        "trim_clip",
        "split_clip",
        "reorder_clips",
        "remove_item",
        "replace_clip_source",
        "set_clip_effect",
        "remove_clip_effect",
        "set_color_grade",
        "set_mosaic",
        "set_fade",
        "set_transition",
        "set_source_audio",
        "place_audio",
        "remove_audio",
        "search_music",
        "revise_source_speech",
        "set_caption_design",
        "replace_subtitles",
        "get_font",
        "validate_sequence",
        "undo_revision",
        "restore_revision",
    },
    "plan": _COMMON | PLANNER_TOOLS,
    "design": _COMMON | DESIGNER_TOOLS,
    "finish": _COMMON
    | {
        "read_effect_plan",
        "render_preview",
        "inspect_preview",
        "cancel_preview",
        "inspect_mix",
        "validate_sequence",
        "review_cut",
        "finish_edit",
        "export_edit",
        "get_edit_history",
        "sample_source",
        "inspect_cut",
        "inspect_clip",
        "list_program_components",
        "add_custom_component",
        "update_custom_component",
        "remove_program_component",
        "prepare_local_cutout",
        "get_font",
        "set_clip_effect",
        "remove_clip_effect",
        "set_source_audio",
        "place_audio",
        "set_fade",
        "set_transition",
        # Enough to fix what film_checks measure: a film too long, a shot held too long, a stretch of black.
        "trim_clip",
        "split_clip",
        "remove_item",
        "undo_revision",
        "restore_revision",
        # What references/delivery.md asks of muted or uncaptioned speech: bring the voice back and caption
        # it, transcribing the range when it has no transcript yet, or keep it muted and record why.
        "list_transcripts",
        "replace_subtitles",
        "set_caption_design",
        "prepare_local_speech",
        "register_source_range",
        "transcribe_source_range",
        "read_evidence_job",
        "record_story_plan",
    },
}
