"""Discoverable contracts for the agent's production tools, shared by MCP and dispatch."""

import json

from jsonschema import Draft202012Validator

from clipen.music_vocabulary import MUSIC_TAGS
from clipen.projects import ProjectError


def schema(name, description, properties=None, required=None):
    properties = properties or {}
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": list(properties if required is None else required),
            "additionalProperties": False,
        },
    }


ID = {"type": "string", "minLength": 1, "maxLength": 160}
TEXT = {"type": "string", "minLength": 1, "maxLength": 500}
FRAME = {"type": "integer", "minimum": 0, "maximum": 108000}
LENGTH = {"type": "integer", "minimum": 1, "maximum": 108000}
UNIT = {"type": "number", "minimum": 0, "maximum": 1}
GAIN = {"type": "number", "minimum": -60, "maximum": 12}
SPAN = {"start_frame": FRAME, "duration_frames": LENGTH}
SUMMARY = {"summary": TEXT}
# A translated caption is one line a viewer reads while the sentence is spoken.
TRANSLATION_MAX_CHARS = 48
RECT = {
    **SPAN,
    "x": UNIT,
    "y": UNIT,
    "width": {"type": "number", "exclusiveMinimum": 0, "maximum": 1},
    "height": {"type": "number", "exclusiveMinimum": 0, "maximum": 1},
    "block_size": {"type": "integer", "minimum": 4, "maximum": 96},
}
EXTRA_TOOLS = (
    schema("list_editing_tools", "Read production limits and explicitly unsupported capabilities."),
    schema(
        "search_source_dialogue",
        "Search all current source transcripts before choosing clips. Empty query browses complete utterances. Includes adjacent speech for context; inspect actual footage before inferring events.",
        {
            "query": {"type": "string", "maxLength": 120},
            "version_id": ID,
            "include_drafts": {"type": "boolean"},
            "offset": {"type": "integer", "minimum": 0, "maximum": 100000},
            "limit": {"type": "integer", "minimum": 1, "maximum": 30},
        },
        [],
    ),
    schema(
        "list_source_media",
        "Page through all currently inventoried source streams, including material absent from earlier candidate selection. Never copies reference footage.",
        {
            "offset": {"type": "integer", "minimum": 0, "maximum": 100000},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50},
        },
        [],
    ),
    schema(
        "survey_source_media",
        "Screen the entire video inventory before choosing first-cut shots. Each page lays out many sources: frames where each picture changes (more for longer footage), the silent or very loud stretches of its sound, and what people say (a local speech-recognition draft, prepared in the background). Follow next_offset. Sources not prepared yet show three frames and no sound or speech.",
        {"offset": {"type": "integer", "minimum": 0, "maximum": 10000}},
        [],
    ),
    schema(
        "register_source_range",
        "Create executable candidates anywhere inside inventoried source streams, up to 12 per call: register every range you want from a screening pass in one call. Record observations as model-authored evidence, not verified transcript.",
        {
            "ranges": {
                "type": "array",
                "minItems": 1,
                "maxItems": 12,
                "items": {
                    "type": "object",
                    "properties": {
                        "version_id": ID,
                        "stream_index": {"type": "integer", "minimum": 0, "maximum": 4096},
                        "start_offset_seconds": {"type": "number", "minimum": 0},
                        "duration_seconds": {"type": "number", "exclusiveMinimum": 0, "maximum": 3600},
                        "description": TEXT,
                    },
                    "required": [
                        "version_id",
                        "stream_index",
                        "start_offset_seconds",
                        "duration_seconds",
                        "description",
                    ],
                    "additionalProperties": False,
                },
            }
        },
    ),
    schema(
        "record_story_plan",
        "Persist the agent-authored story plan and uncertainties against real candidates; this does not pretend the user confirmed the new treatment.",
        {
            "intent": TEXT,
            "sections": {
                "type": "array",
                "minItems": 1,
                "maxItems": 30,
                "items": {
                    "type": "object",
                    "properties": {
                        "purpose": TEXT,
                        "candidate_ids": {"type": "array", "items": ID, "maxItems": 30},
                        "treatment": TEXT,
                        "seconds": {
                            "type": "number",
                            "minimum": 0.5,
                            "maximum": 600,
                            "description": "Estimated length of this section in the film. A new film needs it on every section.",
                        },
                        "visual_moment": {
                            **TEXT,
                            "description": "The designed visual moment(s) this section gets and where. A new film needs it on every section.",
                        },
                    },
                    "required": ["purpose", "candidate_ids", "treatment"],
                    "additionalProperties": False,
                },
            },
            "uncertainties": {"type": "array", "items": TEXT, "maxItems": 30},
            "ending": {
                **TEXT,
                "description": "The picture the film ends on and why it stays with the viewer. A new film needs it.",
            },
            "deviations": {
                "type": "array",
                "maxItems": 10,
                "description": "Defaults of the Skill this film departs from on purpose (film_checks names: duration, opening, ending, gap, black, long_shot, uncaptioned_speech, muted_speech), each with its reason.",
                "items": {
                    "type": "object",
                    "properties": {
                        "default": {
                            "type": "string",
                            "enum": [
                                "duration",
                                "opening",
                                "ending",
                                "gap",
                                "black",
                                "long_shot",
                                "uncaptioned_speech",
                                "muted_speech",
                            ],
                        },
                        "reason": TEXT,
                    },
                    "required": ["default", "reason"],
                    "additionalProperties": False,
                },
            },
            "music": {
                **TEXT,
                "description": "When the film has music: which part of the song carries it (song seconds, from inspect_audio sections) and how the film uses it.",
            },
            "moments": {
                "type": "array",
                "maxItems": 12,
                "description": "Moments the film's design builds on, each with its idea and the reason it exists. Leave empty only when the user asked for no graphic design.",
                "items": {
                    "type": "object",
                    "properties": {
                        "moment": {**TEXT, "description": "When it happens and what is on screen before and after."},
                        "idea": {**TEXT, "description": "What the viewer sees, in any technique."},
                        "reason": {**TEXT, "description": "What the viewer should understand or feel because of it."},
                        "footage_integration": {
                            **TEXT,
                            "description": "For an effect tied to the footage, name the actual edge, motion or material that drives it, the before/after shots and what must line up.",
                        },
                    },
                    "required": ["moment", "idea", "reason"],
                    "additionalProperties": False,
                },
            },
            "genre": {
                "type": "string",
                "minLength": 1,
                "maxLength": 500,
                "description": "What kind of video this is and how it is structured, written so another film of the same kind could follow it.",
            },
            "style": {
                "type": "string",
                "minLength": 1,
                "maxLength": 500,
                "description": "The film's look and feel: type, colour, graphics, captions, pacing and sound, written so it can be reproduced.",
            },
            "cut_comparison": {
                "type": "object",
                "description": "Before assembling a new film, compare two viable ways to open and develop it using actual footage. Carry this into later versions of the story plan.",
                "oneOf": [
                    {
                        "properties": {
                            "options": {
                                "type": "array",
                                "minItems": 2,
                                "maxItems": 2,
                                "uniqueItems": True,
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "opening": TEXT,
                                        "development": TEXT,
                                        "candidate_ids": {
                                            "type": "array",
                                            "items": ID,
                                            "minItems": 1,
                                            "maxItems": 12,
                                            "uniqueItems": True,
                                        },
                                    },
                                    "required": ["opening", "development", "candidate_ids"],
                                    "additionalProperties": False,
                                },
                            },
                            "selected": {"type": "integer", "minimum": 0, "maximum": 1},
                            "reason": {
                                **TEXT,
                                "description": "Why the selected version serves this viewer better, and what the other one would give up.",
                            },
                        },
                        "required": ["options", "selected", "reason"],
                        "additionalProperties": False,
                    },
                    {
                        "properties": {
                            "constraint": {
                                **TEXT,
                                "description": "The specific footage or brief constraint that leaves only one viable treatment.",
                            },
                        },
                        "required": ["constraint"],
                        "additionalProperties": False,
                    },
                ],
            },
        },
        ["intent", "sections", "uncertainties", "moments"],
    ),
    schema(
        "read_story_plan",
        "Read the last model-authored story plan for this run; the confirmed user intent remains separately available.",
    ),
    schema(
        "plan_episode",
        "Record the edited film as beats: its premise, the question it opens, how it pays off, and a purpose for every selected shot. Optional start_frame/duration_frames mark beats within continuous shots without artificial cuts; beats must cover the timeline once in order. Link retained cue IDs when quoting speech. This is an authored treatment, not evidence that the story is entertaining.",
        {
            "premise": TEXT,
            "audience_question": TEXT,
            "payoff": TEXT,
            "beats": {
                "type": "array",
                "minItems": 1,
                "maxItems": 30,
                "items": {
                    "type": "object",
                    "properties": {
                        "beat_id": ID,
                        "role": {"enum": ["hook", "setup", "experience", "response", "payoff", "bridge"]},
                        **SPAN,
                        "item_ids": {"type": "array", "items": ID, "minItems": 1, "maxItems": 30, "uniqueItems": True},
                        "dialogue_ids": {"type": "array", "items": ID, "maxItems": 30, "uniqueItems": True},
                        "source_evidence": TEXT,
                        "audience_takeaway": TEXT,
                    },
                    "required": ["beat_id", "role", "item_ids", "dialogue_ids", "source_evidence", "audience_takeaway"],
                    "additionalProperties": False,
                },
            },
        },
    ),
    schema(
        "set_canvas",
        "Choose a bounded SDR preview canvas before styling, in the film's shape (intent.aspect_ratio: 16:9, 9:16, 1:1 or 4:5; "
        "the person chose it and it cannot change). Sizes by the shorter side: 360, 720 or 1080 pixels, e.g. 1280x720 for 16:9, "
        "720x1280 for 9:16, 720x720 for 1:1, 720x900 for 4:5. Changes the revision and invalidates previous render review; "
        "source media and timing remain intact.",
        {
            "width": {"type": "integer", "minimum": 360, "maximum": 1920},
            "height": {"type": "integer", "minimum": 360, "maximum": 1920},
            **SUMMARY,
        },
    ),
    schema(
        "set_target_duration",
        "Update the production duration only when the latest user revision request changes the desired length (including matching selected music). Cite an exact request_excerpt and derive seconds from the request or measured music. Never lower the target just to pass delivery checks. Saves an audit event without changing shots, graphics, audio or render review.",
        {
            "target_duration_seconds": {"type": "integer", "minimum": 30, "maximum": 1200},
            "request_excerpt": TEXT,
            **SUMMARY,
        },
    ),
    schema(
        "sample_source",
        "Choose exact sample offsets inside up to three candidates in one call (at most 8 per candidate, 12 in all; extra offsets are reported, not read). Returns actual frames with source timestamps and a measured scene reading (main colors, calmest areas) for placing graphics; does not infer unseen motion.",
        {
            "samples": {
                "type": "array",
                "minItems": 1,
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "properties": {
                        "candidate_id": ID,
                        "offsets_seconds": {
                            "type": "array",
                            "items": {"type": "number", "minimum": 0},
                            "minItems": 1,
                            "maxItems": 24,
                        },
                    },
                    "required": ["candidate_id", "offsets_seconds"],
                    "additionalProperties": False,
                },
            }
        },
    ),
    schema(
        "inspect_candidates",
        "Audition up to three candidate source ranges before choosing shots. Returns start/middle/end images, transcripts and evidence limitations in one call. Prefer this to repeatedly requesting single cached stills; refine with sample_source when action is missed.",
        {"candidate_ids": {"type": "array", "items": ID, "minItems": 1, "maxItems": 3, "uniqueItems": True}},
    ),
    schema(
        "inspect_cut",
        "Inspect up to three current shots in one call: the cut into each (frames either side of it on one sheet), then its middle and end, with exact source ranges, speech repair spans and overlapping text. Omit render_id to inspect sources before decorating; provide render_id for rendered review. All shots and text must be covered before finish.",
        {
            "item_ids": {"type": "array", "items": ID, "minItems": 1, "maxItems": 3, "uniqueItems": True},
            "render_id": ID,
        },
        ["item_ids"],
    ),
    schema(
        "inspect_pacing",
        "Inspect actual source continuity across the current timeline. Adjacent pieces of the same take are grouped even when split; use this to find prolonged stretches to review. This does not decide whether a scene is interesting.",
    ),
    schema(
        "review_cut",
        "Save an editorial assessment of the exact current revision after inspecting every changed rendered shot. Include whole_cut when intent.first_cut_review_required is true and there is no latest_revision_request. Unchanged accepted shots may be omitted. Mark concrete unresolved problems as revise/matches=false; these block finish.",
        {
            "shots": {
                "type": "array",
                "maxItems": 180,
                "items": {
                    "type": "object",
                    "properties": {"item_id": ID, "observation": TEXT, "decision": {"enum": ["keep", "revise"]}},
                    "required": ["item_id", "observation", "decision"],
                    "additionalProperties": False,
                },
            },
            "text_checks": {
                "type": "array",
                "maxItems": 960,
                "items": {
                    "type": "object",
                    "properties": {"item_id": ID, "evidence": TEXT, "matches": {"type": "boolean"}},
                    "required": ["item_id", "evidence", "matches"],
                    "additionalProperties": False,
                },
            },
            "story_assessment": TEXT,
            "audio_limitations": TEXT,
            "moments": {
                "type": "array",
                "maxItems": 12,
                "description": "One entry per moment in the story plan, in its order: whether the rendered film delivers the idea and its reason.",
                "items": {
                    "type": "object",
                    "properties": {
                        "plan_index": {"type": "integer", "minimum": 0, "maximum": 11},
                        "delivered": {"type": "boolean"},
                        "observation": TEXT,
                    },
                    "required": ["plan_index", "delivered", "observation"],
                    "additionalProperties": False,
                },
            },
            "memorable": {
                **TEXT,
                "description": "Which images a viewer will remember after one watch, judged from the rendered stills.",
            },
            "whole_cut": {
                "type": "object",
                "description": "First-cut observations grounded in the render and the requested style, including stretches outside the planned moments.",
                "properties": {
                    "opening": {
                        **TEXT,
                        "pattern": r"\S",
                        "description": "What the opening gives the viewer and where.",
                    },
                    "development": {
                        **TEXT,
                        "pattern": r"\S",
                        "description": "Which stretch outside the highlights you checked, and what its cut, sound or purposeful pause contributes.",
                    },
                    "ending": {**TEXT, "pattern": r"\S", "description": "Where the ending lands and why it fits."},
                    "effects": {
                        **TEXT,
                        "pattern": r"\S",
                        "description": "Count the graphics a viewer can make out at normal speed by kind as components/design.md sorts them (轉場, 文字, 圖像, 特效). Give rendered timestamps, distribution and how they work with the footage.",
                    },
                    "gaps": {
                        **TEXT,
                        "pattern": r"\S",
                        "description": "For each of validate_sequence graphics_timing.longest_gaps, say what the viewer gets across its shots and whether the selected Skills want it there; if a stretch only waits for the next effect, mark its shots revise.",
                    },
                },
                "required": ["opening", "development", "ending", "effects", "gaps"],
                "additionalProperties": False,
            },
        },
        ["shots", "text_checks", "story_assessment", "audio_limitations", "moments", "memorable"],
    ),
    schema(
        "replace_clip_source",
        "Replace one shot with an exact inventoried source span, including expansion to a complete utterance returned by list_transcripts. Reflows the timeline and invalidates overlays. Does not restrict selection to earlier candidate windows.",
        {
            "item_id": ID,
            "source": {
                "type": "object",
                "properties": {
                    "version_id": ID,
                    "stream_index": {"type": "integer", "minimum": 0},
                    "start_pts": {"type": "string", "pattern": "^-?[0-9]+$"},
                    "end_pts": {"type": "string", "pattern": "^-?[0-9]+$"},
                    "time_base": {
                        "type": "object",
                        "properties": {
                            "num": {"type": "integer", "minimum": 1},
                            "den": {"type": "integer", "minimum": 1},
                        },
                        "required": ["num", "den"],
                        "additionalProperties": False,
                    },
                },
                "required": ["version_id", "stream_index", "start_pts", "end_pts", "time_base"],
                "additionalProperties": False,
            },
            **SUMMARY,
        },
    ),
    schema(
        "list_transcripts",
        "Read complete source utterances remapped to the current cut, or a candidate before cutting. include_drafts explicitly exposes low-confidence ASR as unverified draft cues, not human-approved speech.",
        {"candidate_id": ID, "include_drafts": {"type": "boolean"}},
        [],
    ),
    schema(
        "replace_subtitles",
        "Replace the editable subtitle track using returned cue IDs and faithful text; [] removes subtitles. source_excerpt selects an exact character range [start,end) in the source cue, with estimated timing, to omit uncertain ASR without inventing replacement speech; one cue may take several rows whose excerpts do not overlap, one per sentence. A row with translation shows that one line for the whole sentence instead of the original; translation is only for a caption language other than the speech, and rewording speech in its own language is refused, except a caption already in the film sent back unchanged to keep it. Omit unreliable cues entirely when needed; original audio is preserved. When intent.latest_revision_request.scope is present, only captions inside it are replaced and the rest are kept; send only those.",
        {
            "captions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "cue_id": ID,
                        "text": TEXT,
                        "source_excerpt": {
                            "type": "object",
                            "properties": {
                                "start": {"type": "integer", "minimum": 0, "maximum": 500},
                                "end": {"type": "integer", "minimum": 1, "maximum": 500},
                            },
                            "required": ["start", "end"],
                            "additionalProperties": False,
                        },
                        "delivery": {"enum": ["dialogue", "punchline", "quiet"]},
                        "translation": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": TRANSLATION_MAX_CHARS,
                            "description": "What this line means in the caption language, as one line, only when that language differs "
                            "from the speech; never a rewording in the same language. text stays the "
                            "faithful original; the caption shows the translation once, from the first word of the line "
                            "to its last. One sentence per row: split a long cue with source_excerpt, one row each.",
                        },
                        "design_id": {
                            "type": "string",
                            "maxLength": 80,
                            "description": "A caption design from set_caption_design; default the latest.",
                        },
                        "emphasis": {
                            "type": "array",
                            "items": {"type": "string", "minLength": 1, "maxLength": 16},
                            "maxItems": 4,
                            "uniqueItems": True,
                        },
                    },
                    "required": ["cue_id", "text"],
                    "additionalProperties": False,
                },
                "maxItems": 960,
            },
            "allow_asr_draft": {"type": "boolean"},
            **SUMMARY,
        },
        ["captions", "summary"],
    ),
    schema(
        "remove_item",
        "Delete a selected timeline element; video deletion closes the gap and invalidates time-bound overlays.",
        {"item_id": ID, **SUMMARY},
    ),
    schema(
        "trim_clip",
        "Trim within the current source span, close the gap, and invalidate overlays/audio placements whose timing changed.",
        {"item_id": ID, "start_offset_frames": FRAME, "duration_frames": LENGTH, **SUMMARY},
    ),
    schema(
        "reorder_clips",
        "Reorder all video item IDs exactly once. Clears overlays and audio placements; inspect and reapply them against the new cut.",
        {"item_ids": {"type": "array", "items": ID, "minItems": 1, "maxItems": 180}, **SUMMARY},
    ),
    schema(
        "split_clip",
        "Split a video clip at a relative frame. Existing effects/placements on that clip are cleared for explicit reapplication.",
        {"item_id": ID, "offset_frames": LENGTH, **SUMMARY},
    ),
    schema(
        "insert_clip",
        "Insert a precisely trimmed candidate before a video item, or at end when before_item_id is null. Invalidates overlays.",
        {
            "candidate_id": ID,
            "start_offset_seconds": {"type": "number", "minimum": 0},
            "duration_seconds": {"type": "number", "minimum": 0.75, "maximum": 30},
            "before_item_id": {"anyOf": [ID, {"type": "null"}]},
            **SUMMARY,
        },
    ),
    schema(
        "set_source_audio",
        "Choose camera sound treatment and gain for video clips. Give item_id for one clip, or item_ids for "
        "every clip that gets the same treatment (muting a whole montage is one call and one revision).",
        {
            "item_id": ID,
            "item_ids": {"type": "array", "items": ID, "minItems": 1, "maxItems": 500, "uniqueItems": True},
            "mode": {"enum": ["keep", "mute", "dialogue"]},
            "gain_db": GAIN,
            **SUMMARY,
        },
        ["mode", "gain_db", "summary"],
    ),
    schema(
        "set_color_grade",
        "Grade one clip: contrast, saturation, brightness and gamma; colour temperature (-1 cool to 1 warm) and tint (-1 magenta to 1 green); "
        "shadows and highlights (-1 darker to 1 lighter); vignette and film grain (0-1). Leave out what you do not change; neutral values remove the grade. "
        "Give item_id for one clip, or item_ids for every clip that gets the same grade (a section's look is one call and one revision).",
        {
            "item_id": ID,
            "item_ids": {"type": "array", "items": ID, "minItems": 1, "maxItems": 500, "uniqueItems": True},
            "contrast": {"type": "number", "minimum": 0.5, "maximum": 2},
            "saturation": {"type": "number", "minimum": 0, "maximum": 2},
            "brightness": {"type": "number", "minimum": -0.3, "maximum": 0.3},
            "gamma": {"type": "number", "minimum": 0.5, "maximum": 2},
            "temperature": {"type": "number", "minimum": -1, "maximum": 1},
            "tint": {"type": "number", "minimum": -1, "maximum": 1},
            "shadows": {"type": "number", "minimum": -1, "maximum": 1},
            "highlights": {"type": "number", "minimum": -1, "maximum": 1},
            "vignette": {"type": "number", "minimum": 0, "maximum": 1},
            "grain": {"type": "number", "minimum": 0, "maximum": 1},
            **SUMMARY,
        },
        ["summary"],
    ),
    schema(
        "set_mosaic",
        "Set static timed rectangular mosaic regions in final canvas coordinates. Multiple intervals permit manual tracking; no automatic tracking claim. [] clears.",
        {
            "item_id": ID,
            "regions": {
                "type": "array",
                "items": {"type": "object", "properties": RECT, "required": list(RECT), "additionalProperties": False},
                "maxItems": 32,
            },
            **SUMMARY,
        },
    ),
    schema(
        "set_transition",
        "Set a dip to black/white at the incoming clip boundary, or none. Duration is in timeline frames.",
        {
            "item_id": ID,
            "kind": {"enum": ["dip_black", "dip_white", "none"]},
            "duration_frames": {"type": "integer", "minimum": 2, "maximum": 60},
            **SUMMARY,
        },
    ),
    schema(
        "set_fade",
        "Fade the beginning/end of THIS shot to black. Use fade_out_frames on the final shot for an actual ending. This is independent of incoming scene transitions. Zero removes that fade.",
        {"item_id": ID, "fade_in_frames": FRAME, "fade_out_frames": FRAME, **SUMMARY},
    ),
    schema(
        "remove_clip_effect",
        "Remove any named semantic effect from a video/audio clip.",
        {"item_id": ID, "effect_id": ID, **SUMMARY},
    ),
    schema(
        "search_music",
        "Search and acquire up to three public instrumental candidates. Only generic music tags leave the project; preserve source/license evidence.",
        {"tags": {"type": "array", "items": {"enum": MUSIC_TAGS}, "minItems": 1, "maxItems": 4}},
    ),
    schema("list_audio_assets", "List acquired audio candidates and provenance without filesystem paths."),
    schema(
        "extract_audio",
        "Prepare a local source range as an audio asset for ambience, dialogue or sound effects. No ownership/license claim is invented.",
        {
            "candidate_id": ID,
            "start_offset_seconds": {"type": "number", "minimum": 0},
            "duration_seconds": {"type": "number", "exclusiveMinimum": 0, "maximum": 90},
        },
    ),
    schema(
        "inspect_audio",
        "Read measured loudness, peaks, BPM, beats_seconds, offbeats_seconds (hits heard halfway between beats; a song often measures at half its felt tempo, so both are cut points), sections (the song's stretches of steady loudness in song seconds; below_loud_db 0 is its loudest part) and source/license metadata. This is analysis, not listening.",
        {"asset_id": ID},
    ),
    schema(
        "place_audio",
        "Add/update a named audio layer anchored to a video clip. Supports independent offsets, gain, fades and dialogue ducking.",
        {
            "item_id": ID,
            "layer_id": ID,
            "asset_id": ID,
            **SPAN,
            "source_offset_seconds": {"type": "number", "minimum": 0, "maximum": 3600},
            "gain_db": GAIN,
            "duck": {"type": "boolean"},
            "fade_seconds": {"type": "number", "minimum": 0, "maximum": 5},
            **SUMMARY,
        },
    ),
    schema("remove_audio", "Remove one named audio layer from the current timeline.", {"layer_id": ID, **SUMMARY}),
    schema(
        "render_preview",
        "Render the current immutable revision locally for review. Asynchronous: inspect_preview reads the actual result. Reuses a successful exact-revision render.",
    ),
    schema(
        "inspect_preview",
        "Inspect a run-owned preview, waiting up to four minutes for it to finish rendering: call it once, do not poll. Give offsets_seconds for up to eight exact output timestamps, or coverage_page (from 0, following next_page) for contact sheets of every shot and text still that finish_edit requires; a whole film takes a few pages. Does not claim audio listening or full-motion review.",
        {
            "render_id": ID,
            "offsets_seconds": {"type": "array", "items": {"type": "number", "minimum": 0}, "maxItems": 8},
            "coverage_page": {"type": "integer", "minimum": 0},
        },
        ["render_id"],
    ),
    schema("cancel_preview", "Cancel a preview started in this run; preserves the timeline.", {"render_id": ID}),
    schema(
        "validate_sequence",
        "Check executable timing, effects, audio references and render freshness. Returns actionable issues; never aesthetic approval.",
    ),
    schema(
        "get_edit_history",
        "Read this run's versions (one per complete edit) and its most recent tool events, newest first. Page back with before_sequence.",
        {
            "before_sequence": {"type": "integer", "minimum": 1},
            "limit": {"type": "integer", "minimum": 1, "maximum": 80},
        },
        required=[],
    ),
    schema(
        "restore_revision",
        "Restore a run-owned immutable revision as a new current selection.",
        {"revision_id": ID, **SUMMARY},
    ),
    schema(
        "export_edit",
        "Save native editable timeline JSON and source/license credits for the current revision. This is not a Resolve project.",
    ),
)
CAPTION_DESIGN_HELP = (
    "Design how every caption of the film looks, as one self-contained web page (HTML, CSS, SVG, JS), before replace_subtitles; "
    "there is no built-in caption style. Put one element with data-clipen-caption where the words go: Clipen fills it with each "
    "caption's words (its translation, when replace_subtitles gave one), and the page must show exactly those words: never hide them "
    "or write its own text; a design that does is refused. Emphasis words come wrapped in <em>, and sets data-delivery on <html> to dialogue, punchline or quiet, so "
    "style em and [data-delivery=punchline] / [data-delivery=quiet] yourself. The page is the whole picture; draw only the caption "
    "and keep the rest transparent; place and style it however the film calls for. Any typeface works, as for graphics (installed, "
    "carried, or fetched with get_font); look_id is optional. Motion: by default Clipen draws the first entry_frames and the last "
    "exit_frames (0-60 each) and one still frame between, so render stays fast; set throughout: true to let it move on every frame. "
    "--clipen-duration (seconds) lets an exit start at var(--clipen-duration) minus its length. A new design restyles every caption "
    "on the film unless apply_to_existing is false; each design gets a design_id, and replace_subtitles rows may pick one per caption "
    "with design_id, so a film may use several. Render and watch them."
)
# How pages are drawn, timed, checked and made editable lives in the core Skill's components/design.md, which
# every turn that makes graphics reads; the tool keeps only its contract, so the text is not carried twice.
CUSTOM_COMPONENT_HELP = (
    "Design one in-picture graphic as a self-contained web page (any HTML, CSS, SVG, Canvas or JavaScript); there are no "
    "built-in components. How to draw, time, check and mark a page is in components/design.md. One graphic is one appearance "
    "of at most 20 seconds. The page is the whole picture (window.clipen.width x window.clipen.height); draw only the graphic "
    "and leave the rest transparent. Clipen sets the time: CSS animations and Web Animations play frame-accurately; for "
    "script-driven drawing define window.clipenFrame = (frame, seconds) => {...} (may be async); requestAnimationFrame, timers "
    "and clocks do not advance. No network: inline everything. Any installed, carried or get_font typeface; look_id is optional. "
    "The page must load, run without errors, draw each frame within 10 seconds, draw something and stay under 2 MB. The result "
    "returns a still over the footage and a sheet of frames from entry to exit: look at both. Mark main words with "
    'data-clipen-text="key" data-clipen-label="<plain name in the person\'s language, e.g. 標題>" and main colours as '
    ':root --clipen-<name> properties, each with --clipen-label-<name>: "<plain name, e.g. 粉紅>"; people edit by these names.'
)
CUSTOM_COMPONENT_FIELDS = {
    "element_id": ID,
    "item_id": {
        **ID,
        "description": "The shot the graphic starts in; it follows that footage on a recut and may run on past the cut.",
    },
    "start_offset_frames": FRAME,
    "duration_frames": LENGTH,
    "name": {
        "type": "string",
        "minLength": 1,
        "maxLength": 40,
        "description": "Short label people see on the timeline, e.g. 澀谷地標標題.",
    },
    "category": {
        "enum": ["transition", "text", "picture", "effect"],
        "description": "Which of the four kinds components/design.md sorts it into (轉場 transition, 文字 text, 圖像 picture, "
        "特效 effect). Clipen holds effects, pictures and transitions to a higher bar for being visible than text.",
    },
    "html": {"type": "string", "minLength": 1, "maxLength": 2000000},
    "look_id": {
        **ID,
        "description": "Optional: a shared look (typefaces and colours) from set_component_look.",
    },
    "stills": {
        "type": "array",
        "maxItems": 6,
        "description": "Frames of the film the page uses as pictures, exactly as the film shows them (item_id, "
        "offset_frames): https://clipen.local/stills/<key>.jpg. With cutout, the object inside box as a transparent "
        "<key>.png (refine with include/exclude points read from the returned grid; needs prepare_local_cutout); with "
        "follow_frames, followed through the shot for data-clipen-follow, data-clipen-pin and window.clipen.follow. "
        "How to use them: components/design.md. "
        "Replaces the graphic's stills when given; [] removes them.",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "key": {"type": "string", "pattern": "^[a-z0-9][a-z0-9-]{0,23}$"},
                "item_id": ID,
                "offset_frames": FRAME,
                "cutout": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "box": {
                            "type": "array",
                            "items": {"type": "number", "minimum": 0, "maximum": 1},
                            "minItems": 4,
                            "maxItems": 4,
                        },
                        "include": {
                            "type": "array",
                            "maxItems": 8,
                            "items": {
                                "type": "array",
                                "items": {"type": "number", "minimum": 0, "maximum": 1},
                                "minItems": 2,
                                "maxItems": 2,
                            },
                        },
                        "exclude": {
                            "type": "array",
                            "maxItems": 8,
                            "items": {
                                "type": "array",
                                "items": {"type": "number", "minimum": 0, "maximum": 1},
                                "minItems": 2,
                                "maxItems": 2,
                            },
                        },
                        "follow_frames": {"type": "integer", "minimum": 2, "maximum": 150},
                    },
                    "required": ["box"],
                },
            },
            "required": ["key", "item_id", "offset_frames"],
        },
    },
    "evidence": TEXT,
    **SUMMARY,
}
LOOK_KEY = {"type": "string", "minLength": 1, "maxLength": 24}
LOOK_HELP = (
    "Create or change a look: a named set of typefaces and colours that graphics of one kind share (e.g. a chapter look, a place look, "
    "a reaction look). Design each look for its role; looks may differ completely. Pages use the look through CSS variables: "
    "font-family: var(--look-font-<key>) and color var(--look-<key>). Graphics already using this look_id are redrawn with it. A typeface may be any font "
    "installed on this Mac, any open font fetched with get_font, or one Clipen carries (list_program_components lists them; carried: Chinese handwriting 'Clipen Chenyu' and brush 'Clipen Iansui', Japanese handwriting "
    "'Yusei Magic', 'Yomogi', 'Zen Kurenaido', 'Hachi Maru Pop', Japanese display 'Dela Gothic One', 'RocknRoll One', 'Zen Maru Gothic', "
    "Latin 'Bebas Neue', 'Anton', 'Caveat', 'Playfair Display'). When a typeface lacks a Chinese or Japanese character the graphic "
    "shows, that font key draws all its Chinese and Japanese in the next face of the same feel that has them all (Clipen Chenyu "
    "showing kana moves to Yomogi), never two faces in one word; pick a face that covers the words to keep the one you chose. At most 8 looks, 3 typefaces and 6 colours each."
)
SKILL_TOOLS = (
    schema(
        "list_production_skills", "List bundled production skills; selecting one never analyzes or uploads footage."
    ),
    schema(
        "read_production_skill",
        "Read one resource from the skill version frozen for this session. Start with SKILL.md, then load relevant references.",
        {"resource": {"type": "string", "maxLength": 120}},
        [],
    ),
    schema(
        "list_program_components",
        "Read how graphics are made, the looks they share and the ones already in the film.",
    ),
    schema(
        "remove_program_component",
        "Remove one programme graphic without changing the cut, captions or music.",
        {"element_id": ID, **SUMMARY},
    ),
    schema(
        "set_component_look",
        LOOK_HELP,
        {
            "look_id": ID,
            "name": {
                "type": "string",
                "minLength": 1,
                "maxLength": 24,
                "description": "What people see, e.g. 章節, 地點, 反應字.",
            },
            "fonts": {
                "type": "array",
                "minItems": 1,
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "properties": {"key": LOOK_KEY, "label": LOOK_KEY, "family": {"type": "string", "maxLength": 40}},
                    "required": ["key", "family"],
                    "additionalProperties": False,
                },
            },
            "colors": {
                "type": "array",
                "maxItems": 6,
                "items": {
                    "type": "object",
                    "properties": {
                        "key": LOOK_KEY,
                        "label": LOOK_KEY,
                        "value": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
                    },
                    "required": ["key", "value"],
                    "additionalProperties": False,
                },
            },
            **SUMMARY,
        },
        ["look_id", "name", "fonts", "summary"],
    ),
    schema(
        "get_font",
        "Fetch an open-licensed font family from Google Fonts by its exact name (e.g. 'Noto Serif TC', 'LXGW WenKai TC', 'Bricolage Grotesque') "
        "so graphics and captions can use it as font-family: '<name>'. Clipen downloads it once, checks it is OFL, Apache or UFL licensed, "
        "and keeps it on this Mac; pages stay offline. Fonts installed on the Mac need no fetching.",
        {"family": {"type": "string", "minLength": 1, "maxLength": 60}},
        ["family"],
    ),
    schema(
        "set_caption_design",
        CAPTION_DESIGN_HELP,
        {
            "html": {"type": "string", "minLength": 1, "maxLength": 2000000},
            "look_id": ID,
            "entry_frames": {"type": "integer", "minimum": 0, "maximum": 60},
            "exit_frames": {"type": "integer", "minimum": 0, "maximum": 60},
            "throughout": {
                "type": "boolean",
                "description": "true: the caption may move on every frame (slower to render).",
            },
            "apply_to_existing": {
                "type": "boolean",
                "description": "false: keep the captions already on the film as they are; default true.",
            },
            **SUMMARY,
        },
        ["html", "summary"],
    ),
    schema(
        "add_custom_component",
        CUSTOM_COMPONENT_HELP,
        CUSTOM_COMPONENT_FIELDS,
        ["element_id", "item_id", "start_offset_frames", "duration_frames", "name", "html", "summary"],
    ),
    schema(
        "update_custom_component",
        "Replace any part of a graphic made with add_custom_component (its page, name, shot, timing or look); anything left out stays as it is. An older graphic without a look needs look_id. Preserves its identity and supports exact revision undo.",
        CUSTOM_COMPONENT_FIELDS,
        ["element_id", "summary"],
    ),
)

