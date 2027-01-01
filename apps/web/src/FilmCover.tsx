import { useEffect, useRef, useState } from 'react'
import { filmCover, type FilmCover } from './api'
import { t } from './i18n'
import { StudioIcon } from './StudioIcon'

/** The cover that is saved beside the film: as it will be, and its title, which is only there when it is wanted. */
export function FilmCoverChoice({ projectId, runId, csrf, revisionId, onCover }: { projectId: string; runId: string; csrf: string; revisionId: string; onCover?: (cover: { frame: number; chosen: boolean }) => void }) {
  const [cover, setCover] = useState<FilmCover | null>(null)
  const [words, setWords] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const asked = useRef(0)
  async function ask(...what: Parameters<typeof filmCover> extends [unknown, unknown, unknown, unknown, ...infer Rest] ? Rest : never) {
    const turn = ++asked.current, before = cover
    setBusy(true); setError('')
    try {
      const next = await filmCover(csrf, projectId, runId, revisionId, ...what)
      // Only the last thing that was asked for says what it is now.
      if (turn !== asked.current) return
      setCover(next); setWords({}); onCover?.(next)
    } catch (e) { if (turn === asked.current) { setError(e instanceof Error ? e.message : String(e)); if (before) setCover(before) } }
    finally { if (turn === asked.current) setBusy(false) }
  }
  useEffect(() => { void ask(); return () => { asked.current++ } }, [projectId, runId, revisionId]) // eslint-disable-line react-hooks/exhaustive-deps
  const writing = cover?.writing?.state === 'asking'
  useEffect(() => {
    if (!writing) return
    const timer = window.setInterval(() => { void filmCover(csrf, projectId, runId, revisionId).then((next) => { if (next.writing?.state !== 'asking') { setCover(next); setWords({}) } }).catch(() => { /* The next tick asks again. */ }) }, 1500)
    return () => window.clearInterval(timer)
  }, [writing, csrf, projectId, runId, revisionId])
  const title = cover?.title
  const lines = title?.there && title.texts.length ? title.texts : ['']
  /** What was written goes in once the person is through with a line. */
  function put(was: string) {
    const now = (words[was] ?? was).trim()
    if (now && now !== was) void ask('_set', { words: { [was]: now } })
    else setWords(({ [was]: _, ...rest }) => rest)
  }
  return <div className="rv-cover" role="group" aria-label={t('封面', 'Cover')}>
    <span className="rv-cover-name">{t('封面', 'Cover')}</span>
    <div className="rv-cover-picture" aria-busy={busy || writing}>{cover?.picture ? <img src={cover.picture} alt={t('這支片的封面', 'The cover of this film')} /> : <StudioIcon name="cover" size={24} />}</div>
    <div className="rv-cover-side">
      <label className="rv-cover-title"><input type="checkbox" checked={title?.on === true} disabled={!cover || writing} onChange={(e) => { const on = e.target.checked; setCover((value) => value && { ...value, title: { ...value.title, on } }); void ask('_set', { title_on: on }) }} />{t('加標題', 'Add a title')}</label>
      {title?.on ? <>
        {lines.map((was) => <input key={was} type="text" value={words[was] ?? was} maxLength={80} disabled={writing} placeholder={t('寫幾個字', 'A few words')} aria-label={t('封面標題', 'The title')}
          onChange={(e) => setWords({ ...words, [was]: e.target.value })} onBlur={() => put(was)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) e.currentTarget.blur() }} />)}
        <div className="rv-cover-ai">{writing ? <button type="button" className="button secondary" onClick={() => void ask('_stop')}>{t('停下', 'Stop')}</button>
          : <button type="button" className="button secondary" disabled={busy} onClick={() => void ask('_write')}><StudioIcon name="sparkle" size={16} />{title.there ? t('讓 AI 重寫', 'Have the AI rewrite it') : t('讓 AI 寫', 'Have the AI write it')}</button>}
          <small>{writing ? t('AI 正在寫', 'The AI is writing') : t('會用一點額度', 'Uses a little of your quota')}</small></div>
      </> : <p>{t('停在喜歡的畫面，按播放列的', 'Stop on a picture you like and press ')}<StudioIcon name="cover" size={14} />{t('就能換', ' under the film to change it')}</p>}
      {cover?.chosen && !title?.on && <button type="button" className="rv-link" disabled={busy} onClick={() => void ask('_set', { frame: null })}>{t('換回自動挑的', 'Choose it for me')}</button>}
      {title?.on && title.failed && !busy && <p role="status">{t('標題沒畫出來', 'The title could not be drawn')}</p>}
      {title?.on && title.words_stay && !title.failed && !busy && <p role="status">{t('字拿不掉，換一格', 'The film’s own words are still there; try another picture')}</p>}
      {title?.on && title.wrong && !busy && <p role="status">{t('字超出畫面了，短一點', 'It runs out of the picture; make it shorter')}</p>}
      {(error || cover?.writing?.error) && <p role="alert">{error || cover?.writing?.error}</p>}
    </div>
  </div>
}
