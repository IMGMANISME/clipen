import { t } from './i18n'
import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { getEditingFrame } from './api'
import type { ComponentDraft, ComponentEditing, ComponentSettings, EditAgentTimeline, SlipDraft } from './api'
import { SHIFT, clamp, componentChanged, retime } from './componentEdit'
import type { ComponentEdit, Values } from './componentEdit'
import { clock, parseClock } from './reviewModel'
import { fieldLabel } from './fieldLabels'

/** A text field that commits a parsed value on Enter or leaving it, so typing is never clamped mid-word. */
function Field({ label, value, format, parse, onCommit, disabled, suffix }: { label: string; value: number; format: (value: number) => string; parse: (text: string) => number; onCommit: (value: number) => void; disabled: boolean; suffix?: string }) {
  const [text, setText] = useState<string | null>(null)
  const commit = () => { if (text === null) return; const parsed = parse(text); if (Number.isFinite(parsed)) onCommit(parsed); setText(null) }
  return <label>{label}<span className="rv-field">
    <input value={text ?? format(value)} disabled={disabled} inputMode="decimal" onChange={(e) => setText(e.target.value)} onBlur={commit}
      onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); commit() } if (e.key === 'Escape') setText(null) }} />{suffix && <em>{suffix}</em>}</span></label>
}

