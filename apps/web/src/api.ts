import { answered, refused } from './answering'
import { locale, t } from './i18n'
import { noteUnreadable } from './unreadableProjects'
export type ProviderState =
  | 'ready'
  | 'login_required'
  | 'unsupported'
  | 'confinement_failed'
  | 'unavailable'

export type StatusPayload = {
  /** trial: a test version, which has what only Clipen's makers need (src/clipen/trial.py). */
  product: { name: 'Clipen'; workspace: 'local'; trial: boolean }
  /** next: what the person can do about it; empty when the AI can be used. */
  provider: { id: string; name: string; state: ProviderState; message: string; next: string }
  session: { csrf_token: string }
}

export type DirectoryRole = 'source' | 'reference'
export type DirectoryAvailability =
  | 'available'
  | 'offline'
  | 'changed'
  | 'permission_required'

export type DirectoryReference = {
  role: DirectoryRole
  display_path: string
  display_name: string
  availability: DirectoryAvailability
  /** What its disk is called, while that is not connected. */
  disk?: string | null
}

export type Project = {
  project_id: string
  name: string
  brief: string
  stage: 'materials'
  revision: number
  created_at: string
  updated_at: string
  last_activity_at?: string
  /** Where the project stands, for its card on the home page. */
  standing?: { footage_checked: boolean; production: { state: string; error_code: string | null } | null; has_finished_film?: boolean; duration_seconds?: number; template_name?: string; film_url?: string }
  directories: DirectoryReference[]
}

type DirectorySelection = {
  selection_token: string
  role: DirectoryRole
  display_path: string
  display_name: string
  expires_in_seconds: number
}

export type InventoryState =
  | 'queued'
  | 'running'
  | 'cancelling'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
  | 'interrupted'

export type InventoryRun = {
  run_id: string
  project_revision: number
  roles: DirectoryRole[]
  state: InventoryState
  phase: string
  counts: {
    discovered: number
    probed: number
    usable: number
    issues: number
    ignored: number
  }
  error_code: string | null
  created_at: string
  started_at: string | null
  completed_at: string | null
  /** While it goes on: how many files there are to look into, once they are listed. */
  found?: number | null
}

export type InventorySummary = {
  latest: InventoryRun | null
  current: InventoryRun | null
  /** MB/s of the disk the footage lies on, where a slow cable or port is the likely cause. */
  slow_disk?: number | null
}

export type InventoryItem = {
  asset_id: string
  version_id?: string | null
  role: DirectoryRole
  relative_path: string
  display_name: string
  kind: 'video' | 'audio' | 'image' | 'unknown'
  status: 'usable' | 'needs_attention' | 'ignored'
  issue_code: string | null
  size_bytes: number | null
  probe_status: 'ready' | 'unsupported' | 'unreadable' | 'timeout' | 'changed' | null
  probe: Record<string, unknown> | null
  streams: Array<{
    stream_index: number
    kind: 'video' | 'audio'
    codec: string
    details: Record<string, unknown>
  }>
}

export type InventoryItemsPage = {
  inventory: InventoryRun
  items: InventoryItem[]
  /** The whole run's items by kind, not only this page's; missing from an older Clipen. */
  counts?: { video: number; audio: number; image: number; unknown: number; ignored: number; hidden: number }
  total: number
  offset: number
  limit: number
  next_offset: number | null
}



type PreviewRenderState =
  | 'queued'
  | 'running'
  | 'cancelling'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
  | 'interrupted'

export type PreviewRender = {
  render_id: string
  timeline_id: string
  state: PreviewRenderState
  progress: number
  error_code: string | null
  size_bytes: number | null
  created_at: string
  started_at: string | null
  completed_at: string | null
  playback_url: string | null
}

/** What an earlier version drew and this file is without: said once for the same graphics. */
export type NotDrawn = { key: string; said: string }
/** Tokens one AI request used; input includes the part served from cache. */
export type TokenUsage = { input_tokens: number; cached_input_tokens: number; output_tokens: number }
export type ReportNote = { reference_id: string; outcome: 'done' | 'partly' | 'not_done' | 'kept'; outcome_label: string; explanation: string; reason?: 'needs_you' | 'cannot' | 'left'; reason_label?: string; kind?: string | null; note: string }
export type ReportLeft = { what: string; reason: 'needs_you' | 'cannot' | 'left' | null; reason_label: string; detail: string }
/** What the AI said it did in one change. */
/** The song the AI chose by itself, why, and the others that could take its place. */
type ToldSong = { asset_id: string; name: string; why: string; license_confirmed?: boolean; source_url?: string }
export type MusicChoiceReport = ToldSong & { alternates: ToldSong[] }
export type ChangeReport = { summary: string; changes: Array<{ what: string; why: string }>; notes: ReportNote[]; not_done: ReportLeft[]; notices?: string[]; /** What of the film is not there, or not as it should be. */ lacking?: string[]; /** What became different, read by Clipen from both versions, whatever the AI says. */ edits?: FilmEdit[]; viewer?: string; open?: string[]; otherwise?: string[]; music?: MusicChoiceReport }
/** What a round took of its AI's plan, by window; null where that could not be told. least: at least that much. waits: it is being read again. */
export type RoundSpent = { used: Partial<Record<QuotaWindow['kind'], number | null>>; least: boolean; waits: boolean }
/** What one AI took of this film; pool: which part of a plan that holds several. missing: rounds that are not in the percent. */
export type AISpent = { provider: string; pool: string | null; seconds: number; rounds: number; waits: boolean
  used: Partial<Record<QuotaWindow['kind'], { percent: number | null; least: boolean; missing: number }>> }
export type FilmVersion = { report?: ChangeReport; revision_id: string; number: number; kind: 'ai_complete' | 'ai_partial' | 'manual' | 'restore'; label: string; detail: string | null; created_at: string; changes?: string | null; restored_from?: string; usage?: TokenUsage | null; work_seconds?: number | null; /** The AI that made it. */ by?: string; spent?: RoundSpent | null; /** Where one AI took it over from another: what each of them took. */ shares?: AISpent[]; duration_seconds?: number; preview_url?: string | null }
export type FilmPreview = PreviewRender & { stale: boolean; /** Not a preview made of it but the film's own file. */ whole?: boolean; /** The sound of an earlier Clipen's film: to be put together again, or that did not go. */ sound?: 'waits' | 'failed'; revision_id: string; media_url: string; version?: FilmVersion | null
  film_info?: {
    duration_seconds: number; width: number; height: number; caption_count: number; component_count: number
    summary: string; music: NonNullable<EditAgentResult['production_contents']>['music']; export_url: string | null
  }
  not_drawn?: NotDrawn
  /** The step a running render is on, such as 畫自由設計畫面效果 33/99. */
  stage?: string | null
  /** Rendered by Clipen as soon as the first cut was done, before the AI added any effects. */
  first_cut?: boolean }


type EditAgentState =
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
  | 'interrupted'

export type EditAgentRun = {
  run_id: string
  state: EditAgentState
  phase: string
  base_timeline_id: string
  current_revision_id: string
  final_revision_id: string | null
  provider: string
  provider_attempt_id: string | null
  usage: {
    input_tokens: number
    cached_input_tokens: number
    output_tokens: number
    total_tokens: number
  } | null
  budget: {
    tool_calls: number
    max_tool_calls: number
    remaining_tool_calls: number
    preview_renders: number
    max_preview_renders: number
  }
  error_code: string | null
  created_at: string
  started_at: string | null
  completed_at: string | null
}

export type EditAgentTimelineItem = {
  kind: 'media' | 'text' | 'graphic'
  item_id: string
  start_frame: number
  duration_frames: number
  text?: string
  style_id?: string
  artifact_id?: string
  /** Which part of which footage a shot plays. */
  source?: { version_id: string; start_pts: string; end_pts: string; time_base: { num: number; den: number } }
  effects?: Array<{
    effect_id: string
    version: number
    parameters: Record<string, unknown>
  }>
}

export type EditAgentTimeline = {
  timeline_id: string
  frame_rate: { num: number; den: number }
  duration_frames: number
  canvas: { width: number; height: number }
  tracks: Array<{
    track_id: string
    kind: 'video' | 'audio' | 'title' | 'graphic'
    items: EditAgentTimelineItem[]
  }>
}

export type EditAgentResult = {
  production_contents?: {
    cut_count: number
    music: Array<{ asset_id?: string; name: string; role?: string; start_seconds: number; duration_seconds: number; source_offset_seconds?: number; source_duration_seconds?: number | null; gain_db: number; duck: boolean; provenance: { title?: string; creator?: string; source_url?: string; license?: string; license_version?: string; license_url?: string; attribution?: string; changes?: string } }>
    transitions: Array<{ at_seconds: number; kind: string; duration_frames: number }>
    motion: Array<{ item_id: string; effect_id: string }>
  }
  run_id: string
  creative_direction?: { format?: string; title_cards?: boolean; direction?: string }
  episode?: { premise: string; audience_question: string; payoff: string; beats: Array<{ beat_id: string; role: string; audience_takeaway: string }> } | null
  subtitle_review?: { count: number; draft_count: number; audio_listened: boolean }
  editorial_review?: {
    authority: 'model_authored'
    story_assessment: string
    audio_limitations: string
    shots: Array<{ item_id: string; observation: string; decision: 'keep' | 'revise' }>
    text_checks: Array<{ item_id: string; evidence: string; matches: boolean }>
  } | null
  export_url?: string | null
  preview_url?: string | null
  revision_id: string
  ordinal: number
  parent_revision_id: string | null
  summary: string
  created_at: string
  timeline: EditAgentTimeline
  proof_stats: {
    duration_seconds: number
    clip_count: number
    longest_clip_seconds: number
    title_count: number
    effect_count: number
  }
}

