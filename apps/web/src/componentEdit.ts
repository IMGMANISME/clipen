import type { ComponentDraft, ComponentEditing, EditAgentTimeline } from './api'
import { clips } from './reviewModel'

// A graphic is its whole page shifted on the picture, so its offset may run left or up as well.
export const SHIFT = { x: [-.95, .95], y: [-.95, .95] }
export const clamp = (value: number, [low, high]: number[]) => Math.round(Math.min(high, Math.max(low, value)) * 1000) / 1000

/** at is the first frame on the film; lane is the component track (0 is the lowest, higher lanes draw on top). */
export type Values = { x: number; y: number; at: number; duration: number; lane: number
  /** The look the graphic uses ('' for an older one without). */
  look: string
  /** The words and colours its design marked as editable, as they will be drawn. */
  words: Record<string, string>; paints: Record<string, string>
  /** For what the brush drew: each text's typeface, and its size against the design's own (1). */
  faces?: Record<string, string>; sizes?: Record<string, number> }
/** One graphic being edited: what is typed now, and what is saved. */
export type ComponentEdit = Values & { id: string; saved: Values; shots: Shot[]; total: number; drawn?: boolean; inPicture?: boolean }
export type Shot = { id: string; start: number; end: number }

/** The component lanes of a film, lowest first. */
export const lanes = (timeline: EditAgentTimeline) => timeline.tracks.filter((track) => track.track_id === 'program-components' || (track.track_id ?? '').startsWith('program-components-'))

/** A graphic starts within one shot and follows that footage when the film is recut; it may run on past the cut. */
export function shotAt(edit: ComponentEdit, frame = edit.at) {
  return edit.shots.find((shot) => shot.start <= frame && frame < shot.end) ?? edit.shots[edit.shots.length - 1]
}
/** New timing kept on the film: at least 0.2 seconds, ending by the end of the film. */
export function retime(edit: ComponentEdit, at: number, duration: number): Pick<Values, 'at' | 'duration'> {
  const length = Math.max(6, Math.min(edit.total, Math.round(duration)))
  return { at: Math.max(0, Math.min(edit.total - length, Math.round(at))), duration: length }
}

/** Open a graphic for editing, or null when it cannot be edited directly. */
export function openComponent(timeline: EditAgentTimeline, editing: ComponentEditing | undefined, id: string): ComponentEdit | null {
  const settings = editing?.components[id]
  const item = timeline.tracks.flatMap((track) => track.items).find((entry) => entry.item_id === id)
  if (!settings || !item) return null
  const designed = (fields: { key: string; value: string }[] = [], edits: Record<string, string> = {}) => Object.fromEntries(fields.map((f) => [f.key, edits[f.key] ?? f.value]))
  const words = designed(settings.fields?.texts, settings.edits?.texts), paints = designed(settings.fields?.colors, settings.edits?.colors)
  const letters = settings.drawn ? { faces: designed(settings.fields?.faces, settings.edits?.fonts),
    sizes: Object.fromEntries((settings.fields?.sizes ?? []).map((f) => [f.key, settings.edits?.sizes?.[f.key] ?? f.value])) } : {}
  const values = { words, paints, ...letters, x: settings.x ?? 0, y: settings.y ?? 0,
    look: settings.look_id ?? '', at: item.start_frame, duration: item.duration_frames, lane: Math.max(0, lanes(timeline).findIndex((track) => track.items.some((entry) => entry.item_id === id))) }
  const shots = clips(timeline).map((clip) => ({ id: clip.item_id, start: clip.start_frame, end: clip.start_frame + clip.duration_frames }))
  return { id, ...values, saved: values, shots, total: timeline.duration_frames, ...(settings.drawn ? { drawn: true } : {}), ...(settings.in_picture ? { inPicture: true } : {}) }
}
export function componentDraft(edit: ComponentEdit): ComponentDraft {
  const shot = shotAt(edit)
  const time = { item_id: shot.id, start_offset_frames: edit.at - shot.start, duration_frames: edit.duration, ...(edit.lane !== edit.saved.lane ? { lane: edit.lane } : {}) }
  // The design keeps its own page; a person changes its marked words and colours, place and timing.
  return { element_id: edit.id, texts: edit.words, colors: edit.paints, ...(edit.drawn ? { fonts: edit.faces, sizes: edit.sizes } : {}), x: edit.x, y: edit.y, ...time, ...(edit.look && edit.look !== edit.saved.look ? { look_id: edit.look } : {}) }
}
export function componentChanged(edit: ComponentEdit) {
  const { saved } = edit
  return edit.x !== saved.x || edit.y !== saved.y || edit.at !== saved.at || edit.duration !== saved.duration || edit.lane !== saved.lane || edit.look !== saved.look
    || JSON.stringify(edit.words) !== JSON.stringify(saved.words) || JSON.stringify(edit.paints) !== JSON.stringify(saved.paints)
    || JSON.stringify(edit.faces) !== JSON.stringify(saved.faces) || JSON.stringify(edit.sizes) !== JSON.stringify(saved.sizes)
}