EXTRA_TOOLS += SKILL_TOOLS
EXTRA_TOOLS += (
    schema(
        "transcribe_source_range",
        "Transcribe one registered source range locally, on demand. No old analysis/plan needed. Async job with explicit coverage; does not invent word timing.",
        {"candidate_id": ID, "language": {"enum": ["zh", "en", "ja"]}, "align_words": {"type": "boolean"}},
        ["candidate_id"],
    ),
    schema(
        "align_source_speech",
        "Align the exact ASR text from a successful transcription job to its source audio using an installed offline aligner. Does not verify wording or upload audio.",
        {"transcript_job_id": ID},
    ),
    schema(
        "read_evidence_job",
        "Read a run-owned local evidence job. Waits until it finishes, up to 240 seconds: call it once, do not poll. "
        "If it is still running after that, it returns the job as it stands; call again only then.",
        {"job_id": ID, "wait_seconds": {"type": "number", "minimum": 0, "maximum": 240}},
        ["job_id"],
    ),
    schema(
        "cancel_evidence_job",
        "Cancel local source transcription/alignment; preserves completed evidence and edit revisions.",
        {"job_id": ID},
    ),
    schema(
        "inspect_mix",
        "Read measurements and dialogue-driven duck envelopes from an actual run-owned render. Waits for that render to finish, like inspect_preview: call it once, do not poll. Reports camera/music/final stems separately; numeric evidence is not audio listening.",
        {"render_id": ID},
    ),
    schema(
        "prepare_local_speech",
        "Prepare the fixed local transcription or word-alignment runtime when unavailable. Requires the session model-download grant. Async and cancellable; never uploads source audio.",
        {"target": {"enum": ["transcription", "alignment"]}},
    ),
    schema(
        "prepare_local_cutout",
        "Prepare the fixed local cutout model (about 340 MB, once) that lifts an object out of a still for graphics. "
        "Requires the session model-download grant. Async and cancellable; read_evidence_job reports when it is ready. "
        "Never uploads footage.",
        {},
    ),
    schema(
        "retry_evidence_job",
        "Explicitly retry a failed/cancelled/interrupted LOCAL evidence job as a new attempt. The old outcome is preserved; reuse request_id to avoid starting the same retry twice.",
        {"job_id": ID, "request_id": ID},
    ),
    schema(
        "revise_source_speech",
        "Propose a grounded correction to one source utterance and re-align it locally. Preserves original ASR, reason and model-authored authority; never claims human verification.",
        {
            "transcript_job_id": ID,
            "segment_ordinal": {"type": "integer", "minimum": 0, "maximum": 99},
            "text": TEXT,
            "evidence": TEXT,
        },
    ),
    schema(
        "read_mutation_receipt",
        "Read one run-owned mutation outcome after a lost response. A started receipt means outcome unknown: inspect the current revision before choosing another action.",
        {"mutation_id": ID},
    ),
)
EXTRA_TOOLS += (
    schema(
        "record_effect_plan",
        "Planning turn of a new film: every effect the film gets, one entry each. Several designers then build "
        "them at the same time, each from its entry alone, so say in each what a designer needs: the moment, what "
        "in the shot it works with, the technique and why it belongs there.",
        {
            "direction": TEXT,
            "effects": {
                "type": "array",
                "minItems": 1,
                "maxItems": 40,
                "items": {
                    "type": "object",
                    "properties": {
                        "element_id": ID,
                        "item_id": ID,
                        "moment": TEXT,
                        "technique": TEXT,
                        "idea": TEXT,
                        "words": TEXT,
                    },
                    "required": ["element_id", "item_id", "moment", "technique", "idea"],
                    "additionalProperties": False,
                },
            },
        },
        ["effects"],
    ),
    schema(
        "read_effect_plan",
        "The film's effect plan: each planned effect, whether it is made yet, and for a designer which are its own.",
        {},
        [],
    ),
)
EXTRA_NAMES = tuple(t["name"] for t in EXTRA_TOOLS)
# Older films keep graphics made with the retired built-in templates; Clipen still draws them, and the
# AI may remove one, but it designs every new graphic itself (add_custom_component).
AGENT_TOOLS = EXTRA_TOOLS
AGENT_NAMES = EXTRA_NAMES
BY_NAME = {t["name"]: t for t in EXTRA_TOOLS}