/** A draft stopped at a usage limit: when it carries on by itself, or when the usage is looked at again (epoch seconds). */
export type AutoResumePlan = {
  run_id: string
  enabled: boolean
  /** True when the AI's own account said when its limit resets; false means Clipen only checks again every so often. */
  exact: boolean
  resets_at: number | null
  resume_at: number | null
  next_check_at: number | null
  stopped_at: number
  counting_from: number
}

/** What Clipen itself does for a film just now, while no AI is at work: measuring the footage, or making the finished film. */
export type OwnWork = { step: 'make'; done: number; of: number; at: string; left_seconds?: number }
/** What one round of a film took here: the share of the plan by its window, and seconds from the press of Start. */
export type FilmRound = { provider: string | null; model: string | null; effort: string | null; change: boolean; used: Partial<Record<QuotaWindow['kind'], number>>; seconds: { ai: number | null; watch: number | null; all: number | null }; film_seconds: number | null }

export type EditAgentStatus = {
  rounds?: FilmRound[]
  latest_run: EditAgentRun | null
  result: EditAgentResult | null
  auto_resume?: AutoResumePlan | null
  production?: {
    /** The preview is made and Clipen is measuring it, minutes for a long film. */
    checking?: boolean
    intent: { authority: string; brief: string; target_duration_seconds?: number; aspect_ratio?: AspectRatio; music_choice?: { mode: string; asset_id: string; name: string } | null
      /** Settled before the film began; absent when the AI decides from the template and the footage. */
      captions?: 'none' | 'wanted'
      caption_language?: 'spoken'
      /** Words in the request the person set aside for their own setting. */
      brief_overruled?: Array<{ setting: string; words: string }>
      /** The person asked to see a sample before the whole film is made. */
      review_sample?: boolean }
    /** What the film waits for the person to say; nothing runs meanwhile. */
    waiting?: ProductionWaiting | null
    /** The AI is through with a film whose making was stopped: it can be finished without an AI. */
    only_to_be_made?: boolean
    /** How many shots a change that was stopped had made different already; it can be gone on with from there. */
    left_of_a_change?: number
    skill: ProductionSkill & { limitations: string[]; editing_skills?: Array<{ skill_id: string; name: string }> }
    draft: { revision_id: string; ordinal: number; summary: string; timeline: EditAgentTimeline }
    preview: FilmPreview | null
    last_successful_preview?: FilmPreview | null
    finished_preview?: FilmPreview | null
    draft_preview?: FilmPreview | null
    /** The finished file of the shown version of a film made whole, while no preview of that version is there. */
    film?: FilmPreview | null
    validation: { revision_id: string; valid: boolean; issues: Array<{ code: string; message?: string; ranges?: Array<{ start_frame: number }>; item_ids?: string[]; alignment_supported?: boolean }> } | null
    /** Texts and graphics of an AI's version that it never looked at in a rendered still. */
    ai_review?: { revision_id: string; total: number; unreviewed_item_ids: string[] } | null
    progress?: { updated_at: string | null; ai_output_at?: string | null; own_work?: OwnWork | null; slept_seconds?: number; footage_waiting?: boolean; ai_message?: string | null; error_reason?: string | null; request?: string | null; started_at?: string | null; worked_seconds_before?: number; before_sample?: boolean; stages?: string[]; reached?: number; now?: number; music_search?: boolean; unguarded?: boolean; activity: Array<{ sequence: number; kind: string; label: string; tool: string | null; created_at: string; count?: number; since?: string; stage?: string | null }> }
    local_jobs: Array<{ job_id: string; kind: string; state: string; error_code: string | null; phase?: string; completed_bytes?: number; total_bytes?: number }>
    production_contents: EditAgentResult['production_contents']
    export_url: string | null
  } | null
}

export type ProductionWaiting =
  | { kind: 'sample'; render_id: string; revision_id: string; seconds: number; media_url: string | null }
  | { kind: 'question'; question: string; why: string; options: string[] }
/** Yes to the sample, what to change in it, or an answer to the question. */
export type PersonAnswer = { approve: true } | { change: string } | { text: string }

export type VisualStyle = { visual_style_id: string; name: string; description: string; preview_resource?: string }
export type FontStyle = { font_style_id: string; name: string; description: string; preview_resource?: string }
export type VideoTemplate = { template_id: string; name: string; category: string; description: string; default_brief?: string; /** That request in every language Clipen writes it in. */ given_briefs?: string[]; verified?: boolean; visual_style_id: string; font_style_id: string; editorial_direction: string; skill_resource?: string; skill?: { skill_id: string; version: string; resource: string; content_hash: string; duration_seconds?: Partial<Record<AspectRatio, [number, number]>> }; design_direction?: string; aspect_ratio?: AspectRatio; beats: string[]; music_direction: string; tags: string[] }
export type ProductionSkill = { kind?: 'genre' | 'template' | 'custom'; source?: 'builtin' | 'custom'; chain?: string[]; default_duration_seconds?: number; duration_seconds?: Partial<Record<AspectRatio, [number, number]>>; custom?: { binding: SkillBinding; ignored: string[] }; /** Of one of the person's: the picture it is shown by. */ picture?: string | null; templates?: VideoTemplate[]; skill_id: string; name: string; description?: string; version: string; content_hash: string; visual_styles?: VisualStyle[]; selected_visual_style_id?: string; font_styles?: FontStyle[]; selected_font_style_id?: string }

export type SkillBinding = { kind?: 'template' | 'editing'; delivery?: string[]; extends?: string; visual_style_id?: string; font_style_id?: string; components?: string[]; default_duration_seconds?: number }

export async function getProductionSkills(): Promise<ProductionSkill[]> {
  return (await request<{ skills: ProductionSkill[] }>('/api/production/skills')).skills
}

/** The editing Skills new films start with: Clipen's own, or a small update file over them. */
export type SkillVersion = { built_in: { version: string }; using: 'built_in' | 'update'; update: { name: string; version: string; notes: string; changes: string[]; applied_at?: string } | null
  /** Why an update that was in use no longer is, e.g. after a new Clipen brought newer ones. */ set_aside: string | null; can_use_update: boolean }
