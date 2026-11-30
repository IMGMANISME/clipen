import { t } from './i18n'
import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { ApiError, getEditingClip, getEditingFrame } from './api'
import type { ComponentDraft, ComponentEditing, ComponentSettings, EditAgentTimeline } from './api'
import { X, Y, clamp, componentChanged, retime, shotAt } from './componentEdit'
import type { ComponentEdit, Values } from './componentEdit'
import { clock, parseClock } from './reviewModel'

const colorNames: Array<['accent' | 'paper' | 'ink', string]> = [['accent', t('主色', 'Accent')], ['paper', t('亮色', 'Light')], ['ink', t('暗色', 'Dark')]]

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
  const valid = Boolean(edit.text.trim()) && (!edit.custom || Object.values(edit.words).every((word) => word.trim()))
  const update = (next: Partial<Values>) => onChange({ ...edit, ...next })
  const enter = (e: KeyboardEvent<HTMLInputElement>) => { if (e.key === 'Enter' && changed && valid) onSave() }
  const moved = edit.x !== edit.saved.x || edit.y !== edit.saved.y
  // A free design's own words and colours, before any change a person made.
  const designDefaults = { words: Object.fromEntries((settings.fields?.texts ?? []).map((f) => [f.key, f.value])), paints: Object.fromEntries((settings.fields?.colors ?? []).map((f) => [f.key, f.value])) }
  const designChanged = edit.custom && (JSON.stringify(edit.words) !== JSON.stringify(designDefaults.words) || JSON.stringify(edit.paints) !== JSON.stringify(designDefaults.paints))
  const palette = editing.visual_styles.find((style) => style.id === edit.visual)?.colors ?? { accent: '#e9b44c', paper: '#ffffff', ink: '#111111' }
  return <div className="rv-inspector">
    <div className="rv-panel-head"><h4>{settings.name}</h4><span className="rv-time">{clock(edit.at / fps)}</span>
      <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={onCancel}>×</button></div>
    {locked && <p className="rv-locked" role="status"><span className="rv-spinner" aria-hidden="true" />{locked}</p>}
    {edit.custom ? <>
      {(settings.fields?.texts ?? []).map((field) => <label key={field.key}>{field.label}
        <input value={edit.words[field.key] ?? ''} maxLength={120} disabled={disabled || busy} onChange={(e) => update({ words: { ...edit.words, [field.key]: e.target.value } })} onKeyDown={enter} /></label>)}
      {(settings.fields?.colors.length ?? 0) > 0 && <div className="rv-colors" role="group" aria-label={t('顏色', 'Colours')}>
        {settings.fields?.colors.map((field) => <label key={field.key} className="rv-swatch" title={field.label}>
          <input type="color" value={edit.paints[field.key] ?? field.value} disabled={disabled || busy} aria-label={field.label}
            onChange={(e) => update({ paints: { ...edit.paints, [field.key]: e.target.value } })} />
          <span style={{ background: edit.paints[field.key] ?? field.value }} />{field.label}</label>)}
      </div>}
      {designChanged && <button type="button" className="rv-link" onClick={() => update(designDefaults)}>{t('恢復 AI 的設計', "Back to the AI's design")}</button>}
      {(editing.looks?.length ?? 0) > 0 && <label>{t('外觀', 'Look')}<select value={edit.look} disabled={disabled || busy} onChange={(e) => update({ look: e.target.value })}>
        {!edit.saved.look && <option value="">{t('（較早的元件，沒有外觀）', '(older graphic, no look)')}</option>}
        {editing.looks?.map((look) => <option key={look.look_id} value={look.look_id}>{look.name}</option>)}</select></label>}
      <p className="rv-hint">{(settings.fields?.texts.length ?? 0) + (settings.fields?.colors.length ?? 0) > 0
        ? t('這是 AI 自由設計的元件。想改版面或動畫，在下方寫給 AI 修改。', 'The AI designed this graphic freely. To change its layout or animation, tell the AI below.')
        : t('這是 AI 自由設計的元件，沒有標出可以直接改的文字或顏色。想改它，在下方寫給 AI 修改。', 'The AI designed this graphic freely and marked no text or colours to edit directly. To change it, tell the AI below.')}</p>
    </> : <>
      <label>{t('主要文字', 'Main text')}<span className={`rv-counter${edit.text.trim().length > settings.max_characters ? ' is-over' : ''}`}>{edit.text.trim().length}/{settings.max_characters}</span>
        <input value={edit.text} maxLength={48} autoFocus disabled={disabled || busy} onChange={(e) => update({ text: e.target.value })} onKeyDown={enter} /></label>
      <label>{t('補充文字', 'Supporting text')}<input value={edit.detail} maxLength={48} placeholder={t('可不填', 'Optional')} disabled={disabled || busy} onChange={(e) => update({ detail: e.target.value })} onKeyDown={enter} /></label>
      <div className="rv-pair">
        {editing.visual_styles.length > 1 && <label>{t('樣式', 'Style')}<select value={edit.visual} disabled={disabled || busy} onChange={(e) => update({ visual: e.target.value })}>
          {editing.visual_styles.map((style) => <option key={style.id} value={style.id}>{style.name}</option>)}</select></label>}
        {editing.font_styles.length > 1 && <label>{t('字體', 'Fonts')}<select value={edit.font} disabled={disabled || busy} onChange={(e) => update({ font: e.target.value })}>
          {editing.font_styles.map((font) => <option key={font.id} value={font.id}>{font.name}</option>)}</select></label>}
      </div>
      <div className="rv-look">
        <label className="rv-scale">{t('大小', 'Size')}<span className="rv-counter">{Math.round(edit.scale * 100)}%</span>
          <input type="range" min={60} max={160} step={5} value={Math.round(edit.scale * 100)} disabled={disabled || busy} aria-label={t('元件大小', 'Graphic size')}
            onChange={(e) => update({ scale: Number(e.target.value) / 100 })} /></label>
        <div className="rv-colors" role="group" aria-label={t('顏色', 'Colours')}>
          {colorNames.map(([name, label]) => <label key={name} className="rv-swatch" title={label}>
            <input type="color" value={edit.colors[name] ?? palette[name]} disabled={disabled || busy} aria-label={label}
              onChange={(e) => update({ colors: { ...edit.colors, [name]: e.target.value } })} />
            <span style={{ background: edit.colors[name] ?? palette[name] }} />{label}</label>)}
          {(Object.keys(edit.colors).length > 0 || edit.scale !== 1) && <button type="button" className="rv-link" onClick={() => update({ colors: {}, scale: 1 })}>{t('恢復樣式原樣', 'Reset the style')}</button>}
        </div>
      </div>
    </>}
    <div className="rv-pair">
      <Field label={t('出現', 'Starts')} value={edit.at / fps} format={(value) => clock(value, true)} parse={parseClock} disabled={disabled || busy}
        onCommit={(seconds) => update(retime(edit, seconds * fps, edit.duration))} />
      <Field label={t('長度', 'Length')} suffix={t('秒', 's')} value={edit.duration / fps} format={(value) => value.toFixed(1)} parse={Number} disabled={disabled || busy}
        onCommit={(seconds) => update(retime(edit, edit.at, Math.min(seconds * fps, edit.total - edit.at)))} />
    </div>
    <p className="rv-hint">{t('在畫面上拖曳元件就能移動，方向鍵可以微調；在下方時間線拖曳可以改出現時間或換軌，拉兩端可以改長度。', 'Drag the graphic on the picture to move it; arrow keys nudge it. On the timeline below, drag to change when it appears or its lane, and pull an end to change its length.')}
      {t(`元件從 ${clock(shotAt(edit).start / fps, true)} 開始的鏡頭出現，重剪時會跟著這段素材走，長度可以跨過剪接點。`, ` It sits on the shot starting at ${clock(shotAt(edit).start / fps, true)} and follows that footage when the film is recut; it may run past a cut.`)}
      {moved && <button type="button" className="rv-link" onClick={() => update({ x: edit.saved.x, y: edit.saved.y })}>{t('回到原位', 'Back to where it was')}</button>}
      {(edit.at !== edit.saved.at || edit.duration !== edit.saved.duration || edit.lane !== edit.saved.lane) &&
        <button type="button" className="rv-link" onClick={() => update({ at: edit.saved.at, duration: edit.saved.duration, lane: edit.saved.lane })}>{t('恢復原本的時間', 'Back to its original timing')}</button>}</p>
    <div className="rv-row">
      <button type="button" className="button primary" disabled={disabled || busy || !changed || !valid} onClick={onSave}>{busy ? t('儲存中…', 'Saving…') : t('儲存', 'Save')}</button>
      <button type="button" className="button ghost" onClick={onCancel}>{t('取消', 'Cancel')}</button>
      <button type="button" className="rv-text-button is-danger" disabled={disabled || busy} onClick={onRemove}>{t('刪除元件', 'Delete graphic')}</button>
    </div>
  </div>
}