type InspectorProps = {
  edit: ComponentEdit; settings: ComponentSettings; editing: ComponentEditing; fps: number; busy: boolean; disabled: boolean; locked?: string
  onChange: (edit: ComponentEdit) => void; onSave: () => void; onCancel: () => void; onRemove: () => void
}
/** Everything about one graphic: wording, look, typeface, timing; its place is dragged on the picture. */
export function ComponentInspector({ edit, settings, editing, fps, busy, disabled, locked, onChange, onSave, onCancel, onRemove }: InspectorProps) {
  const changed = componentChanged(edit)
  const valid = Object.values(edit.words).every((word) => word.trim())
  const update = (next: Partial<Values>) => onChange({ ...edit, ...next })
  const enter = (e: KeyboardEvent<HTMLInputElement>) => { if (e.key === 'Enter' && changed && valid) onSave() }
  const moved = edit.x !== edit.saved.x || edit.y !== edit.saved.y
  // The design's own words and colours, before any change a person made.
  const designDefaults = { words: Object.fromEntries((settings.fields?.texts ?? []).map((f) => [f.key, f.value])), paints: Object.fromEntries((settings.fields?.colors ?? []).map((f) => [f.key, f.value])) }
  const plainFaces = Object.fromEntries((settings.fields?.faces ?? []).map((f) => [f.key, f.value])), plainSizes = Object.fromEntries((settings.fields?.sizes ?? []).map((f) => [f.key, f.value]))
  const lettersChanged = Boolean(edit.drawn) && (JSON.stringify(edit.faces) !== JSON.stringify(plainFaces) || JSON.stringify(edit.sizes) !== JSON.stringify(plainSizes))
  const designChanged = lettersChanged || JSON.stringify(edit.words) !== JSON.stringify(designDefaults.words) || JSON.stringify(edit.paints) !== JSON.stringify(designDefaults.paints)
  return <div className="rv-inspector">
    <div className="rv-panel-head"><h4>{settings.name}</h4><span className="rv-time">{clock(edit.at / fps)}</span>
      <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={onCancel}>×</button></div>
    {locked && <p className="rv-locked" role="status"><span className="rv-spinner" aria-hidden="true" />{locked}</p>}
    {(settings.fields?.texts ?? []).map((field, index) => <label key={field.key}>{fieldLabel(field, 'texts', index)}
        <input value={edit.words[field.key] ?? ''} maxLength={120} disabled={disabled || busy} onChange={(e) => update({ words: { ...edit.words, [field.key]: e.target.value } })} onKeyDown={enter} /></label>)}
    {edit.drawn && (settings.fields?.faces ?? []).map((field, index, all) => {
      const name = all.length > 1 ? fieldLabel(field, 'texts', index) : '', own = edit.faces?.[field.key] ?? field.value
      const choices = editing.font_choices ?? [], size = edit.sizes?.[field.key] ?? 1
      return <div className="rv-pair" key={field.key}>
        <label>{name ? t(`${name}的字型`, `${name}: typeface`) : t('字型', 'Typeface')}<select value={own} disabled={disabled || busy} onChange={(e) => update({ faces: { ...edit.faces, [field.key]: e.target.value } })}>
          {[own, field.value].filter((family, n, both) => both.indexOf(family) === n && !choices.some((c) => c.family === family)).map((family) => <option key={family} value={family}>{family}</option>)}
          {choices.map((choice) => <option key={choice.family} value={choice.family}>{choice.label}</option>)}</select></label>
        <label>{name ? t(`${name}的大小`, `${name}: size`) : t('大小', 'Size')}<input type="range" min={.4} max={2.5} step={.05} value={size} disabled={disabled || busy} aria-valuetext={`${Math.round(size * 100)}%`}
          onChange={(e) => update({ sizes: { ...edit.sizes, [field.key]: Number(e.target.value) } })} /></label>
      </div> })}
    {(settings.fields?.colors.length ?? 0) > 0 && <div className="rv-colors" role="group" aria-label={t('顏色', 'Colours')}>
      {settings.fields?.colors.map((field, index) => <label key={field.key} className="rv-swatch" data-tip={fieldLabel(field, 'colors', index)}>
        <input type="color" value={edit.paints[field.key] ?? field.value} disabled={disabled || busy} aria-label={fieldLabel(field, 'colors', index)}
          onChange={(e) => update({ paints: { ...edit.paints, [field.key]: e.target.value } })} />
        <span style={{ background: edit.paints[field.key] ?? field.value }} />{fieldLabel(field, 'colors', index)}</label>)}
    </div>}
    {designChanged && <button type="button" className="rv-link" onClick={() => update({ ...designDefaults, ...(edit.drawn ? { faces: plainFaces, sizes: plainSizes } : {}) })}>{t('恢復 AI 的設計', "Back to the AI's design")}</button>}
    {!edit.drawn && (editing.looks?.length ?? 0) > 0 && <label>{t('外觀', 'Look')}<select value={edit.look} disabled={disabled || busy} onChange={(e) => update({ look: e.target.value })}>
      {!edit.saved.look && <option value="">{t('不套外觀', 'No look')}</option>}
      {editing.looks?.map((look) => <option key={look.look_id} value={look.look_id}>{look.name}</option>)}</select></label>}
    {!edit.drawn && <p className="rv-hint">{(settings.fields?.texts.length ?? 0) + (settings.fields?.colors.length ?? 0) > 0
      ? t('版面和動態請 AI 改', 'Ask the AI to change layout and motion')
      : t('要請 AI 改', 'Ask the AI to change it')}</p>}
    <div className="rv-pair">
      <Field label={t('出現', 'Starts')} value={edit.at / fps} format={(value) => clock(value, true)} parse={parseClock} disabled={disabled || busy}
        onCommit={(seconds) => update(retime(edit, seconds * fps, edit.duration))} />
      <Field label={t('長度', 'Length')} suffix={t('秒', 's')} value={edit.duration / fps} format={(value) => value.toFixed(1)} parse={Number} disabled={disabled || busy}
        onCommit={(seconds) => update(retime(edit, edit.at, Math.min(seconds * fps, edit.total - edit.at)))} />
    </div>
    {(moved || edit.at !== edit.saved.at || edit.duration !== edit.saved.duration || edit.lane !== edit.saved.lane) && <p className="rv-hint">
      {moved && <button type="button" className="rv-link" onClick={() => update({ x: edit.saved.x, y: edit.saved.y })}>{t('回到原位', 'Back to where it was')}</button>}
      {(edit.at !== edit.saved.at || edit.duration !== edit.saved.duration || edit.lane !== edit.saved.lane) &&
        <button type="button" className="rv-link" onClick={() => update({ at: edit.saved.at, duration: edit.saved.duration, lane: edit.saved.lane })}>{t('恢復原本的時間', 'Back to its original timing')}</button>}</p>}
    <div className="rv-row">
      <button type="button" className="button primary" disabled={disabled || busy || !changed || !valid} onClick={onSave}>{busy ? t('儲存中…', 'Saving…') : t('儲存', 'Save')}</button>
      <button type="button" className="button ghost" onClick={onCancel}>{t('取消', 'Cancel')}</button>
      <button type="button" className="rv-text-button is-danger" disabled={disabled || busy} onClick={onRemove}>{t('刪除畫面效果', 'Delete graphic')}</button>
    </div>
  </div>
}

type StillProps = {
  projectId: string; csrf: string; runId: string; revisionId: string; timeline: EditAgentTimeline; frame: number
  component?: ComponentDraft; onMove?: (x: number, y: number) => void; limits?: { x: number[]; y: number[] }
  /** A shot slipped in its footage but not saved yet. */
  slip?: SlipDraft
  /** How a shot becomes the next, not saved yet. */
  join?: { item_id: string; settings: Record<string, unknown> }
  /** Told once the picture of what is asked for (or why there is none) is on screen. */
  onShown?: () => void
}
/** A still of the current version, rendered on demand. With a component draft it shows the unsaved
 * graphic and a box around it that can be dragged, or nudged with the arrow keys. */