export function getSkillVersion(): Promise<SkillVersion> { return request<SkillVersion>('/api/production/skill-version') }
export function applySkillUpdate(csrf: string, file: File): Promise<SkillVersion> {
  return request<SkillVersion>('/api/production/skill-version', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Clipen-CSRF': csrf }, body: file })
}
export function chooseSkills(csrf: string, which: 'built_in' | 'update'): Promise<SkillVersion> { return command<SkillVersion>('/api/production/skill-version/commands/use', csrf, { which }) }

/** Takes one of the person's templates away; a film made with it keeps its own copy. */
export async function removeSkill(csrf: string, skillId: string): Promise<void> {
  await command(`/api/production/skill-library/${skillId}/commands/remove`, csrf, {})
}

/** there: it was one of the person's already. */
export type ImportedTemplate = { skill: { skill_id: string; name: string; left_out: number }; there: boolean; told_whole: boolean }
/** Brings in a template that was handed on as a file. */
export function importTemplate(csrf: string, file: File): Promise<ImportedTemplate> {
  return request('/api/production/skill-library/commands/import-file', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Clipen-CSRF': csrf }, body: file })
}
/** Asks for a folder, which is how templates were kept before, and brings the one in it in; null when none was picked. */
export function importTemplateFolder(csrf: string): Promise<ImportedTemplate | null> {
  return command('/api/production/skill-library/commands/import', csrf, { request_id: crypto.randomUUID() })
}

/** What a person sees of a template: its title, the picture that is shown, and those it can be shown with. base: where it is, in the library or with its film. */
export type TemplateShown = { title: string; picture: string | null; pictures: string[] }
export async function getTemplateCard(base: string): Promise<TemplateShown> { return (await request<{ card: TemplateShown }>(base)).card }
export async function addTemplatePicture(csrf: string, base: string, file: File): Promise<string> {
  return (await request<{ picture: string }>(`${base}/pictures`, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Clipen-CSRF': csrf }, body: file })).picture
}
export async function changeTemplateCard(csrf: string, skillId: string, title: string, picture: string | null): Promise<void> {
  await command(`/api/production/skill-library/${skillId}/commands/card`, csrf, { title, picture })
}

/** A film's shape, chosen when it is set up; a template suggests one. */
export type AspectRatio = '16:9' | '9:16' | '1:1' | '4:5'

/** What the request says of captions and music once settled with the settings, and its words that no longer hold. */
export type SettledFromRequest = { captions?: 'none' | 'wanted'; caption_language?: 'spoken'; no_music?: true; brief_overruled?: Array<{ setting: string; words: string }> }

export async function startProduction(csrf: string, projectId: string, skillId: string, intent: string, visualStyleId?: string, fontStyleId?: string, targetDurationSeconds?: number, musicAssetId?: string, templateId?: string, aspectRatio?: AspectRatio, editingSkillIds?: string[], settled: SettledFromRequest = {}): Promise<EditAgentRun> {
  return (await command<{ run: EditAgentRun }>(`/api/projects/${projectId}/production/commands/start`, csrf,
    { request_id: crypto.randomUUID(), consent: true, skill_id: skillId, intent, ...(visualStyleId ? { visual_style_id: visualStyleId } : {}), ...(fontStyleId ? { font_style_id: fontStyleId } : {}), ...(targetDurationSeconds ? { target_duration_seconds: targetDurationSeconds } : {}), ...(musicAssetId ? { music_asset_id: musicAssetId } : {}), ...(templateId ? { template_id: templateId } : {}), ...(aspectRatio ? { aspect_ratio: aspectRatio } : {}), ...(editingSkillIds?.length ? { editing_skill_ids: editingSkillIds } : {}), ...settled })).run
}














export class ApiError extends Error {
  code: string
  status: number

  constructor(code: string, message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
  }
}

const CONNECT = '/api/session/connect'

/** Nothing answered: the program behind the page is gone or stuck. status 0 is what tells it from an answer that says no. */
export const notAnswering = () => new ApiError('not_answering', t('Clipen 沒有回應，剛才的動作沒有完成。', 'Clipen is not answering; what you just did was not finished.'), 0)

/** What was asked of a version of the film that Clipen has since put another in the place of (all its shots are made, its sound is
 * put right), as it is asked of the one that is there now. Null where nothing newer is there. */
async function ofNewest(path: string, options: RequestInit): Promise<RequestInit | null> {
  const film = /^(\/api\/projects\/[^/]+\/production\/[^/]+\/workbench)\//.exec(path)
  if (!film || typeof options.body !== 'string') return null
  const asked = JSON.parse(options.body) as Record<string, unknown>
  if (typeof asked.expected_revision_id !== 'string') return null
  const now = (await request<{ revision?: { revision_id?: string } }>(film[1])).revision?.revision_id
  if (!now || now === asked.expected_revision_id) return null
  return { ...options, body: JSON.stringify({ ...asked, expected_revision_id: now,
    ...('request_id' in asked ? { request_id: crypto.randomUUID() } : {}), ...('mutation_id' in asked ? { mutation_id: crypto.randomUUID() } : {}) }) }
}

export async function request<T>(path: string, options: RequestInit = {}, again = 0): Promise<T> {
  // The server answers in the interface language: its messages, activity and the AI's own writing.
  const headers = new Headers(options.headers)
  headers.set('X-Clipen-Locale', locale)
  // What is only read is asked again by itself after a moment; what changes something is sent once, and the person told.
  const reads = !options.method || options.method === 'GET'
  const send = async () => {
    for (const wait of [...(reads ? [400, 1200] : []), 0]) {
      try { const response = await fetch(path, { credentials: 'same-origin', cache: 'no-store', ...options, headers }); answered(); return response } catch (error) {
        if (options.signal?.aborted) throw error
        if (wait) await new Promise((done) => setTimeout(done, wait))
      }
    }
    refused()
    throw notAnswering()
  }
  let response = await send()
  // The browser let go of the session (its cookies were cleared, or an older Clipen gave it only 12 hours): the
  // server refused before doing anything, so join it again and ask once more.
  if (response.status === 401 && path !== CONNECT) {
    const joined = await fetch(CONNECT, { method: 'POST', credentials: 'same-origin', cache: 'no-store' }).catch(() => null)
    if (joined?.ok) response = await send()
  }
  if (response.status === 204) return null as T
  let payload: unknown
  try {
    payload = await response.json()
  } catch {
    throw new ApiError('response_invalid', t('出了點問題，請再試一次。', 'Something went wrong. Try again.'), response.status)
  }
  if (!response.ok) {
    const error = payload as { error?: { code?: unknown; message?: unknown } }
    // The film went on to its next version while this was asked: the person has nothing to do about that.
    if (error.error?.code === 'revision_conflict' && again < 3) {
      const next = await ofNewest(path, options).catch(() => null)
      if (next) return request<T>(path, next, again + 1)
    }
    throw new ApiError(
      typeof error.error?.code === 'string' ? error.error.code : 'request_failed',
      typeof error.error?.message === 'string' ? error.error.message : t('沒有成功，請再試一次。', 'That did not work. Try again.'),
      response.status,
    )
  }
  return payload as T
}

export async function command<T>(path: string, csrf: string, body: object): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Clipen-CSRF': csrf,
    },
    body: JSON.stringify(body),
  })
}

/** Copies one file into the project's added footage, from any folder or dropped on the page. Uses XHR, not
 * fetch, so a large clip can report how much has been copied. */
export function addFootage(csrf: string, projectId: string, file: File, onProgress?: (fraction: number) => void): Promise<{ name: string; size_bytes: number }> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `/api/projects/${projectId}/footage?filename=${encodeURIComponent(file.name)}`)
    xhr.setRequestHeader('Content-Type', 'application/octet-stream')
    xhr.setRequestHeader('X-Clipen-CSRF', csrf)
    xhr.setRequestHeader('X-Clipen-Locale', locale)
    xhr.upload.onprogress = (event) => { if (event.lengthComputable) onProgress?.(event.loaded / event.total) }
    xhr.onerror = () => reject(new ApiError('request_failed', t('連不上 Clipen。', 'Clipen cannot be reached.'), 0))
    xhr.onload = () => {
      let payload: { error?: { code?: unknown; message?: unknown } } & { name?: string; size_bytes?: number } = {}
      try { payload = JSON.parse(xhr.responseText) } catch { /* Reported below. */ }
      if (xhr.status >= 200 && xhr.status < 300 && typeof payload.name === 'string') resolve({ name: payload.name, size_bytes: payload.size_bytes ?? 0 })
      else reject(new ApiError(typeof payload.error?.code === 'string' ? payload.error.code : 'request_failed',
        typeof payload.error?.message === 'string' ? payload.error.message : t('沒有成功，請再試一次。', 'That did not work. Try again.'), xhr.status))
    }
    xhr.send(file)
  })
}

export async function connectLocalSession(): Promise<void> {
  await request<{ connected: true }>(CONNECT, { method: 'POST' })
}

export type QuotaWindow = { kind: 'five_hour' | 'weekly' | 'other'; minutes: number | null; used_percent: number; resets_at: number | null; /** A limit that one model has of its own. */ model?: string; /** When this was read, in seconds. */ seen?: number }
export type ProviderAccount = {
  provider: { id: string; name: string }
  /** What was seen last is shown while it is looked up again. */
  refreshing?: boolean
  /** latest: stands for the newest of its family, whichever that is when a film is made; efforts: how hard this one may think,
   *  where the AI tells that of each model. */
  models?: { id: string; name: string; family?: string; latest?: boolean; efforts?: string[] | null }[]
  /** The model chosen before is not listed any more: which one it was and which one is used for it. */
  replaced?: { from: string; to: string }
  /** The version the AI's own settings come to now. */
  own_model?: string | null
  selected_model?: string | null
  /** How hard the running model may be asked to think, from least to most; empty when that cannot be chosen here. */
  efforts?: string[]
  /** Chosen in Clipen; null is what the AI's own settings say. */
  selected_effort?: string | null
  /** For an AI whose models say in their names how hard they think: the model each level is. */
  effort_models?: Record<string, string>
  model: { id: string; name: string; effort: string | null; source?: 'clipen' | 'last_run' | 'codex_config' | 'claude_config' | 'antigravity_config' | 'default'; unavailable?: string | null } | null
  quota: { source: 'live' | 'earlier' | 'last_run'; plan: string | null; windows: QuotaWindow[]; limited: boolean; /** Nothing says whether it is of now. */ unsure?: boolean; warning?: boolean;
    resets_at?: number | null; kind?: string | null; observed_at?: number | null } | null
}

/** When the screen stays on while Clipen works: only while plugged in, always, or as the system decides. */
export type ScreenAwake = 'plugged_in' | 'always' | 'system'
/** screen_awake: the setting; screen_kept_on: whether Clipen is keeping the screen on right now. */
export type PowerStatus = { on_battery: boolean | null; percent: number | null; screen_awake: ScreenAwake; screen_kept_on: boolean }

type Pair = { zh: string; en: string }
export type ReleaseNotes = { version: string; published_at: string | null; summary: Pair; changes: { zh: string[]; en: string[] }; media: Array<{ src: string; poster: string | null; alt: Pair; caption: Pair | null }>; url: string }
/** The newest Clipen on npm, and the notes clipen.app gives for this version and that one. */
export type UpdateStatus = { current: string; latest: string | null; update_available: boolean; notes: Record<string, ReleaseNotes> }
export async function getUpdateStatus(): Promise<UpdateStatus> {
  return request<UpdateStatus>('/api/system/updates')
}

/** Nowhere to send it, or not collected where this computer is. */
export type NoUsageData = { available: false }
export type UsageData = {
  available: true
  /** Whether it is collected where this computer is. Elsewhere it is off, and what was sent before can still be deleted. */
  here: boolean
  /** Whether the person has read what is collected and answered. */
  told: boolean
  /** Once told, whether it is on; before that, how the switch starts. */
  on: boolean
  ask_first: boolean
  code: string | null
  destination: { name: string; through?: string; where?: Pair; keeps?: Pair; deletes?: Pair; contact?: string }
  /** Whether anything was ever sent, whether its deletion waits for a connection, and the day the last one was done. */
  can_forget: boolean
  forgetting: boolean
  forgot: string | null
  /** Records letter by letter as they are sent; src/clipen/usage_shapes.py lists all they may hold. */
  waiting: string[]
  sent: string[]
}
/** The time zone says whether the law here wants a yes first; it stays on this computer. */
export const getUsageData = () => request<UsageData | NoUsageData>(`/api/system/usage-data?zone=${encodeURIComponent(Intl.DateTimeFormat().resolvedOptions().timeZone ?? '')}`)
export const chooseUsageData = (csrf: string, on: boolean) => command<UsageData | NoUsageData>('/api/system/commands/usage-data', csrf, { on })
export const renewUsageCode = (csrf: string) => command<UsageData | NoUsageData>('/api/system/commands/usage-data/new-code', csrf, {})
/** Has all that was ever sent from this computer deleted; without a connection it is asked for later. */
export const forgetUsageData = (csrf: string) => command<UsageData | NoUsageData>('/api/system/commands/usage-data/forget', csrf, {})
export const tellFeatures = (csrf: string, seen: string[], used: string[]) => command<unknown>('/api/system/usage-data/features', csrf, { seen, used })

