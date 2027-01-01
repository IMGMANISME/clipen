import { useEffect, useRef, useState } from 'react'
import { request } from './api'
import { t } from './i18n'
import { Row } from './SetupRows'
import { StudioIcon } from './StudioIcon'
import './brand.css'

type Brand = { fonts: { id: string; family: string; chinese: boolean }[]; colours: string[]; /** For a film: whether it is made with them. */ used?: boolean; /** Typeface files in its footage that cannot be read. */ unread?: string[] }
const FONTS = '.ttf,.otf,.ttc,.otc'
const MOST = 12
/** What they are called wherever they are named. */
export const mine = () => t('我的字型和顏色', 'My typefaces and colours')
const takeOut = (name: string) => t(`拿掉 ${name}`, `Remove ${name}`)
const errorMessage = (error: unknown) => (error instanceof Error ? error.message : String(error))

const set = (csrf: string, path: string, body: object) => request<Brand>(path, { method: 'PATCH', headers: { 'Content-Type': 'application/json', 'X-Clipen-CSRF': csrf }, body: JSON.stringify(body) })
const theFilms = (projectId: string) => `/api/projects/${projectId}/brand`

const Colours = ({ colours }: { colours: string[] }) => <span className="brand-dots" aria-hidden="true">{colours.map((one) => <i key={one} style={{ background: one }} />)}</span>

/** A typeface's name set in the typeface itself; as the rest of the page is until it is there, and where it cannot be shown. */
function InItsOwn({ id, family }: { id: string; family: string }) {
  const [own, setOwn] = useState<string | null>(null)
  useEffect(() => {
    let gone = false
    const face = new FontFace(`clipen-own-${id}`, `url("/api/brand/fonts/${encodeURIComponent(id)}")`)
    face.load().then(() => { if (!gone) { document.fonts.add(face); setOwn(face.family) } }).catch(() => undefined)
    return () => { gone = true; document.fonts.delete(face) }
  }, [id])
  return <span data-tip={family} style={own ? { fontFamily: `"${own.replace(/"/g, '')}"`, fontSize: 17, fontWeight: 400 } : undefined}>{family}</span>
}

/** The person's own typefaces and colours: put down once, there for every film. */
export function BrandDialog({ csrf, onClose }: { csrf: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null), picker = useRef<HTMLInputElement>(null)
  const [brand, setBrand] = useState<Brand | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [colour, setColour] = useState('#e4572e')
  useEffect(() => { if (dialog.current && !dialog.current.open) dialog.current.showModal() }, [])
  useEffect(() => { request<Brand>('/api/brand').then(setBrand).catch((caught: unknown) => setError(errorMessage(caught))) }, [])

  async function change(some: (() => Promise<Brand>)[]) {
    setBusy(true); setError(null)
    for (const one of some) {
      try { setBrand(await one()); window.dispatchEvent(new Event('clipen:brand')) } catch (caught) { setError(errorMessage(caught)) }
    }
    setBusy(false)
  }
  const add = (files: File[]) => change(files.map((file) => () => request<Brand>(`/api/brand?filename=${encodeURIComponent(file.name)}`, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Clipen-CSRF': csrf }, body: file })))
  const colours = (next: string[]) => change([() => set(csrf, '/api/brand', { colours: next })])

  return <dialog ref={dialog} className="rv-dialog brand" aria-labelledby="brand-title" onClose={onClose} onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <div className="rv-dialog-body">
      <div className="set-window-head"><h3 id="brand-title">{mine()}</h3><button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={onClose}>×</button></div>
      <p className="brand-says">{t('放一次，每支片都能用。', 'Put them here once; every film can use them.')}</p>
      {error && <p className="brand-wrong" role="alert">{error}</p>}
      {brand && <>
        <section aria-labelledby="brand-fonts">
          <h4 id="brand-fonts">{t('字型', 'Typefaces')}</h4>
          {brand.fonts.length > 0 && <ul>{brand.fonts.map((one) => <li key={one.id}><InItsOwn id={one.id} family={one.family} />{!one.chinese && <small>{t('沒有中文字', 'No Chinese')}</small>}
            <button type="button" className="rv-icon" disabled={busy} aria-label={takeOut(one.family)} onClick={() => void change([() => request<Brand>(`/api/brand?id=${encodeURIComponent(one.id)}`, { method: 'DELETE', headers: { 'X-Clipen-CSRF': csrf } })])}>×</button></li>)}</ul>}
          <input ref={picker} type="file" multiple hidden accept={FONTS} aria-labelledby="brand-fonts" onChange={(event) => { const files = [...event.target.files ?? []]; event.target.value = ''; void add(files) }} />
          <button type="button" className="button secondary" disabled={busy} onClick={() => picker.current?.click()}><StudioIcon name="plus" size={16} />{t('加字型', 'Add typefaces')}</button>
        </section>
        <section aria-labelledby="brand-colours">
          <h4 id="brand-colours">{t('顏色', 'Colours')}</h4>
          {brand.colours.length > 0 && <ul className="brand-colours">{brand.colours.map((one) => <li key={one}><i style={{ background: one }} aria-hidden="true" /><span>{one}</span>
            <button type="button" className="rv-icon" disabled={busy} aria-label={takeOut(one)} onClick={() => void colours(brand.colours.filter((other) => other !== one))}>×</button></li>)}</ul>}
          {brand.colours.length < MOST && <div className="brand-new"><input type="color" value={colour} aria-labelledby="brand-colours" onChange={(event) => setColour(event.target.value)} />
            <button type="button" className="button secondary" disabled={busy || brand.colours.includes(colour)} onClick={() => void colours([...brand.colours, colour])}><StudioIcon name="plus" size={16} />{t('加這個顏色', 'Add this colour')}</button></div>}
        </section>
      </>}
    </div>
  </dialog>
}

/** Whether this film uses them. There only for somebody who has put some down. */
export function BrandRow({ projectId, csrf, disabled }: { projectId: string; csrf: string; disabled: boolean }) {
  const [brand, setBrand] = useState<Brand | null>(null)
  useEffect(() => {
    let gone = false
    const look = () => { request<Brand>(theFilms(projectId)).then((said) => { if (!gone) setBrand(said) }).catch(() => undefined) }
    look()
    // Put down or taken out in the preferences meanwhile.
    window.addEventListener('clipen:brand', look)
    return () => { gone = true; window.removeEventListener('clipen:brand', look) }
  }, [projectId])
  if (!brand || !(brand.fonts.length || brand.colours.length || brand.unread?.length)) return null
  const label = mine(), some = brand.fonts.length + brand.colours.length > 0
  return <Row label={label}>
    {Boolean(brand.unread?.length) && <span className="set-wrong">{t(`讀不出 ${brand.unread?.join('、')}`, `Cannot read ${brand.unread?.join(', ')}`)}</span>}
    {some && <>
      <span className="brand-has" data-tip={brand.fonts.map((one) => one.family).join('、') || undefined}>{brand.fonts.length === 1 ? brand.fonts[0].family : brand.fonts.length ? t(`${brand.fonts.length} 種字型`, `${brand.fonts.length} typefaces`) : ''}<Colours colours={brand.colours} /></span>
      <button type="button" role="switch" className="prefs-switch" aria-checked={brand.used} aria-label={label} disabled={disabled} onClick={() => { void set(csrf, theFilms(projectId), { used: !brand.used }).then(setBrand).catch(() => undefined) }}><i aria-hidden="true" /></button>
    </>}
  </Row>
}