# These only bound how much one call reads. Asking for more is not worth a failed round trip:
# read up to the bound and say what was left, so the model can page or ask again.
READ_BOUNDS = {"limit": "maximum", "offsets_seconds": "maxItems"}


def within_read_bounds(name, arguments):
    """The arguments with read sizes cut to the tool's bounds, and what was cut."""
    properties = BY_NAME[name]["inputSchema"].get("properties", {})
    trimmed = {}
    for field, keyword in READ_BOUNDS.items():
        bound = properties.get(field, {}).get(keyword)
        value = arguments.get(field)
        if bound is None:
            continue
        if keyword == "maximum" and isinstance(value, int) and not isinstance(value, bool) and value > bound:
            arguments = {**arguments, field: bound}
            trimmed[field] = {"asked": value, "used": bound}
        elif keyword == "maxItems" and isinstance(value, list) and len(value) > bound:
            arguments = {**arguments, field: value[:bound]}
            trimmed[field] = {"used": value[:bound], "not_read": value[bound:]}
    return arguments, trimmed


def validate_arguments(name, arguments):
    errors = list(Draft202012Validator(BY_NAME[name]["inputSchema"]).iter_errors(arguments))
    if errors:
        # Report the failing field and constraint, never echo source text/IDs or
        # a potentially huge value. Models otherwise repeat the same invalid call.
        error = errors[0]
        field = ".".join(str(p) for p in error.absolute_path) or "arguments"
        constraint = error.validator
        expected = json.dumps(error.validator_value, ensure_ascii=False)[:240]
        raise ProjectError(
            "agent_input_invalid",
            f"{name}: {field} 不符合 {constraint}={expected}；請依工具 schema 修正。",
            status_code=422,
        )
