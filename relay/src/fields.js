// The kinds of record and the names in them, the same as in src/clipen/usage_shapes.py; tests/python/test_usage_told.py holds the two
// together. When Clipen gains a name, this has to be put in place before that Clipen goes out.
export const HEAD = [
  'schema', 'id', 'seq', 'kind', 'day', 'clipen', 'app', 'system', 'system_version', 'chip', 'memory_gb',
]
export const FIELDS = {
  opened: [
    'ai', 'ai_state',
  ],
  round_started: [
    'film', 'run', 'round', 'nth', 'ai', 'model', 'effort', 'clips', 'footage_minutes', 'footage_side',
    'asked_seconds',
  ],
  film_round: [
    'film', 'run', 'ended', 'stopped_at', 'handed_over', 'measured', 'error_code', 'model', 'effort',
    'longest_silence', 'seconds', 'seconds_measure', 'to_ai', 'to_rough_cut', 'to_delivery', 'to_watchable',
    'seconds_ai', 'seconds_tools', 'seconds_render', 'tools', 'refused_for', 'mistakes', 'film_seconds', 'shots',
    'tokens_in', 'tokens_out', 'use', 'changes', 'changed_again', 'thrown_away', 'missing', 'kit', 'joins',
    'seconds_bare', 'longest_bare',
  ],
  feature_day: [
    'note', 'edit_text', 'move_item', 'undo', 'history', 'template', 'own_skill', 'style_export', 'find_music',
    'own_music', 'resume', 'auto_resume', 'export_4k', 'light_mode', 'clean_space', 'report',
  ],
  hand_changes: [
    'film', 'run', 'place', 'words', 'type', 'sound', 'caption', 'caption_language', 'shots_again', 'restore',
  ],
  exported: [
    'film', 'ended', 'error_code', 'side', 'seconds', 'film_seconds',
  ],
  error: [
    'error', 'error_code', 'places', 'stage', 'times',
  ],
}
