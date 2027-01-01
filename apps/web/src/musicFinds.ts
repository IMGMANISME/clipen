import { command, request } from './api'
import type { MusicAsset } from './api'
import { t } from './i18n'

export type MusicFeeling = { tag: string; label: string }
export type FoundSong = {
  catalog_id: string; name: string; creator: string; license: string; license_version: string; source_url: string
  duration_seconds: number; bpm: number | null; matched: string[]; media_url: string
  /** Whether the song's own page states terms that allow a film to use it. */
  confirmed: boolean
  /** Whether the AI found its page on the web; otherwise an open music library listed it. */
  from_the_web: boolean
  /** Whether its page says that nobody sings. */
  says_instrumental: boolean
  /** Why the AI offers it, in its words. */
  why: string | null
}
export type MusicFinds = {
  state: 'idle' | 'searching' | 'ready' | 'failed'; feeling: string; searched: MusicFeeling[]; tracks: FoundSong[]
  error: string | null; feelings: MusicFeeling[]
  /** What the search is doing now. */
  stage: { stage: 'libraries' | 'ai' | 'reading' | 'fetching'; pages?: number; again?: boolean } | null
  /** The AI that looks on the web, if one is ready; and why these songs came without it, if they did. */
  ai: string | null; without_ai: string | null
  /** How many pages the AI named in this search; null when it was not asked. */
  pages_named: number | null
  /** The commonest reason those pages gave no song, and how many had it. */
  why_none: { why: string; pages: number } | null
}

const root = (projectId: string) => `/api/projects/${projectId}/production/music/finds`

export async function getMusicFinds(projectId: string): Promise<MusicFinds> {
  return (await request<{ finds: MusicFinds }>(root(projectId))).finds
}
/** Looks for songs: the AI in use reads the words and searches the web, and Clipen checks what it names. */
export async function findMusic(csrf: string, projectId: string, feeling: string, tags: string[], seconds?: number): Promise<MusicFinds> {
  return (await command<{ finds: MusicFinds }>(root(projectId), csrf, { feeling, tags, ...(seconds ? { seconds } : {}) })).finds
}
export async function tellMusicFinds(csrf: string, projectId: string, name: 'more' | 'cancel'): Promise<MusicFinds> {
  return (await command<{ finds: MusicFinds }>(`${root(projectId)}/commands/${name}`, csrf, {})).finds
}
export async function chooseFoundSong(csrf: string, projectId: string, catalogId: string): Promise<MusicAsset> {
  return (await command<{ asset: MusicAsset }>(`${root(projectId)}/commands/choose`, csrf, { catalog_id: catalogId })).asset
}

/** The licence as credits write it; a song whose page says nothing clear carries that wherever it is shown. */
export function licenceName(license: string, version: string): string {
  if (license === 'unconfirmed') return t('授權狀態未確認', 'Licence not confirmed')
  if (license === 'pd') return t('公有領域', 'Public domain')
  return license === 'cc0' ? 'CC0' : license === 'by' ? `CC BY ${version}`.trim() : license
}

/** The songs in a film whose page says nothing clear about their terms, each once, with that page. */
export function unconfirmedMusic(music: Array<{ name: string; provenance: { license?: string; source_url?: string } }>): Array<{ name: string; url?: string }> {
  const unclear = music.filter((song) => song.provenance.license === 'unconfirmed')
  return [...new Map(unclear.map((song) => [song.name, { name: song.name, url: song.provenance.source_url }])).values()]
}

/** What is happening while the person waits. */
export function searchingText(finds: Pick<MusicFinds, 'stage' | 'tracks' | 'ai'>): string {
  if (finds.tracks.length) return t(`找到 ${finds.tracks.length} 首了，可以先聽。`, `${finds.tracks.length} found so far; you can start listening.`)
  if (finds.stage?.stage === 'ai' && finds.stage.again) return t('還在找…', 'Still looking…')
  if (finds.stage?.stage === 'ai') return t('正在找…', 'Looking…')
  if (finds.stage?.stage === 'reading' && finds.stage.pages) return t('正在確認授權…', 'Checking licences…')
  if (finds.stage?.stage === 'fetching') return t('快好了…', 'Nearly there…')
  return t('正在找歌…', 'Looking for songs…')
}

/** Why the AI brought no song from the web in this search; empty when it was not asked. */
export function noneFromTheAi(finds: Pick<MusicFinds, 'ai' | 'without_ai' | 'pages_named' | 'why_none'>): string {
  if (finds.without_ai) return t(`只找了公開音樂庫：${finds.without_ai}`, `Only open music libraries: ${finds.without_ai}`)
  if (finds.pages_named === null) return ''
  return finds.pages_named ? t('沒找到能用的歌。', 'No usable song was found. ') : t('沒找到歌。', 'No songs were found. ')
}
/** Offered first; the rest wait behind "more". */
export const COMMON = ['calm', 'chill', 'upbeat', 'happy', 'uplifting', 'nostalgic', 'energetic', 'cinematic', 'piano', 'acoustic', 'lofi', 'jazz']
export const MOST = 4

/** One more feeling, or one fewer; never more than are searched at once. */
export function withFeeling(tags: string[], tag: string): string[] {
  if (tags.includes(tag)) return tags.filter((one) => one !== tag)
  return tags.length < MOST ? [...tags, tag] : tags
}

/** What to ask the AI for when the person takes another song in a finished film. */
export function swapRequest(name: string): string {
  return t(`把配樂換成「${name}」。剪點、動作和字幕出現的時間照新歌重新對好，鏡頭和其他部分保留。`, `Change the music to “${name}”. Line the cuts, movement and captions up with the new song; keep the shots and everything else.`)
}