export async function getPowerStatus(): Promise<PowerStatus> {
  return request<PowerStatus>('/api/system/power')
}

export async function setScreenAwake(csrf: string, screenAwake: ScreenAwake): Promise<void> {
  await command('/api/system/commands/screen-awake', csrf, { screen_awake: screenAwake })
}

/** again: the person comes back from where they may have signed in to another account. */
export async function getProviderAccount(again = false): Promise<ProviderAccount> {
  return request<ProviderAccount>(`/api/provider/account${again ? '?again=1' : ''}`)
}

/** The desktop app only: another AI's state, and its models and quota when it can be used. */
export type ProviderChoice = Omit<ProviderAccount, 'provider'> & { provider: { id: string; name: string; state: ProviderState; message: string } }
export function getProviderChoice(id: string): Promise<ProviderChoice> {
  return request<ProviderChoice>(`/api/provider/choices/${id}`)
}

export function getModelSelectionStatus(): Promise<{ locked: boolean }> {
  return request('/api/provider/model-selection')
}

/** Another AI from now on, with this page as it is; false when only starting Clipen again can bring it. */
export async function switchProvider(csrf: string, provider: string, model: string | null): Promise<boolean> {
  return (await command<{ switched: boolean }>('/api/provider/commands/switch', csrf, { provider, model })).switched
}

export async function chooseProviderModel(csrf: string, model: string | null): Promise<void> {
  await command('/api/provider/commands/choose-model', csrf, { model })
}

export async function chooseProviderEffort(csrf: string, effort: string | null): Promise<void> {
  await command('/api/provider/commands/choose-effort', csrf, { effort })
}

/** Whether the AI can be used now, for people who install or sign in while the page is open. Without `surely` it only
 *  looks while something is missing, and only where that is quick. No model is called. */
export async function lookAtAI(csrf: string, surely: boolean): Promise<StatusPayload['provider']> {
  return (await command<{ provider: StatusPayload['provider'] }>('/api/provider/commands/look', csrf, { surely })).provider
}

let token = ''
export async function getStatus(): Promise<StatusPayload> {
  const status = await request<StatusPayload>('/api/status')
  token = status.session.csrf_token
  return status
}
/** An error of the page itself, for Clipen's own log on this computer. */
export function tellPageError(message: string, stack: string): void {
  if (token) void command('/api/system/page-error', token, { message: message.slice(0, 500), stack: stack.slice(0, 4000) }).catch(() => { /* Nothing answers. */ })
}







/** A project whose data cannot be read; it stays where it is, untouched. */
export type UnreadableProject = { project_id: string; code: string; changed_at: string | null }

export async function listProjects(): Promise<Project[]> {
  const { projects, unreadable = [] } = await request<{ projects: Project[]; unreadable?: UnreadableProject[] }>('/api/projects')
  noteUnreadable(unreadable)
  return projects
}
export type WorkspaceLocation = { path: string; others: Array<{ path: string; project_count: number; last_opened_at?: string | null }> }
/** Which folder's projects this Clipen shows, and other folders it was started from that hold projects. */
export async function getWorkspaceLocation(): Promise<WorkspaceLocation | null> {
  return (await request<{ workspace?: WorkspaceLocation }>('/api/projects')).workspace ?? null
}

export async function getProject(projectId: string): Promise<Project> {
  return (await request<{ project: Project }>(`/api/projects/${projectId}`)).project
}

export interface ImportableProject {
  token: string
  name: string
  folder: string
  updated_at: string | null
  footage: string | null
  footage_here: boolean
  /** What importing it takes on the app's disk; 0 where the copy can share its files with the original. */
  size_bytes: number
  /** What an import by an earlier version of the app took for nothing and can be given back. */
  reclaimable_bytes: number
  problem: 'imported' | 'newer' | 'damaged' | null
}

/** Projects of the Clipen installed from npm: those it noted, or in a folder the person picks; null when they close
 * that dialog. Only the desktop app answers these. */
export type FoundImports = { projects: ImportableProject[]; free_bytes: number; place: string }
export async function findImports(csrf: string, choose: boolean): Promise<FoundImports | null> {
  return await command<FoundImports | null>('/api/imports/commands/find', csrf, { request_id: crypto.randomUUID(), choose }) ?? null
}

/** What each project takes on the disk, the largest first, and how much of that it no longer needs. */
export type ProjectSizes = { projects: { project_id: string; name: string; size_bytes: number; reclaimable_bytes: number }[]; beside_bytes: number; free_bytes: number }
export const projectSizes = () => request<ProjectSizes>('/api/system/project-sizes')

/** Remove a project's old stills and previews; how many bytes that was. */
export async function tidyProject(csrf: string, projectId: string): Promise<number> {
  return (await command<{ freed_bytes: number }>(`/api/projects/${projectId}/commands/tidy`, csrf, { request_id: crypto.randomUUID() })).freed_bytes
}

/** The same for what Clipen keeps outside of the projects: pictures already drawn, and what ended work left behind. */
export async function tidyBeside(csrf: string): Promise<number> {
  return (await command<{ freed_bytes: number }>('/api/system/commands/tidy', csrf, { request_id: crypto.randomUUID() })).freed_bytes
}

/** Free what an earlier import took for nothing; how many bytes that was. */
export async function tidyImport(csrf: string, token: string): Promise<number> {
  return (await command<{ freed_bytes: number }>('/api/imports/commands/tidy', csrf, { request_id: crypto.randomUUID(), token })).freed_bytes
}

export async function bringImport(csrf: string, token: string): Promise<void> {
  await command('/api/imports/commands/bring', csrf, { request_id: crypto.randomUUID(), token })
}

export async function createProject(csrf: string, name: string): Promise<Project> {
  return (
    await command<{ project: Project }>('/api/commands/create-project', csrf, {
      request_id: crypto.randomUUID(),
      name,
    })
  ).project
}

export async function updateProjectDetails(
  csrf: string,
  project: Project,
  name: string,
  brief: string,
): Promise<Project> {
  return (
    await command<{ project: Project }>(
      `/api/projects/${project.project_id}/commands/update-details`,
      csrf,
      {
        request_id: crypto.randomUUID(),
        expected_revision: project.revision,
        name,
        brief,
      },
    )
  ).project
}

export async function selectDirectory(
  csrf: string,
  role: DirectoryRole,
): Promise<DirectorySelection | null> {
  const result = await command<{ selection: DirectorySelection } | null>(
    '/api/system/commands/select-directory',
    csrf,
    { request_id: crypto.randomUUID(), role },
  )
  return result?.selection ?? null
}

/** The system's window for picking a folder goes away with the wait for it. */
export const closeDirectoryPicker = (csrf: string) => command<null>('/api/system/commands/close-directory-picker', csrf, {})

export async function saveDirectory(
  csrf: string,
  project: Project,
  role: DirectoryRole,
  selectionToken: string,
): Promise<Project> {
  return (
    await command<{ project: Project }>(
      `/api/projects/${project.project_id}/commands/set-directory`,
      csrf,
      {
        request_id: crypto.randomUUID(),
        expected_revision: project.revision,
        role,
        selection_token: selectionToken,
      },
    )
  ).project
}

export async function removeDirectory(
  csrf: string,
  project: Project,
  role: DirectoryRole,
): Promise<Project> {
  return (
    await command<{ project: Project }>(
      `/api/projects/${project.project_id}/commands/remove-directory`,
      csrf,
      {
        request_id: crypto.randomUUID(),
        expected_revision: project.revision,
        role,
      },
    )
  ).project
}

export async function deleteProject(
  csrf: string,
  project: Project,
  confirmationName: string,
): Promise<string> {
  return (
    await command<{ deleted_project_id: string }>(
      `/api/projects/${project.project_id}/commands/delete`,
      csrf,
      {
        request_id: crypto.randomUUID(),
        expected_revision: project.revision,
        confirmation_name: confirmationName,
      },
    )
  ).deleted_project_id
}

export async function getInventory(projectId: string): Promise<InventorySummary> {
  return request<InventorySummary>(`/api/projects/${projectId}/inventory`)
}

export async function lookAtDiskAgain(projectId: string): Promise<number | null> {
  return (await request<{ slow_disk: number | null }>(`/api/projects/${projectId}/inventory/disk-speed`)).slow_disk
}

export async function getInventoryItems(
  projectId: string,
  runId: string,
  offset = 0,
): Promise<InventoryItemsPage> {
  return request<InventoryItemsPage>(
    `/api/projects/${projectId}/inventories/${runId}?offset=${offset}&limit=100`,
  )
}

export async function startInventory(
  csrf: string,
  project: Project,
): Promise<InventoryRun> {
  return (
    await command<{ inventory: InventoryRun }>(
      `/api/projects/${project.project_id}/commands/start-inventory`,
      csrf,
      {
        request_id: crypto.randomUUID(),
        expected_revision: project.revision,
      },
    )
  ).inventory
}

export async function cancelInventory(
  csrf: string,
  projectId: string,
  runId: string,
): Promise<InventoryRun> {
  return (
    await command<{ inventory: InventoryRun }>(
      `/api/projects/${projectId}/inventories/${runId}/commands/cancel`,
      csrf,
      {},
    )
  ).inventory
}

