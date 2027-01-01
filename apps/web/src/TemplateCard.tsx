import { useEffect, useId, useRef, useState } from 'react'
import { addTemplatePicture, ApiError, getTemplateCard } from './api'
import type { TemplateShown } from './api'
import { t } from './i18n'
import { StudioIcon } from './StudioIcon'

export const libraryCard = (skillId: string) => `/api/production/skill-library/${skillId}/card`
export const filmCard = (projectId: string, runId: string) => `/api/projects/${projectId}/production/${runId}/style-card`

/** Why something was not done, in words: what Clipen says of it, or where the browser could not even hand a file over, that. */
export const saidOf = (error: unknown) => error instanceof ApiError ? error.message : t('沒成功，請再試一次。', 'That did not work. Try again.')

/** What a template is known by: its picture whole, or where it has none, how its name begins. */
export function TemplateCover({ name, src }: { name: string; src: string | null }) {
  return <span className="own-cover" aria-hidden="true">{src ? <img src={src} alt="" loading="lazy" draggable={false} /> : <b>{[...name.trim()][0] ?? ''}</b>}</span>
}

export type TemplateLook = { title: string; picture: string | null }
/** Where the browser, or the app's window, gets the template as one file. */
export const templateFile = (base: string, look: TemplateLook) => `${base}/file?${new URLSearchParams({ title: look.title.trim(), ...(look.picture ? { picture: look.picture } : {}) })}`

/** The picture and the title of one of the person's templates, as they will be: another of its pictures, one from the computer, or none.
    untitled: whoever shows it has the title in a place of its own. */
export function TemplateCard({ base, csrf, disabled, untitled, look, onLook }: { base: string; csrf: string; disabled?: boolean; untitled?: boolean; look: TemplateLook | null; onLook: (look: TemplateLook) => void }) {
  const id = useId()
  const [pictures, setPictures] = useState<string[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const told = useRef(onLook)
  useEffect(() => { told.current = onLook })
  useEffect(() => {
    let gone = false
    getTemplateCard(base).then((card: TemplateShown) => { if (!gone) { setPictures(card.pictures); told.current({ title: card.title, picture: card.picture }) } })
      .catch((e) => { if (!gone) setError(saidOf(e)) })
    return () => { gone = true }
  }, [base])
  async function add(file: File | undefined) {
    if (!file || !look) return
    setBusy(true); setError('')
    try {
      const name = await addTemplatePicture(csrf, base, file)
      setPictures((list) => list.includes(name) ? list : [...list, name])
      onLook({ ...look, picture: name })
    } catch (e) { setError(saidOf(e)) } finally { setBusy(false) }
  }
  if (!look) return error ? <p className="template-look-wrong" role="alert">{error}</p> : <p role="status">{t('讀取中…', 'Loading…')}</p>
  const src = (name: string) => `${base}/pictures/${name}`, off = disabled || busy
  const tile = (key: string, chosen: boolean, label: string, face: React.ReactNode, press: () => void) =>
    <button key={key} type="button" role="radio" aria-checked={chosen} aria-label={label} data-tip={key.length < 8 ? label : undefined} disabled={off} onClick={press}>{face}</button>
  return <div className="template-look">
    <TemplateCover name={look.title} src={look.picture && src(look.picture)} />
    <div className="template-look-pictures" role="radiogroup" aria-label={t('圖片', 'Picture')}>
      {pictures.map((name, n) => tile(name, name === look.picture, t(`第 ${n + 1} 張`, `Picture ${n + 1}`), <img src={src(name)} alt="" draggable={false} />, () => onLook({ ...look, picture: name })))}
      {tile('none', look.picture === null, t('不用圖', 'No picture'), <StudioIcon name="none" size={18} />, () => onLook({ ...look, picture: null }))}
      <button type="button" aria-label={t('選電腦裡的圖', 'Choose one from the computer')} data-tip={t('選電腦裡的圖', 'Choose one from the computer')} disabled={off} onClick={() => picker.current?.click()}><StudioIcon name="plus" size={18} /></button>
      <input ref={picker} type="file" hidden accept="image/jpeg,image/png,image/webp,image/heic,.heic" onChange={(event) => { void add(event.target.files?.[0]); event.target.value = '' }} />
    </div>
    {error && <p className="template-look-wrong" role="alert">{error}</p>}
    {!untitled && <><label htmlFor={`${id}-title`}>{t('標題', 'Title')}</label>
    <input id={`${id}-title`} type="text" maxLength={64} value={look.title} disabled={off} onChange={(event) => onLook({ ...look, title: event.target.value })} /></>}
  </div>
}
