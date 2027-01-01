import { t } from './i18n'
import { clock } from './reviewModel'
import { joinChanged, knobs, opened, read, seen, turned, ways } from './joinEdit'
import type { JoinEdit } from './joinEdit'

type Props = {
  edit: JoinEdit; fps: number; busy: boolean; disabled: boolean
  onChange: (edit: JoinEdit) => void; onSave: () => void; onCancel: () => void; onRemove: () => void
}

/** How one shot becomes the next, changed by hand: the picture follows every knob, and one slider goes through it. */
export function JoinInspector({ edit, fps, busy, disabled, onChange, onSave, onCancel, onRemove }: Props) {
  const { settings } = edit, off = disabled || busy
  const set = (next: JoinEdit['settings']) => onChange({ ...edit, settings: next })
  const things = [settings.of, settings.to].filter((name): name is string => typeof name === 'string')
  return <div className="rv-inspector">
    <div className="rv-panel-head"><h4>{t('接法', 'How the shots join')}</h4><span className="rv-time">{clock(edit.cut / fps)}</span>
      <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={onCancel}>×</button></div>
    <label>{t('看哪一刻', 'Which moment')}<input type="range" min={0} max={1} step={.02} value={edit.at} onChange={(e) => onChange({ ...edit, at: Number(e.target.value) })} aria-valuetext={`${Math.round(edit.at * 100)}%`} /></label>
    <label>{t('怎麼換', 'How it changes')}<select value={String(settings.open ?? 'cut')} disabled={off} onChange={(e) => set(opened(settings, e.target.value))}>
      {ways(edit).map(({ value, label }) => <option key={value} value={value}>{label}</option>)}</select></label>
    {things.length > 0 && <p className="rv-hint">{things.length > 1 ? t('要換別的東西，請 AI 改', 'To use something else, ask the AI')
      : t('要換別的東西，請 AI 改', 'To use something else, ask the AI')}</p>}
    {knobs(settings).map((knob) => {
      const value = read(settings, knob)
      return <label key={`${knob.group ?? ''}${knob.key}`}><span className="rv-knob">{knob.label}<output>{Math.round(value * 100) / 100}</output></span>
        <input type="range" min={Math.min(knob.min, value)} max={Math.max(knob.max, value)} step={knob.step} value={value} disabled={off} onChange={(e) => set(turned(settings, knob, Number(e.target.value)))} /></label>
    })}
    {!seen(settings) && <p className="rv-hint">{t('跟直接切一樣', 'Same as a plain cut')}</p>}
    <div className="rv-row">
      <button type="button" className="button primary" disabled={off || !joinChanged(edit) || !seen(settings)} onClick={onSave}>{busy ? t('儲存中…', 'Saving…') : t('儲存', 'Save')}</button>
      <button type="button" className="button ghost" onClick={onCancel}>{t('取消', 'Cancel')}</button>
      <button type="button" className="rv-text-button is-danger" disabled={off} onClick={onRemove}>{t('改成直接切', 'Make it a plain cut')}</button>
    </div>
  </div>
}