export async function getEditAgent(projectId: string): Promise<EditAgentStatus> {
  return request<EditAgentStatus>(`/api/projects/${projectId}/edit-agent`)
}



export async function cancelEditAgent(
  csrf: string,
  projectId: string,
  runId: string,
): Promise<EditAgentRun> {
  return (
    await command<{ run: EditAgentRun }>(
      `/api/projects/${projectId}/edit-agent/${runId}/commands/cancel`,
      csrf,
      {},
    )
  ).run
}





/** provider: the AI the button named, whose usage the person agreed to. Without it only the AI that was at it goes on. */
export async function resumeProduction(csrf: string, projectId: string, runId: string, provider?: string): Promise<EditAgentRun> {
  return (await command<{ run: EditAgentRun }>(
    `/api/projects/${encodeURIComponent(projectId)}/production/commands/resume/${encodeURIComponent(runId)}`, csrf,
    { consent: true, ...(provider ? { provider } : {}) })).run
}

/** Answer a film that waits for the person; the AI goes on from there. */
export async function answerProduction(csrf: string, projectId: string, runId: string, answer: PersonAnswer): Promise<EditAgentRun> {
  return (await command<{ run: EditAgentRun }>(
    `/api/projects/${encodeURIComponent(projectId)}/production/commands/answer/${encodeURIComponent(runId)}`, csrf,
    { answer })).run
}

/** Let a draft stopped at a usage limit carry on by itself once the usage is back, or wait for the person. */
export async function setAutoResume(csrf: string, projectId: string, runId: string, enabled: boolean): Promise<AutoResumePlan | null> {
  return (await command<{ auto_resume: AutoResumePlan | null }>(
    `/api/projects/${encodeURIComponent(projectId)}/production/commands/auto-resume/${encodeURIComponent(runId)}`, csrf,
    { enabled })).auto_resume
}

export type MusicAsset = { asset_id: string; name: string; role: string; duration_seconds: number; duplicate_group?: string; provenance?: { source?: string; license?: string; license_version?: string; creator?: string; catalog_id?: string; source_url?: string } }
export type LineToCheck = { cue_id: string; start_frame: number; duration_frames: number; text: string; language?: string | null; why: 'unclear' | 'two_ways' | 'repeats' | 'language' | 'no_sense'; other?: string; guess?: string }
/** held: why it has no place of its own: it lies on a surface, or goes along with something. */
export type FilmElement = { id: string; kind: 'words' | 'graphic' | 'footage' | 'caption' | 'join' | 'shot' | 'music' | 'voice' | 'effect'; name: string; /** The person's own picture it shows, by its file: a logo, a photo, an animation. */ file?: string; /** How loud it is told to be, in dB, of what is only heard; where that is written in the film: it can be changed by hand. */ gain?: number; tag?: number; text?: string; start_frame: number; duration_frames: number; shot?: string; held?: 'surface' | 'follows'; on?: string; /** It stands in the picture by itself, so it can be moved. */ at?: number; moved?: [number, number]; does?: Array<'camera' | 'speed' | 'look'>; /** What that is, one by one. */ facts?: ShotFact[]; /** What is drawn in its shot could not be made: the bare footage stands there. */ lacking?: boolean; /** Its shot is still being made: the picture does not show it yet. */ waiting?: boolean; /** A caption a person wrote. */ said?: boolean; /** It was to be drawn and shows nothing. */ undrawn?: boolean
  /** What a person may do to it themselves. */ can?: Array<'gone' | 'when' | 'place' | 'words' | 'gain'>; /** The first and the last frame of the shot it cannot leave. */ within?: [number, number]; /** Heard: how many frames more its file has before it and after it. */ room?: number[]
  /** How many times as large by hand, and the place that stays where it is; and the colours of its design that were given another. */ scale?: number[]; recoloured?: Record<string, string> }
/** One thing a shot does with its footage. */
export type ShotFact = { is: 'zoom' | 'slide' | 'closer' | 'turn' | 'shake' | 'steady' | 'hold' | 'depth' | 'still' | 'speed' | 'look' | 'camera'; from?: number; to?: number; least?: number; most?: number; by?: number; x?: [number, number]; y?: [number, number]; of?: string | string[] }
export type FilmEditChange = { what: 'shot' | 'layer'; is: 'new' | 'gone' | 'changed'; name?: string; text?: string; was?: string; of?: Array<'words' | 'from' | 'seconds' | 'by_hand' | 'place' | 'drawing'>; /** The person had changed this by hand: what of theirs is another now, and what makes all of it theirs again, where that is known: words {now: theirs}, what is laid over the design, where it stood. */ yours?: { of: Array<'words' | 'place' | 'type' | 'gone'>; back?: { words?: Record<string, string>; type?: LetterType; place?: [number, number] } } }
  | { what: 'footage'; was: [string | null, number | null]; now: [string | null, number | null] } | { what: 'seconds' | 'sound'; was: number; now: number }
  | { what: 'look' | 'join'; was: boolean; now: boolean } | { what: Exclude<ShotFact['is'], 'look'>; was: ShotFact | null; now: ShotFact | null }
  | { what: 'music' | 'sounds' | 'captions' | 'style' | 'film_look' | 'order' }
/** What became different in one shot; shot null: over all of them. */
export type FilmEdit = { shot: string | null; n: number | null; gone?: boolean; changes: FilmEditChange[] }
/** Where something is said in the film and stands in no caption; text: what was heard, where that is not sure. */
export type Unsaid = { id: string; shot: string; why: 'unsure' | 'voice' | 'unheard' | 'unwritten' | 'room'; text: string; start_frame: number; duration_frames: number }
/** What a component shows at one frame of the film, in the film's own pixels; the film without it, and where the others are. */
export type ElementLook = { element: string; /** The colours its design has, the largest first, and which of them were given another; how far it was moved and how large it is by hand in this picture of it. */ colours?: string[]; recoloured?: Record<string, string>; moved?: [number, number]; scale?: number[]; /** How large it is in this picture, where that was drawn of a change that is not in the film. */ drawn?: number[]; frame: number; box: [number, number, number, number] | null; fills: boolean; /** Why nothing is seen of it, where box is null. */ why?: "broken" | "outside" | "nothing"; picture?: string; picture_box?: [number, number, number, number]; without?: string; others: Array<{ id: string; box: [number, number, number, number] }>; letters?: Letters; /** How far its words reach, also past the picture. */ reach?: [number, number, number, number]
  /** What is laid over its design by hand. */ type?: LetterType; /** What it says, where a script draws its letters: only that can be changed. */ texts?: string[]
  /** The things in it, each drawn by itself, where there is more than one; rest is what they stand on. */ parts?: ElementPart[]; rest?: { picture: string; picture_box: [number, number, number, number] } }
export type ElementPart = { n: number; kind: 'words' | 'graphic'; texts: string[]; box: [number, number, number, number]; picture: string; picture_box: [number, number, number, number]; letters?: Omit<Letters, 'type' | 'texts'>; reach?: [number, number, number, number] }
/** What the words of a component are set in by hand, laid over the design; size is how many times as large. */
export type PartType = { font?: string; size?: number; colour?: string; weight?: number; /** So far from where the design has it. */ by?: [number, number] }
export type LetterType = Omit<PartType, 'by'> & { /** What holds for one part of it only, by its number. */ parts?: Record<string, PartType> }
export type LetterStyle = { type: LetterType; /** How many times as large, and the place in the film's picture that stays where it is; [] as it was designed. */ scale?: [number, number, number] | []; /** One of its design's colours: the one in its place. */ colours?: Record<string, string>; /** What it says, and what it is to say. */ words?: Record<string, string> }
/** What its words are set in now: colour is null where it is no single one, texts where they cannot be written anew here. */
export type Letters = { font: string; size: number; colour: string | null; weight: number; lacks: string; fonts: string[]; /** What some of them have no letter for in these words. */ short?: Record<string, string>; /** The lightest and the heaviest of each typeface that has several. */ weights: Record<string, [number, number]>; type: LetterType; texts: string[] | null }
export type ElementMove = { by: [number, number]; from: [number, number]; style?: LetterStyle; /** When it is there: its first frame, and how many. */ when?: [number, number] }
/** One thing done by hand on the timeline (editing/film_elements.py, edit). */
export type HandChange = { id: string; gone: true | string } | { id: string; start_frame: number; duration_frames: number } | { id: string; words: string } | { id: string; gain: number } | ({ id: string } & Omit<ElementMove, 'when'>) | { shot: string; gone: true } | { order: string[] }
/** The timeline as it will be once what was done by hand is in the film, which is still being made. */
export type HandAhead = { elements: FilmElement[]; shots: { name: string; start_frame: number; duration_frames: number }[]; duration_frames: number }
/** What is said in the film in another language than the request's: which of the two its captions show, and whether both are in it. */
export type CaptionLanguage = { shown: 'spoken' | 'said'; both: boolean; language: string }
export type ElementsMoving = { state: 'none' | 'running' | 'done' | 'failed' | 'cancelled'; done: number; of: number; error: string | null; revision_id: string | null; ahead?: HandAhead | null
  /** What is said where more went than was taken out by hand. */ along?: string | null }