export function StillFrame({ projectId, csrf, runId, revisionId, timeline, frame, component, slip, join, onMove, onShown, limits = SHIFT }: StillProps) {
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const draftKey = component ? JSON.stringify(component) : ''
  const slipKey = slip ? JSON.stringify(slip) : '', joinKey = join ? JSON.stringify(join) : ''
  const key = `${revisionId}:${frame}:${draftKey}:${slipKey}:${joinKey}`
  // The last answer stays on screen (dimmed) while the next one renders.
  const [shown, setShown] = useState<{ key: string; image: string; error: string; box: { x: number; y: number; width: number; height: number } | null; at: { x: number; y: number } | null }>({ key: '', image: '', error: '', box: null, at: null })
  const surface = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; y: number; clientX: number; clientY: number } | null>(null)
  useEffect(() => {
    const abort = new AbortController()
    const timer = window.setTimeout(() => {
      const draft = draftKey ? JSON.parse(draftKey) as ComponentDraft : undefined
      void getEditingFrame(csrf, projectId, runId, revisionId, frame, abort.signal, draft, slipKey ? JSON.parse(slipKey) as SlipDraft : undefined, undefined, joinKey ? JSON.parse(joinKey) : undefined)
        .then((value) => { if (!abort.signal.aborted) setShown({ key, image: value.image_data_url, error: '', box: value.component_box ?? null, at: draft ? { x: draft.x ?? 0, y: draft.y ?? 0 } : null }) })
        .catch((e) => { if (!abort.signal.aborted) setShown((last) => ({ ...last, key, error: e instanceof Error ? e.message : t('暫時無法讀取畫面。', 'The picture cannot be read right now.') })) })
    }, 300)
    return () => { window.clearTimeout(timer); abort.abort() }
  }, [csrf, projectId, runId, revisionId, frame, draftKey, slipKey, joinKey, key])
  const told = useRef(onShown)
  useEffect(() => { told.current = onShown })
  useEffect(() => { if (shown.key && shown.key === key) told.current?.() }, [shown.key, key])
  const { image, error, box, at } = shown
  // The box follows the pointer at once; the picture catches up when the new still arrives.
  const place = box && at && component && onMove ? { left: box.x + (component.x ?? at.x) - at.x, top: box.y + (component.y ?? at.y) - at.y } : null
  function down(event: PointerEvent<HTMLDivElement>) {
    if (!component || !onMove) return
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { x: component.x ?? 0, y: component.y ?? 0, clientX: event.clientX, clientY: event.clientY }
  }
  function move(event: PointerEvent<HTMLDivElement>) {
    const start = drag.current, rect = surface.current?.getBoundingClientRect()
    if (!start || !rect || !onMove) return
    onMove(clamp(start.x + (event.clientX - start.clientX) / rect.width, limits.x), clamp(start.y + (event.clientY - start.clientY) / rect.height, limits.y))
  }
  function nudge(event: KeyboardEvent<HTMLDivElement>) {
    if (!component || !onMove) return
    const step = event.shiftKey ? .02 : .005
    const delta = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key]
    if (!delta) return
    event.preventDefault(); event.stopPropagation()
    onMove(clamp((component.x ?? 0) + delta[0], limits.x), clamp((component.y ?? 0) + delta[1], limits.y))
  }
  const ratio = timeline.canvas.width / timeline.canvas.height
  const release = () => { drag.current = null }
  return <div className={`rv-still${shown.key !== key && image ? ' is-loading' : ''}`} ref={surface}
    style={{ aspectRatio: `${timeline.canvas.width}/${timeline.canvas.height}`, width: `min(100%, calc(var(--review-frame-height, max(300px, 100vh - 350px)) * ${ratio}))` }}>
    {image ? <img src={image} alt={t(`${clock(frame / fps)} 的畫面`, `The picture at ${clock(frame / fps)}`)} draggable={false} /> : <span className="rv-still-wait">{t('正在取得畫面…', 'Getting the picture…')}</span>}
    {place && box && <div className="rv-grab" role="slider" tabIndex={0} aria-label={t('畫面效果位置，拖曳或用方向鍵移動', 'Graphic position; drag or use the arrow keys')} aria-valuetext={t(`水平 ${Math.round((component?.x ?? 0) * 100)}%，垂直 ${Math.round((component?.y ?? 0) * 100)}%`, `${Math.round((component?.x ?? 0) * 100)}% across, ${Math.round((component?.y ?? 0) * 100)}% down`)}
      style={{ left: `${place.left * 100}%`, top: `${place.top * 100}%`, width: `${box.width * 100}%`, height: `${box.height * 100}%` }}
      onPointerDown={down} onPointerMove={move} onPointerUp={release} onPointerCancel={release} onKeyDown={nudge} />}
    {error && <p className="rv-still-error" role="alert">{error}</p>}
  </div>
}