type StillProps = {
  projectId: string; csrf: string; runId: string; revisionId: string; timeline: EditAgentTimeline; frame: number
  component?: ComponentDraft; onMove?: (x: number, y: number) => void; limits?: { x: number[]; y: number[] }
}
/** A still of the current version, rendered on demand. With a component draft it shows the unsaved
 * graphic and a box around it that can be dragged, or nudged with the arrow keys. */
export function StillFrame({ projectId, csrf, runId, revisionId, timeline, frame, component, onMove, limits = { x: X, y: Y } }: StillProps) {
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const draftKey = component ? JSON.stringify(component) : ''
  const key = `${revisionId}:${frame}:${draftKey}`
  // The last answer stays on screen (dimmed) while the next one renders.
  const [shown, setShown] = useState<{ key: string; image: string; error: string; box: { x: number; y: number; width: number; height: number } | null; at: { x: number; y: number } | null }>({ key: '', image: '', error: '', box: null, at: null })
  const surface = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; y: number; clientX: number; clientY: number } | null>(null)
  // The graphic moving as it will in the film: a short clip made once the person stops changing it.
  const motionKey = draftKey ? `${revisionId}:${draftKey}` : ''
  const [motion, setMotion] = useState<{ key: string; url: string; note: string }>({ key: '', url: '', note: '' })
  const [dragging, setDragging] = useState(false)
  const [still, setStill] = useState(false)
  useEffect(() => {
    if (!motionKey || dragging) return
    const abort = new AbortController()
    const timer = window.setTimeout(() => {
      setMotion((last) => ({ ...last, note: '' }))
      void getEditingClip(csrf, projectId, runId, revisionId, JSON.parse(draftKey) as ComponentDraft, abort.signal)
        .then((value) => {
          if (abort.signal.aborted) return
          // The page plays only blob: media, so the clip's bytes become one.
          const bytes = Uint8Array.from(atob(value.video_data_url.split(',', 2)[1]), (c) => c.charCodeAt(0))
          setMotion({ key: motionKey, url: URL.createObjectURL(new Blob([bytes], { type: 'video/mp4' })), note: '' })
        })
        .catch((e) => {
          if (abort.signal.aborted || (e instanceof ApiError && e.code === 'clip_superseded')) return
          setMotion((last) => ({ ...last, note: e instanceof Error ? e.message : t('暫時無法產生動態預覽。', 'The moving preview cannot be made right now.') }))
        })
    }, 500)
    return () => { window.clearTimeout(timer); abort.abort() }
  }, [csrf, projectId, runId, revisionId, draftKey, motionKey, dragging])
  useEffect(() => () => { if (motion.url) URL.revokeObjectURL(motion.url) }, [motion.url])
  const moving = Boolean(motionKey) && motion.key === motionKey && !dragging && !still
  useEffect(() => {
    const abort = new AbortController()
    const timer = window.setTimeout(() => {
      const draft = draftKey ? JSON.parse(draftKey) as ComponentDraft : undefined
      void getEditingFrame(csrf, projectId, runId, revisionId, frame, abort.signal, draft)
        .then((value) => { if (!abort.signal.aborted) setShown({ key, image: value.image_data_url, error: '', box: value.component_box ?? null, at: draft ? { x: draft.x ?? 0, y: draft.y ?? 0 } : null }) })
        .catch((e) => { if (!abort.signal.aborted) setShown((last) => ({ ...last, key, error: e instanceof Error ? e.message : t('暫時無法讀取畫面。', 'The picture cannot be read right now.') })) })
    // Away from a drag the moving preview asks first, so a free design starts Chrome once for both.
    }, draftKey && !dragging ? 700 : 300)
    return () => { window.clearTimeout(timer); abort.abort() }
  }, [csrf, projectId, runId, revisionId, frame, draftKey, key, dragging])
  const { image, error, box, at } = shown
  // The box follows the pointer at once; the picture catches up when the new still arrives.
  const place = box && at && component && onMove ? { left: box.x + (component.x ?? at.x) - at.x, top: box.y + (component.y ?? at.y) - at.y } : null
  function down(event: PointerEvent<HTMLDivElement>) {
    if (!component || !onMove) return
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { x: component.x ?? 0, y: component.y ?? 0, clientX: event.clientX, clientY: event.clientY }
    setDragging(true)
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
  const release = () => { drag.current = null; setDragging(false) }
  return <div className={`rv-still${shown.key !== key && image ? ' is-loading' : ''}${moving ? ' is-moving' : ''}`} ref={surface}
    style={{ aspectRatio: `${timeline.canvas.width}/${timeline.canvas.height}`, width: `min(100%, calc(max(300px, 100vh - 350px) * ${ratio}))` }}>
    {image ? <img src={image} alt={t(`${clock(frame / fps)} 的畫面`, `The picture at ${clock(frame / fps)}`)} draggable={false} /> : <span className="rv-still-wait">{t('正在取得畫面…', 'Getting the picture…')}</span>}
    {place && box && <div className="rv-grab" role="slider" tabIndex={0} aria-label={t('元件位置，拖曳或用方向鍵移動', 'Graphic position; drag or use the arrow keys')} aria-valuetext={t(`水平 ${Math.round((component?.x ?? 0) * 100)}%，垂直 ${Math.round((component?.y ?? 0) * 100)}%`, `${Math.round((component?.x ?? 0) * 100)}% across, ${Math.round((component?.y ?? 0) * 100)}% down`)}
      style={{ left: `${place.left * 100}%`, top: `${place.top * 100}%`, width: `${box.width * 100}%`, height: `${box.height * 100}%` }}
      onPointerDown={down} onPointerMove={move} onPointerUp={release} onPointerCancel={release} onKeyDown={nudge} />}
    {moving && <video className="rv-still-motion" src={motion.url} autoPlay muted loop playsInline aria-label={t('元件動態預覽', 'The graphic, moving')} />}
    {motionKey && <div className="rv-motion-badge" role="status">
      {motion.note ? <span>{motion.note}</span>
        : motion.key !== motionKey || dragging ? <span><i className="rv-spinner" aria-hidden="true" />{t('正在產生動態預覽…', 'Making the moving preview…')}</span>
          : <><span>{still ? t('靜態畫面', 'Still') : t('動態預覽，和成片一樣', 'Moving, as in the film')}</span>
            <button type="button" onClick={() => setStill(!still)}>{still ? t('看動態', 'Show it moving') : t('看靜態並拖曳位置', 'Show the still to drag it')}</button></>}
    </div>}
    {error && <p className="rv-still-error" role="alert">{error}</p>}
  </div>
}