/** What the person has moved by hand in this film so far, and still stands there. */
export type MovedByHand = { name: string; text: string; shot?: string | null; start_frame: number; duration_frames: number; /** Not there for what is only heard. */ from: [number, number]; to: [number, number]; style?: Partial<LetterStyle>; /** [when it was there, when it is there now], each its first frame and how many. */ when?: [[number, number], [number, number]]; gone?: boolean; sound?: boolean; order?: string[] }
export type ProductionWorkbenchState = { /** The editing Skills this film was started with, and the update's name when it was one. */ skills?: { version: string; update: string | null } | null; ai_usage?: TokenUsage | null; ai_seconds?: number | null; ai_spent?: AISpent[];
  /** The film's own editing style as a template, rewritten with each finished version. */
  style_skill?: StyleSkill
  /** Captions drawn by the AI's design, which the review page can play live. */
  captions?: Record<string, { delivery: string; emphasis: string[]; live: boolean }>
  /** What someone says that Clipen was not sure of, so it has no caption until the person has listened. */
  lines_to_check?: LineToCheck[]
  /** How far each shot can slip in its footage, in frames, and where its footage starts now. */
  shots?: Record<string, { earlier: number; later: number; source_start_seconds: number; source_end_seconds?: number; version_id?: string; made?: boolean; /** What a film made whole calls it, in every version. */ name?: string; /** What it shows of its footage, said the same in every version. */ is?: string }>
  /** What a film made whole has drawn into it besides its shots, and its songs. */
  in_the_picture?: FilmElement[]
  /** What the AI's last change made different in it. */
  film_changed?: FilmEdit[]
  /** null while Clipen is still finding that out. */
  unsaid?: Unsaid[] | null
  caption_language?: CaptionLanguage | null
  /** Where the cover stands; no frame while nobody has chosen one. */
  cover?: { frame: number | null; chosen: boolean } | null
  moved_by_hand?: MovedByHand[]
  revision: { revision_id: string; ordinal: number; summary: string; timeline: EditAgentTimeline }
  references?: ReferenceState
  sent_notes?: { instruction: string | null; base_revision_id?: string | null; created_at: string | null; items: RefinementReference[] } | null
  history: FilmVersion[]
  audio_assets: MusicAsset[]
  component_editing?: ComponentEditing
}
/** A graphic's editable settings, as the review page shows them. */
/** Words and colours a free design marked as editable, with the values its design gives them. */
export type DesignField = { key: string; label: string; value: string }
/** One graphic the AI designed, as the review page edits it. */
export type ComponentSettings = { look_id?: string | null; fields?: { texts: DesignField[]; colors: DesignField[]; faces?: DesignField[]; sizes?: { key: string; label: string; value: number }[] }; edits?: { texts?: Record<string, string>; colors?: Record<string, string>; fonts?: Record<string, string>; sizes?: Record<string, number> }; name: string;
  /** Drawn with the brush over the film: a change is drawn again the same way, which takes a moment. */
  drawn?: boolean
  /** Part of the picture itself (behind people, on a wall): shown a frame at a time while it is changed. */
  in_picture?: boolean; x: number; y: number; shot_start_frame: number; shot_duration_frames: number }
export type LookFont = { key: string; label: string; family: string; css: string }
export type LookColor = { key: string; label: string; value: string; css: string }
/** A look: the typefaces and colours graphics of one kind share. */
export type ComponentLook = { look_id: string; name: string; fonts: LookFont[]; colors: LookColor[]; used_by: number }
export type FontChoice = { family: string; label: string }
export type ComponentEditing = { looks?: ComponentLook[]; font_choices?: FontChoice[]; components: Record<string, ComponentSettings>
  /** Passages the AI painted into the picture itself: on the timeline, but not for dragging. */
  paintings?: string[] }
/** Unsaved changes to one graphic; anything left out stays as it is. */
export type ComponentDraft = { element_id: string; texts?: Record<string, string>; x?: number; y?: number; colors?: Record<string, string>; fonts?: Record<string, string>; sizes?: Record<string, number>; item_id?: string; start_offset_frames?: number; duration_frames?: number; lane?: number; look_id?: string }
export function getProductionWorkbench(projectId: string, runId: string): Promise<ProductionWorkbenchState> {
  return request(`/api/projects/${projectId}/production/${runId}/workbench`)
}
/** One version of the film as its timeline had it, to be looked at and not changed. */
export type EarlierVersion = { revision: { revision_id: string; timeline: EditAgentTimeline }; in_the_picture: FilmElement[]; film_changed: FilmEdit[]; components: string[]; paintings: string[] }
export function getEarlierVersion(projectId: string, runId: string, revisionId: string): Promise<EarlierVersion> {
  return request(`/api/projects/${projectId}/production/${runId}/version/${revisionId}`)
}
/** The film of an earlier version that was let go of to make room: making it again takes no AI, only time. */
export type EarlierMaking = { state: 'ready' | 'making' | 'failed' | 'gone'; progress: number; preview_url: string | null; message?: string }
export function getEarlierFilm(projectId: string, runId: string, revisionId: string): Promise<EarlierMaking> {
  return request(`/api/projects/${projectId}/production/${runId}/version/${revisionId}/film`)
}
export function makeEarlierFilm(csrf: string, projectId: string, runId: string, revisionId: string, stop = false): Promise<EarlierMaking> {
  return command(`/api/projects/${projectId}/production/${runId}/version/${revisionId}/film`, csrf, { request_id: crypto.randomUUID(), stop })
}
export type ReplayStep = { revision_id: string; ordinal: number; summary: string; created_at: string; timeline: EditAgentTimeline
  /** What each shot of a film made whole shows, by its id: every version has ids of its own. */ same?: Record<string, string> }
/** The AI's saved steps after `after`, oldest first, for watching the edit take shape. */
export function getProductionReplay(projectId: string, runId: string, after: number): Promise<{ latest: number; steps: ReplayStep[] }> {
  return request(`/api/projects/${projectId}/production/${runId}/replay?after=${after}`)
}
/** Make an earlier version current again; every other change goes through review notes. */
export function restoreProduction(csrf: string, projectId: string, runId: string, expectedRevision: string, revisionId: string): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/edit`, csrf, { tool: 'restore_revision', arguments: { revision_id: revisionId, summary: t('使用者還原影片版本', "Restored an earlier version") }, expected_revision_id: expectedRevision, mutation_id: crypto.randomUUID() })
}
/** Reword one on-screen graphic; its look, place and timing stay the same. */
export function editComponent(csrf: string, projectId: string, runId: string, expectedRevision: string, draft: ComponentDraft): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/edit`, csrf, { tool: 'edit_component', arguments: { ...draft, summary: t('使用者修改畫面效果', "Edited a graphic") }, expected_revision_id: expectedRevision, mutation_id: crypto.randomUUID() })
}
/** Other typefaces or colours for a look; every graphic using it follows. */
/** A person's correction to one caption: its words, delivery and emphasised words. */
export type CaptionDraft = { element_id: string; text: string; delivery: string; emphasis: string[] }
export function editCaption(csrf: string, projectId: string, runId: string, expectedRevision: string, draft: CaptionDraft): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/edit`, csrf, { tool: 'edit_caption', arguments: { ...draft, summary: t('使用者修改字幕', 'Edited a caption') }, expected_revision_id: expectedRevision, mutation_id: crypto.randomUUID() })
}
export function removeCaption(csrf: string, projectId: string, runId: string, expectedRevision: string, elementId: string): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/edit`, csrf, { tool: 'remove_caption', arguments: { element_id: elementId, summary: t('使用者刪除字幕', 'Removed a caption') }, expected_revision_id: expectedRevision, mutation_id: crypto.randomUUID() })
}
/** Lines Clipen was not sure of, in the words of the person who listened to them. */
export function addCaptions(csrf: string, projectId: string, runId: string, expectedRevision: string, lines: Array<{ cue_id: string; text: string }>): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/edit`, csrf, { tool: 'add_captions', arguments: { lines, summary: t('使用者補上字幕', 'Added captions') }, expected_revision_id: expectedRevision, mutation_id: crypto.randomUUID() })
}
export function editComponentLook(csrf: string, projectId: string, runId: string, expectedRevision: string, look: { look_id: string; fonts?: Record<string, string>; colors?: Record<string, string> }): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/edit`, csrf, { tool: 'edit_component_look', arguments: { ...look, summary: t('使用者修改畫面效果外觀', "Changed a graphic's look") }, expected_revision_id: expectedRevision, mutation_id: crypto.randomUUID() })
}
export function removeComponent(csrf: string, projectId: string, runId: string, expectedRevision: string, elementId: string): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/edit`, csrf, { tool: 'remove_program_component', arguments: { element_id: elementId, summary: t('使用者刪除畫面效果', "Removed a graphic") }, expected_revision_id: expectedRevision, mutation_id: crypto.randomUUID() })
}
export function renderProduction(csrf: string, projectId: string, runId: string, expectedRevision: string): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/render`, csrf, { expected_revision_id: expectedRevision })
}
/** Stops the preview being made; the film and the shots drawn so far stay. */
export function cancelRender(csrf: string, projectId: string, runId: string): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/render_cancel`, csrf, {})
}
/** Frame ranges of the current version a change round is limited to; the AI's saves outside them are refused. */
export type RevisionScope = Array<{ start_frame: number; end_frame: number }>
export function refineProduction(csrf: string, projectId: string, runId: string, expectedRevision: string, instruction: string, musicAssetId?: string, referencesVersion?: number, editingSkillIds?: string[], scope?: RevisionScope, drawAgain = false): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/refine`, csrf, { request_id: crypto.randomUUID(), expected_revision_id: expectedRevision, instruction, consent: true, ...(musicAssetId ? { music_asset_id: musicAssetId } : {}), ...(referencesVersion !== undefined ? { expected_references_version: referencesVersion } : {}), ...(editingSkillIds ? { editing_skill_ids: editingSkillIds } : {}), ...(scope ? { scope } : {}), ...(drawAgain ? { draw_again: true } : {}) })
}
export type ResolveExport = { folder: string; fcpxml: string; shots: number; burned: number; overlays: number; captions: number; music_layers: number; notes: string[] }
/** Write a DaVinci Resolve package into「Clipen 匯出」inside the footage folder. */
export function exportToResolve(csrf: string, projectId: string, runId: string): Promise<ResolveExport> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/resolve`, csrf, {})
}
export type StyleSkill = { ready: boolean; /** A film made whole: its style is written by the AI when asked for. */ whole?: boolean; name?: string; description?: string; in_library?: boolean; notes?: StyleNotes }
/** What the person says about their own style: references they like, and what they never want to see. */
export type StyleNotes = { likes: string; avoid: string }
/** Add this film's editing style to「我的剪輯樣板」; adding again replaces the earlier copy. */
export function addStyleSkill(csrf: string, projectId: string, runId: string, notes?: StyleNotes): Promise<{ skill_id: string; name: string }> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/style_skill_add`, csrf, notes ?? {})
}
/** The written style of a film: whether there is one, and what it is called. left: lines that may still hold something of the film. */
export type FilmStyleState = { state: 'waiting' | 'none' | 'asking' | 'ready' | 'failed'; name?: string; description?: string; error?: string | null; ai?: string; seconds?: number; left?: string[]; in_library?: boolean; older?: boolean }
export function filmStyle(csrf: string, projectId: string, runId: string, does: '' | '_write' | '_stop' | '_save' = '', body: object = {}): Promise<FilmStyleState> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/film_style${does}`, csrf, body)
}
/** How a film is compressed where it has to be: Clipen's own choice, or a smaller file. */
/** The picture saved beside the film when it is exported. chosen: by the person. */
export type FilmCover = { frame: number; by: 'person' | 'ai' | 'auto'; chosen: boolean; picture: string | null; title: { on: boolean; there: boolean; texts: string[]; /** It runs out of the picture. */ wrong?: boolean; /** It could not be drawn. */ failed?: boolean; /** What is written in the film there could not be taken out from under it. */ words_stay?: boolean }; writing: { state: 'asking' | 'failed'; error: string | null } | null }
export function filmCover(csrf: string, projectId: string, runId: string, revision: string, does: '' | '_set' | '_write' | '_stop' = '', set?: { frame?: number | null; title_on?: boolean; words?: Record<string, string> }): Promise<FilmCover> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/cover${does}`, csrf, { expected_revision_id: revision, ...(set ? { set } : {}) })
}

