import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import type { AspectRatio } from './api'
import { LENGTH_CHOICES, lengthText, rangeText } from './filmLength'
import { t } from './i18n'
import { listKeys, Pop } from './Pop'
import { captionsText, FromRequest } from './RequestSettings'
import type { Settled } from './requestSettings'
import { StudioIcon } from './StudioIcon'
import './setup.css'

/** One setting of the film: its name, and at the other end what it is set to. */
export function Row({ label, written, children }: { label: string; /** Filled in from the person's words. */ written?: boolean; children: ReactNode }) {
  return <div className="set-row"><span className="set-name">{label}{written && <FromRequest />}</span><div className="set-value">{children}</div></div>
}

export const Value = ({ children }: { children: ReactNode }) => <><span>{children}</span><span className="ai-caret" aria-hidden="true"><StudioIcon name="chevron" size={14} /></span></>

const SHAPES: Array<[AspectRatio, number, number, () => string]> = [
  ['16:9', 16, 9, () => t('橫式・YouTube', 'Landscape · YouTube')],
  ['9:16', 9, 16, () => t('直式・Reels、Shorts、TikTok', 'Vertical · Reels, Shorts, TikTok')],
  ['1:1', 1, 1, () => t('方形・貼文', 'Square · Posts')],
  ['4:5', 4, 5, () => t('直式貼文・Instagram', 'Portrait post · Instagram')],
]

/** The film's shape; footage of another shape is cropped to fill it. */
export function ShapeRow({ value, written, disabled, suggested, onChange, onSuggested }: { value: AspectRatio; written: boolean; disabled: boolean
  /** The shape the template is made for, where another one is chosen. */
  suggested?: AspectRatio; onChange: (value: AspectRatio) => void; onSuggested: () => void }) {
  return <Row label={t('比例', 'Shape')} written={written}>
    {suggested && <button type="button" className="link-button" disabled={disabled} onClick={onSuggested}>{t(`樣板建議 ${suggested}`, `Template suggests ${suggested}`)}</button>}
    <div className="set-shapes" role="radiogroup" aria-label={t('畫面比例', 'Shape')}>
      {SHAPES.map(([ratio, across, down, use]) => <button key={ratio} type="button" role="radio" aria-checked={value === ratio} data-tip={use()} aria-label={`${ratio} · ${use()}`} disabled={disabled} onClick={() => onChange(ratio)}>
        <i aria-hidden="true" style={{ aspectRatio: `${across} / ${down}`, [across >= down ? 'width' : 'height']: '14px' }} />{ratio}</button>)}
    </div>
  </Row>
}

/** How long the film is: the template's own length, one of the usual ones, or any number of seconds. */
export function LengthRow({ seconds, custom, valid, written, disabled, auto, onChange }: { seconds: string; custom: boolean; valid: boolean; written: boolean; disabled: boolean; auto: [number, number] | null
  onChange: (seconds: string, custom: boolean) => void }) {
  const autoText = auto ? t(`自動（約 ${rangeText(auto)}）`, `Auto (~${rangeText(auto)})`) : t('自動', 'Auto')
  const none = seconds.trim() === '', now = Math.round(Number(seconds))
  const field = useRef<HTMLInputElement>(null)
  const option = (chosen: boolean, text: string, press: () => void) => <button key={text} type="button" role="option" aria-selected={chosen} onClick={press}><span>{text}</span>{chosen && <StudioIcon name="check" size={16} />}</button>
  return <Row label={t('片長', 'Length')} written={written}>
    {!valid && <span className="set-wrong" role="alert">{t('10 到 1200 秒', '10 to 1200 seconds')}</span>}
    <Pop end width={210} className="ai-chip" disabled={disabled} label={t('片長', 'Length')} face={<Value>{none ? custom ? t('還沒填好', 'Not set') : autoText : valid ? lengthText(now) : `${seconds} s`}</Value>}>
      {(close) => <div className="ai-list" role="listbox" aria-label={t('片長', 'Length')} onKeyDown={listKeys}>
        {option(none && !custom, autoText, () => { onChange('', false); close() })}
        {LENGTH_CHOICES.map((one) => option(!custom && !none && now === one, lengthText(one), () => { onChange(String(one), false); close() }))}
        {option(custom, t('自訂', 'Custom'), () => { onChange(seconds, true); window.requestAnimationFrame(() => field.current?.focus()) })}
        {custom && <label className="set-seconds"><input ref={field} type="number" min={10} max={1200} step={1} inputMode="numeric" value={seconds} placeholder="75" aria-label={t('片長（秒）', 'Length (seconds)')} aria-invalid={!valid}
          onChange={(event) => onChange(event.target.value, true)} onKeyDown={(event) => { event.stopPropagation(); if (event.key === 'Enter') close() }} />{t('秒', 'seconds')}</label>}
      </div>}
    </Pop>
  </Row>
}

/** Whether speech is written on the film, and in which language where another one is spoken than the person writes in. */
export function CaptionsRow({ settled, spoken, disabled, onChange, onSpoken }: { settled: Settled['captions']; spoken: boolean; disabled: boolean; onChange: (value: Settled['captions']['value']) => void; onSpoken: (spoken: boolean) => void }) {
  const option = (chosen: boolean, text: string, press: () => void, tip?: string) => <button key={text} type="button" role="option" aria-selected={chosen} data-tip={tip} onClick={press}><span>{text}</span>{chosen && <StudioIcon name="check" size={16} />}</button>
  return <Row label={t('講話字幕', 'Captions')} written={settled.written}>
    <Pop end width={190} className="ai-chip" disabled={disabled} label={t('講話字幕', 'Captions')} face={<Value>{captionsText(settled.value)}{spoken && settled.value !== 'none' ? ` · ${t('原文', 'As spoken')}` : ''}</Value>}>
      {(close) => <>
        <div className="ai-list" role="listbox" aria-label={t('講話字幕', 'Captions')} onKeyDown={listKeys}>
          {(['free', 'wanted', 'none'] as const).map((value) => option(settled.value === value, captionsText(value), () => { onChange(value); close() }))}
        </div>
        {settled.value !== 'none' && <div className="ai-list set-second" role="listbox" aria-label={t('字幕的語言', 'Their language')} onKeyDown={listKeys}>
          {option(!spoken, t('翻譯', 'Translated'), () => { onSpoken(false); close() }, t('和你打字的語言一樣就不翻', 'Speech in the language you write in stays as it is'))}
          {option(spoken, t('原文', 'As spoken'), () => { onSpoken(true); close() })}
        </div>}
      </>}
    </Pop>
  </Row>
}

/** A setting too large for a small menu: a window over the page. What is in it stays there while it is closed. */
export function WindowRow({ label, value, written, disabled, children }: { label: string; value: ReactNode; written?: boolean; disabled: boolean; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    if (open && !dialog.current?.open) dialog.current?.showModal()
    if (!open && dialog.current?.open) dialog.current.close()
  }, [open])
  return <Row label={label} written={written}>
    <button type="button" className="pop-button ai-chip" aria-haspopup="dialog" aria-label={label} disabled={disabled} onClick={() => setOpen(true)}><Value>{value}</Value></button>
    <dialog ref={dialog} className="rv-dialog set-window" aria-label={label} onClose={() => setOpen(false)} onClick={(event) => { if (event.target === event.currentTarget) setOpen(false) }}>
      <div className="rv-dialog-body">
        <div className="set-window-head"><h3>{label}</h3><button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={() => setOpen(false)}>×</button></div>
        {children}
      </div>
    </dialog>
  </Row>
}