export type FilmExportQuality = 'best' | 'high'
export type FilmExportJob = { export_id: string; revision_id: string; state: 'running' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted'; progress: number; stage: string | null; started_at?: string; kept?: boolean; short_side: number; quality: FilmExportQuality; path: string | null; style_path: string | null; error: string | null; error_code: string | null; /** What it lacks: its title, or all of it. */ cover?: { path: string | null; lacks: 'title' | 'picture' | null } | null; not_drawn?: NotDrawn | null; /** Of a film made anew in 4K: how many shots are there while it runs, and which came out as real 4K when it is done. taken: those enlarged from the 1080p film because they could not be made. */ in_4k?: { done?: number; of?: number; left_seconds?: number | null; shots?: number; real?: number[]; taken?: number[]; drawn_small?: number[] } | null }
/** What 4K would be: which shots have the detail for it, and for a film made anew what it takes. drawn_small: shots with something drawn that is enlarged. there: shots kept from an earlier try. */
export type FilmIn4k = { shots: number; real: number[]; drawn_small: number[]; room?: number; there?: number; kept_bytes?: number; seconds?: [number, number]; measuring?: boolean }
/** About how large the film comes out at one resolution, in bytes: measured on the film itself, or a rough guess. */
export type FilmExportEstimate = { measured: boolean } & Record<FilmExportQuality, { least: number; likely: number; most: number }>
export type FilmExportOptions = { resolutions: Array<{ short_side: number; label: string; /** The finished film is this size already and is saved as it is. */ as_made: boolean; /** Why it cannot be chosen. */ off?: string | null; /** It can be once the footage is connected again. */ footage_away?: boolean }>; in_4k?: FilmIn4k | null; default_resolution: number; qualities: FilmExportQuality[]; default_quality: FilmExportQuality; estimated_sizes?: Record<string, FilmExportEstimate>; measuring?: boolean; place?: FilmExportPlace; job: FilmExportJob | null }
/** Where films are saved: 「Clipen 匯出」 beside the footage, unless the person chose a folder. */
/** Whether what is said is that the disk of the footage is not connected: it holds no more once that is there again. */
export const saysAway = (text: string | null) => /素材磁碟「.+」未連接|找不到原始素材|匯出位置的磁碟未連接|footage disk “.+” is not connected|original footage cannot be found|export location is not connected/.test(text ?? '')
export type FilmExportPlace = { path: string | null; chosen: boolean; /** The disk of the footage, while that is not connected and the film would be saved there. */ away?: string }
/** The sizes this film can be exported at, and the export under way or last finished. */
export function getFilmExport(projectId: string, runId: string, side?: number, quality?: FilmExportQuality): Promise<FilmExportOptions> {
  // How long 4K takes is only tried out while it is chosen.
  return request(`/api/projects/${projectId}/production/${runId}/film-export${side === 2160 ? `?side=2160&quality=${quality ?? 'best'}` : ''}`)
}
/** Throw away the shots kept of a 4K export that was not finished. */
export function clearFilmExport(csrf: string, projectId: string, runId: string): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/film_export_clear`, csrf, {})
}
/** Save this version at the chosen size, into「Clipen 匯出」beside the footage. */
export function startFilmExport(csrf: string, projectId: string, runId: string, expectedRevision: string, shortSide: number, quality: FilmExportQuality): Promise<FilmExportJob> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/film_export`, csrf, { expected_revision_id: expectedRevision, short_side: shortSide, quality })
}
/** Pick where films are saved, in the system's own dialog (null when it was closed), or go back to beside the footage. */
export function placeFilmExport(csrf: string, projectId: string, runId: string, choose: boolean): Promise<FilmExportPlace | null> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/film_export_place`, csrf, { choose })
}
export function cancelFilmExport(csrf: string, projectId: string, runId: string): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/film_export_cancel`, csrf, {})
}
export function revealFilmExport(csrf: string, projectId: string, runId: string): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/film_export_reveal`, csrf, {})
}
export async function getProductionMusic(projectId: string): Promise<MusicAsset[]> {
  return (await request<{ assets: MusicAsset[] }>(`/api/projects/${projectId}/production/music`)).assets
}
export type SoundKind = 'music' | 'voice' | 'effect'
export type FootageMusic = { version_id: string; name: string; duration_seconds: number | null; media_url: string; /** What it is, as the person said or as far as can be measured. */ kind?: SoundKind }
/** What the person says a sound file is; the AI is told so. */
export async function sayWhatSounds(csrf: string, projectId: string, versionId: string, kind: SoundKind): Promise<FootageMusic[]> {
  return (await request<{ files: FootageMusic[] }>(`/api/projects/${projectId}/production/music/footage`, { method: 'PATCH', headers: { 'Content-Type': 'application/json', 'X-Clipen-CSRF': csrf }, body: JSON.stringify({ version_id: versionId, kind }) })).files
}
/** Sound files the footage check found, offered as music without uploading them again. */
export async function getFootageMusic(projectId: string): Promise<FootageMusic[]> {
  return (await request<{ files: FootageMusic[] }>(`/api/projects/${projectId}/production/music/footage`)).files
}
export async function chooseFootageMusic(csrf: string, projectId: string, versionId: string): Promise<MusicAsset> {
  return (await request<{ asset: MusicAsset }>(`/api/projects/${projectId}/production/music/footage`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Clipen-CSRF': csrf }, body: JSON.stringify({ version_id: versionId }) })).asset
}
export function musicListenUrl(projectId: string, assetId: string): string {
  return `/api/projects/${projectId}/production/music/${encodeURIComponent(assetId)}/listen`
}
export async function uploadProductionMusic(csrf: string, projectId: string, file: File): Promise<MusicAsset> {
  return (await request<{ asset: MusicAsset }>(`/api/projects/${projectId}/production/music?filename=${encodeURIComponent(file.name)}`, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Clipen-CSRF': csrf }, body: file })).asset
}

export type SavedPrompt = { prompt_id: string; project_id: string; project_name: string; kind: 'production' | 'refinement'; text: string; created_at: string; source: 'saved' | 'submitted'; run_id?: string; references?: ReferenceState }
export function getProductionPrompts(projectId?: string, offset = 0): Promise<{ prompts: SavedPrompt[]; total: number }> {
  const query = new URLSearchParams({ offset: String(offset), limit: '30', ...(projectId ? { project_id: projectId } : {}) })
  return request(`/api/production/prompts?${query}`)
}
export function saveProductionPrompt(csrf: string, projectId: string, kind: 'production' | 'refinement', text: string): Promise<SavedPrompt> {
  return command(`/api/projects/${projectId}/production/prompts`, csrf, { request_id: crypto.randomUUID(), kind, text })
}

type EditingFrame = { revision_id: string; frame: number; source_item_id: string; image_data_url: string; scope: string; component_box?: { x: number; y: number; width: number; height: number } | null }
/** One still of the current version; with a component draft it shows that graphic's unsaved settings and where it sits. */
export function getEditingFrame(csrf: string, projectId: string, runId: string, revisionId: string, frame: number, signal?: AbortSignal, component?: ComponentDraft, slip?: SlipDraft, without?: string, join?: { item_id: string; settings: Record<string, unknown> }): Promise<EditingFrame> {
  return request(`/api/projects/${projectId}/production/${runId}/workbench/frame`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Clipen-CSRF': csrf }, body: JSON.stringify({ expected_revision_id: revisionId, frame, ...(component ? { component } : {}), ...(slip ? { slip } : {}), ...(without ? { without } : {}), ...(join ? { join } : {}) }), signal })
}

const workbench = (projectId: string, runId: string, what: string) => `/api/projects/${projectId}/production/${runId}/workbench/${what}`
export function lookAtElement(csrf: string, projectId: string, runId: string, revisionId: string, element: string, frame?: number, style?: LetterStyle): Promise<ElementLook> {
  return command(workbench(projectId, runId, 'element'), csrf, { expected_revision_id: revisionId, element, ...(frame === undefined ? {} : { frame }), ...(style ? { style } : {}) })
}
export type SoundChange = { start_frame?: number; gain?: number; gone?: true }
/** A caption where something is said and stood in none, in the film's own design and without an AI. */
export function writeCaption(csrf: string, projectId: string, runId: string, revisionId: string, place: string, words: string): Promise<ElementsMoving> {
  return command(workbench(projectId, runId, 'caption_write'), csrf, { expected_revision_id: revisionId, request_id: crypto.randomUUID(), place, words })
}
/** The shots whose drawing could not be made, once more, without an AI. */
export function makeShotsAgain(csrf: string, projectId: string, runId: string, revisionId: string): Promise<ElementsMoving> {
  return command(workbench(projectId, runId, 'shots_again'), csrf, { expected_revision_id: revisionId, request_id: crypto.randomUUID() })
}
/** All captions of what is said, as it was spoken or in the language of the request; both are in the film, so no AI is asked. */
export function turnCaptions(csrf: string, projectId: string, runId: string, revisionId: string, show: CaptionLanguage['shown']): Promise<ElementsMoving> {
  return command(workbench(projectId, runId, 'caption_language'), csrf, { expected_revision_id: revisionId, request_id: crypto.randomUUID(), show })
}
/** The person wants no caption there, or the mark of it back. */
export function leaveCaptionOut(csrf: string, projectId: string, runId: string, place: string, off = true): Promise<unknown> {
  return command(workbench(projectId, runId, 'caption_leave_out'), csrf, { place, off })
}
/** What was done by hand to what is on the timeline, all at once and without an AI. It may be asked for while the last of it is still being made. */
export function editByHand(csrf: string, projectId: string, runId: string, revisionId: string, changes: HandChange[]): Promise<ElementsMoving> {
  return command(workbench(projectId, runId, 'elements_edit'), csrf, { expected_revision_id: revisionId, request_id: crypto.randomUUID(), changes })
}
/** The last of it that is not in the film yet, taken back. */
export function backByHand(csrf: string, projectId: string, runId: string): Promise<ElementsMoving> {
  return command(workbench(projectId, runId, 'elements_back'), csrf, {})
}
export function elementsMoving(csrf: string, projectId: string, runId: string, stop = false): Promise<ElementsMoving> {
  return command(workbench(projectId, runId, stop ? 'elements_stop' : 'elements_moving'), csrf, {})
}

/** Whether the film without its text, which a live design plays over, is ready for this version; without one, the server makes it in the background. */
export function prepareLiveCut(csrf: string, projectId: string, runId: string, revisionId: string): Promise<{ state: 'ready' | 'rendering' | 'failed'; progress?: number }> {
  return command(`/api/projects/${projectId}/production/${runId}/live-cut`, csrf, { revision: revisionId })
}

/** A graphic as the AI writes it (source live: the call it is writing now) or as a step saved it (source saved, replayed
 * when the AI's provider cannot show its writing). Null source: nothing is being drawn. */
export type Drafting = { source: 'live' | 'saved' | null; streams?: boolean; revision_id?: string; call_id?: string; tool?: string; done?: boolean
  element_id?: string | null; name?: string; start_frame?: number | null; duration_frames?: number; x?: number; y?: number; length?: number
  /** Where to cut its page so each cut draws one more thing (an element opening, a letter of its words). */
  stops?: number[] }
export type SavedGraphic = { revisionId: string; elementId: string }
function draftingQuery(saved?: SavedGraphic) {
  return saved ? `revision=${encodeURIComponent(saved.revisionId)}&element=${encodeURIComponent(saved.elementId)}` : ''
}
/** What the AI's program says of itself: what it does and since when, and when it last gave any sign. speaks: it tells of its thinking as it goes. */
export type AiSigns = { doing: 'asking' | 'thinking' | 'writing' | 'tool' | 'retrying' | 'over'; since: string; at: string; speaks: boolean; tool?: string; said?: string
  retry?: { attempt: number | null; most: number | null; again_at: string | null; why: 'limit' | 'busy' | 'network' } }
/** What one of its calls is about; here: the number of that shot in the film on the page. made: a changed shot is there to be seen. */
export type AiCall = { id: number; at: string } & ({ is: 'at'; tool: string; looks?: Array<{ clip: string; from: number; to: number; here: number[]; version_id: string | null }>; edits?: Array<FilmEdit & { here: number | null }> }
  | { is: 'made'; shot: string; piece: string; seconds: number; here: number | null })
/** Another AI at work for the same film: one that looks at the bare cut, one that looks for songs. */
export type AiBeside = AiSigns & { who: 'second' | 'songs' }
export type Doing = { ai: AiSigns | null; /** The other AIs that run for it just now. */ beside?: AiBeside[]; own: OwnWork | null; calls: AiCall[]; last: number }
export function getDoing(projectId: string, runId: string, after: number): Promise<Doing> {
  return request(`/api/projects/${encodeURIComponent(projectId)}/production/${encodeURIComponent(runId)}/doing?after=${after}`)
}
/** Where a component of the film on the page stands, where that is known without drawing it. */
export function whereItStands(projectId: string, runId: string, element: string): Promise<{ box: [number, number, number, number] | null }> {
  return request(`/api/projects/${encodeURIComponent(projectId)}/production/${encodeURIComponent(runId)}/doing?element=${encodeURIComponent(element)}`)
}
export const pieceUrl = (projectId: string, runId: string, piece: string) => `/api/projects/${encodeURIComponent(projectId)}/production/${encodeURIComponent(runId)}/piece/${encodeURIComponent(piece)}`
export function getDrafting(projectId: string, runId: string, saved?: SavedGraphic, signal?: AbortSignal): Promise<Drafting> {
  return request(`/api/projects/${projectId}/production/${runId}/drafting?${draftingQuery(saved)}`, { signal })
}
/** The graphic's page as far as it is written (upto characters), sealed like any live design. */
export function draftingPage(projectId: string, runId: string, upto: number, saved?: SavedGraphic) {
  return `/api/projects/${encodeURIComponent(projectId)}/production/${encodeURIComponent(runId)}/live/drafting?${draftingQuery(saved)}&upto=${upto}`
}

/** One draft of a graphic or passage the AI painted and looked at, before (or since) it was put in the film. */
export type Sketch = { id: number; painting_id: string; name: string; draft: number; start_frame: number; duration_frames: number
  /** The step of the film it was painted after. */
  ordinal: number; pictures: number; moves: boolean; placed: boolean }
export function getSketches(projectId: string, runId: string): Promise<{ sketches: Sketch[] }> {
  return request(`/api/projects/${projectId}/production/${runId}/sketches`)
}
export function sketchFile(projectId: string, runId: string, name: string) {
  return `/api/projects/${encodeURIComponent(projectId)}/production/${encodeURIComponent(runId)}/sketches/${name}`
}

/** A shot shown from an earlier (negative) or later stretch of its footage, in frames; its place in the film stays. */
export type SlipDraft = { item_id: string; frames: number }
export function slipShot(csrf: string, projectId: string, runId: string, expectedRevision: string, draft: SlipDraft): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/edit`, csrf, { tool: 'slip_clip', arguments: { ...draft, summary: t('使用者微調鏡頭片段', 'Slipped a shot') }, expected_revision_id: expectedRevision, mutation_id: crypto.randomUUID() })
}

/** How a shot becomes the next, as the person left it; null takes it off, and the cut is a plain one again. */
export function editJoin(csrf: string, projectId: string, runId: string, expectedRevision: string, itemId: string, draft: Record<string, unknown> | null): Promise<unknown> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/edit`, csrf, { tool: 'join_shots', arguments: { ...(draft ?? { remove: true }), item_id: itemId, summary: draft ? t('使用者調整接法', 'Changed how two shots join') : t('使用者改成直接切', 'Made it a plain cut') }, expected_revision_id: expectedRevision, mutation_id: crypto.randomUUID() })
}

export type RefinementReference = {
  reference_id: string; kind: 'change' | 'remove' | 'keep' | 'highlight' | 'location' | 'audio' | 'note'; item_id: string
  start_offset_frames: number; duration_frames: number; note: string
  at_offset_frames?: number; explicit_range?: boolean; element_id?: string; element_track?: string; element_text?: string | null
  source_gain_db?: number; fill_music?: boolean; audio_layer_id?: string
  /** A place already handed to the AI in an earlier round, kept as a fact. */
  handed_over?: boolean
  current_range?: { item_id: string; start_frame: number; duration_frames: number; at_frame?: number; element_present?: boolean } | null
}
export type ReferenceState = { version: number; items: RefinementReference[] }
export function updateProductionReference(csrf: string, projectId: string, runId: string, revisionId: string, version: number, change: { reference: RefinementReference } | { delete_id: string }): Promise<ReferenceState> {
  return command(`/api/projects/${projectId}/production/${runId}/workbench/reference`, csrf, { expected_revision_id: revisionId, expected_version: version, mutation_id: crypto.randomUUID(), ...change })
}
