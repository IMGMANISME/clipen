import { t } from './i18n'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { getProductionWorkbench, updateProductionReference } from './api'
import type { ComponentDraft, FilmPreview, ProductionWorkbenchState, RefinementReference, ReferenceState } from './api'
import { ComponentInspector, StillFrame } from './ComponentEditor'
import { SHIFT, componentDraft, openComponent, retime } from './componentEdit'
import type { ComponentEdit } from './componentEdit'
import { readNoteDraft } from './reviewDraft'
import { ReviewTimeline } from './ReviewTimeline'
import { LiveFrame } from './LiveFrame'
import { clips, clock, describeNote, kindLabel, noteKinds, parseClock, placeholders, selfExplained, targetsAt } from './reviewModel'
import type { NoteDraft, NoteForm as Form } from './reviewDraft'

type Props = {
  visible: boolean; projectId: string; csrf: string; runId: string; data: ProductionWorkbenchState; video: FilmPreview | null; disabled: boolean
  /** Why the film cannot be changed right now (for example, a new version is being rendered). */
  locked?: string
  onChanged: (state: ReferenceState) => void; onDirty: (dirty: boolean) => void
  /** Save or remove a graphic; each resolves true once done. */
  onSaveComponent: (draft: ComponentDraft) => Promise<boolean>
  onRemoveComponent: (elementId: string) => Promise<boolean>
  /** Shown in place of the player, e.g. an older version being compared. */
  stage?: ReactNode
  /** Texts and graphics the AI never looked at in this version, marked on the timeline. */
  unreviewed?: string[]
  /** Whether the side panel shows; folded away, the film takes the full width. */
  side?: boolean
  /** The AI's report on its latest change, at the top of the side panel. */
  report?: ReactNode
  /** Where the next change is asked of the AI: under the side panel, or under the film when it is folded away. */
  composer?: ReactNode
}

/** Watch the film, note what to change, and edit its graphics: player, side panel and timeline. */
export function ReviewNotes({ visible, projectId, csrf, runId, data, video, disabled, locked, onChanged, onDirty, onSaveComponent, onRemoveComponent, stage, unreviewed = [], side = true, report, composer }: Props) {
  const timeline = data.revision.timeline
  const fps = timeline.frame_rate.num / timeline.frame_rate.den
  const state = data.references ?? { version: 0, items: [] }
  const player = useRef<HTMLVideoElement>(null)
  const draftKey = `clipen:review-note-draft:${projectId}:${runId}`
  const [draft, setDraft] = useState<NoteDraft | null>(() => {
    try { return readNoteDraft(localStorage.getItem(draftKey)) } catch { return null }
  })
  const form = draft?.revisionId === data.revision.revision_id ? draft.form : null
  const outdated = draft && !form ? draft.form : null
  const [now, setNow] = useState(form?.at ?? 0)
  const [selection, setSelection] = useState<ComponentEdit | null>(null)
  // A caption being watched live; captions change only through notes and the AI.
  const [watching, setWatching] = useState<string | null>(null)
  const captions = data.captions ?? {}
  const watched = watching ? timeline.tracks.find((track) => track.track_id === 'agent-subtitles')?.items.find((item) => item.item_id === watching) : undefined
  const editing = data.component_editing
  const settings = selection ? editing?.components[selection.id] : undefined
  function setForm(value: Form | null) {
    const next = value ? { revisionId: data.revision.revision_id, form: value } : null
    setDraft(next)
    try {
      if (next) localStorage.setItem(draftKey, JSON.stringify(next))
      else localStorage.removeItem(draftKey)
    } catch { /* The mounted form remains usable when storage is unavailable. */ }
  }
  const [busy, setBusy] = useState(false)
  // A new report from the AI opens on its tab; once read or dismissed the notes come back.
  const hasReport = Boolean(report)
  const [tab, setTab] = useState<'report' | 'notes'>(hasReport ? 'report' : 'notes')
  const [reportSeen, setReportSeen] = useState(hasReport)
  if (reportSeen !== hasReport) { setReportSeen(hasReport); setTab(hasReport ? 'report' : 'notes') }
  const [error, setError] = useState('')
  const frame = Math.max(0, Math.min(timeline.duration_frames - 1, Math.round(now * fps)))
  const formFrame = form ? Math.round(form.at * fps) : frame
  const targets = targetsAt(timeline, formFrame)
  const shot = targets[0]
  const layers = (clips(timeline).find((clip) => clip.item_id === shot?.id)?.effects ?? []).filter((effect) => effect.effect_id === 'audio.layers').flatMap((effect) => (effect.parameters.layers ?? []) as Array<Record<string, unknown>>)
  useEffect(() => { onDirty(Boolean(busy || draft)) }, [busy, draft, onDirty])
  useEffect(() => { if (!visible) player.current?.pause() }, [visible])
  function seek(seconds: number) {
    setNow(seconds)
    if (player.current) player.current.currentTime = seconds
  }
  function mark() {
    player.current?.pause()
    const at = player.current ? player.current.currentTime : now
    setSelection(null); setNow(at); setError('')
    setForm({ referenceId: '', at, end: '', kind: outdated?.kind ?? 'change', target: '', note: outdated?.note ?? '', gain: outdated?.gain ?? -12, fill: outdated?.fill ?? true, layer: '' })
  }
  function watchCaption(id: string) {
    if (form) return
    const item = timeline.tracks.find((track) => track.track_id === 'agent-subtitles')?.items.find((entry) => entry.item_id === id)
    if (!item) return
    player.current?.pause()
    setError(''); setSelection(null); setWatching(id)
    seek((item.start_frame + item.duration_frames / 2) / fps)
  }
  function select(id: string) {
    if (form) return
    const edit = openComponent(timeline, editing, id)
    if (!edit) { setError(t('這個元件不能直接編輯，請記一筆注記交給 AI。', 'This graphic cannot be edited directly. Leave a note for the AI instead.')); return }
    player.current?.pause()
    setError(''); setWatching(null); setSelection(edit)
    seek((edit.at + edit.duration / 2) / fps)
  }
  /** A graphic dragged, stretched or moved to another lane on the timeline: an unsaved change, like a drag on the picture. */
  function place(id: string, at: number, duration: number, lane: number) {
    if (form) return
    const base = selection?.id === id ? selection : openComponent(timeline, editing, id)
    if (!base) { setError(t('這個元件不能直接編輯，請記一筆注記交給 AI。', 'This graphic cannot be edited directly. Leave a note for the AI instead.')); return }
    if (selection?.id !== id) { player.current?.pause(); setError('') }
    setSelection({ ...base, ...retime(base, at, duration), lane })
  }
  function step(seconds: number) {
    // Stepping pauses so the mark lands where the user stopped; an open note follows the playhead.
    player.current?.pause()
    const last = (timeline.duration_frames - 1) / fps
    const base = player.current ? player.current.currentTime : now
    const next = Math.max(0, Math.min(last, Math.round((base + seconds) * fps) / fps))
    seek(next)
    if (form) setForm({ ...form, at: next })
  }
  useEffect(() => {
    if (!visible) return
    // "M" marks the current moment and the arrows nudge the playhead, like an editing app.
    function key(event: KeyboardEvent) {
      if (event.key === 'Escape' && selection) { setSelection(null); return }
      if (event.key === 'Escape' && watching) { setWatching(null); return }
      const field = (event.target as HTMLElement | null)?.closest('input, textarea, select, [contenteditable="true"]')
      const otherPlayer = (event.target as HTMLElement | null)?.closest('video')
      if (field || (otherPlayer && otherPlayer !== player.current) || disabled || busy || selection || event.metaKey || event.ctrlKey || event.altKey) return
      if (event.key.toLowerCase() === 'm' && !form) { event.preventDefault(); mark() }
      else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault()
        step((event.key === 'ArrowLeft' ? -1 : 1) * (event.shiftKey ? 1 / fps : 1))
      }
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })
  function edit(item: RefinementReference) {
    if (draft) return
    const range = item.current_range
    if (!range) { setError(t('這筆注記的畫面已被改動，請刪除後在新的位置重新記一筆。', 'The picture under this note has changed. Delete it and add a new one where it belongs.')); return }
    const at = (range.at_frame ?? range.start_frame) / fps
    setSelection(null); seek(at); setError('')
    setForm({ referenceId: item.reference_id, at, end: item.explicit_range ? clock((range.start_frame + range.duration_frames) / fps, true) : '', kind: item.kind, target: item.element_id ?? '', note: item.note, gain: item.source_gain_db ?? -12, fill: item.fill_music ?? true, layer: item.audio_layer_id ?? '' })
  }
  async function mutate(change: { reference: RefinementReference } | { delete_id: string }) {
    if (busy || disabled) return
    setBusy(true); setError('')
    try {
      onChanged(await updateProductionReference(csrf, projectId, runId, data.revision.revision_id, state.version, change))
      if ('reference' in change) setForm(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : t('無法儲存注記。', 'Could not save the note.'))
      try { const latest = await getProductionWorkbench(projectId, runId); if (latest.references) onChanged(latest.references) } catch { /* Keep the draft on failure. */ }
    } finally { setBusy(false) }
  }
  async function finish(work: () => Promise<boolean>, keepOpen = false) {
    if (!selection || busy) return
    const id = selection.id
    setBusy(true); setError('')
    try {
      if (!await work()) return
      // A saved graphic stays open, so the person can keep tuning it; it reopens on the version just saved.
      if (keepOpen) setReopen(id)
      else setSelection(null)
    } finally { setBusy(false) }
  }
  const [reopen, setReopen] = useState<string | null>(null)
  const [seenRevision, setSeenRevision] = useState(data.revision.revision_id)
  if (seenRevision !== data.revision.revision_id) {
    setSeenRevision(data.revision.revision_id)
    if (reopen) { setReopen(null); setSelection(openComponent(timeline, editing, reopen)) }
  }
  const endSeconds = form?.end.trim() ? parseClock(form.end) : null
  const target = targets.find((entry) => entry.id === form?.target)
  let problem = ''
  if (form) {
    if (!shot) problem = t('這個時間點沒有畫面，請換個位置。', 'There is no picture at this moment; pick another.')
    else if (endSeconds !== null && !(endSeconds > form.at)) problem = t('結束時間要晚於標記的時間，例如 2:55。', 'The end must come after the marked moment, for example 2:55.')
    else if (!selfExplained.includes(form.kind) && !form.note.trim()) problem = t('寫下要怎麼改。', 'Say what to change.')
  }
  function save() {
    if (!form || !shot || problem) return
    // A plain mark covers the shot or element pointed at; an end time narrows it.
    let start: number, end: number
    if (endSeconds !== null) { start = formFrame; end = Math.min(shot.end, Math.round(endSeconds * fps)) }
    else if (target?.text) { start = Math.max(shot.start, target.start); end = Math.min(shot.end, target.end) }
    else { start = shot.start; end = shot.end }
    void mutate({ reference: {
      reference_id: form.referenceId || crypto.randomUUID(), kind: form.kind, item_id: shot.id,
      start_offset_frames: start - shot.start, duration_frames: Math.max(1, end - start), note: form.note.trim(),
      at_offset_frames: formFrame - shot.start, explicit_range: endSeconds !== null, ...(target?.text ? { element_id: target.id } : {}),
      ...(form.kind === 'audio' ? { source_gain_db: form.gain, fill_music: form.fill, ...(form.layer ? { audio_layer_id: form.layer } : {}) } : {}),
    } })
  }
  const notes = state.items.map((item) => ({ item, ...describeNote(item, timeline) })).sort((a, b) => (a.at ?? Infinity) - (b.at ?? Infinity))
  // While a graphic is open, show the frame in the middle of where it would appear.
  const editFrame = selection && settings ? Math.min(timeline.duration_frames - 1, selection.at + Math.floor(selection.duration / 2)) : frame

  let panel: ReactNode
  if (selection && settings && editing) panel = <ComponentInspector edit={selection} settings={settings} editing={editing} fps={fps} busy={busy} disabled={disabled || Boolean(locked)} locked={locked}
    onChange={setSelection} onCancel={() => setSelection(null)} onSave={() => void finish(() => onSaveComponent(componentDraft(selection)), true)}
    onRemove={() => void finish(() => onRemoveComponent(selection.id))} />
  else if (watched && captions[watched.item_id]) panel = <div className="rv-inspector">
    <div className="rv-panel-head"><h4>{t('字幕', 'Caption')}</h4><span className="rv-time">{clock(watched.start_frame / fps)}</span>
      <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} onClick={() => setWatching(null)}>×</button></div>
    <p className="rv-caption-text">{watched.text}</p>
    <dl className="rv-caption-facts">
      <dt>{t('語氣', 'Delivery')}</dt><dd>{{ dialogue: t('一般對話', 'Dialogue'), punchline: t('重點句', 'Punchline'), quiet: t('小聲帶過', 'Quiet') }[captions[watched.item_id].delivery] ?? captions[watched.item_id].delivery}</dd>
      {captions[watched.item_id].emphasis.length > 0 && <><dt>{t('強調', 'Emphasis')}</dt><dd>{captions[watched.item_id].emphasis.join('、')}</dd></>}
    </dl>
    <p className="rv-hint">{t('字幕的樣子是 AI 設計的，所有字幕共用同一套；這裡播的是它進場、停留、退場的實際樣子。想改字或改樣子，記一筆注記或在下方寫給 AI。', 'The AI designed how captions look, one design for them all; this plays how it enters, holds and leaves. To change the words or the look, leave a note or tell the AI below.')}</p>
    <div className="rv-row"><button type="button" className="button secondary" onClick={() => { const at = watched.start_frame / fps; setWatching(null); seek(at); mark() }}>{t('記一筆', 'Add note')}</button></div>
  </div>
  else if (form) panel = <fieldset className="rv-note-form" disabled={disabled || busy}>
    <div className="rv-panel-head"><h4>{form.referenceId ? t('修改注記', 'Edit note') : t('記一筆', 'New note')}</h4><span className="rv-time">{clock(form.at, true)}</span>
      <button type="button" className="rv-icon" aria-label={t('取消', 'Cancel')} onClick={() => setForm(null)}>×</button></div>
    <div className="review-chips" role="radiogroup" aria-label={t('要怎麼處理', 'What to do')}>{noteKinds.map(([value, label]) => <button type="button" role="radio" aria-checked={form.kind === value} key={value} className={`review-chip is-${value}`} onClick={() => setForm({ ...form, kind: value })}>{label}</button>)}</div>
    {targets.length > 1 && <div className="review-chips" role="radiogroup" aria-label={t('指的是', 'About')}>{targets.map((entry, index) => <button type="button" role="radio" key={entry.id} aria-checked={index === 0 ? !target?.text : form.target === entry.id} className="review-chip" onClick={() => setForm({ ...form, target: index === 0 ? '' : entry.id })}>{entry.label}</button>)}</div>}
    <textarea aria-label={t('注記說明', 'Note')} rows={3} maxLength={2000} value={form.note} placeholder={placeholders[form.kind]} onChange={(e) => setForm({ ...form, note: e.target.value })} autoFocus
      onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !problem) save() }} />
    {form.kind === 'audio' && <>
      {layers.length > 0 && <label>{t('哪個聲音', 'Which sound')}<select value={form.layer} onChange={(e) => setForm({ ...form, layer: e.target.value })}><option value="">{t('這段素材的原音', "This clip's own sound")}</option>{layers.map((layer) => <option key={String(layer.layer_id)} value={String(layer.layer_id)}>{data.audio_assets.find((asset) => asset.asset_id === layer.asset_id)?.name ?? t('配樂／音效', 'Music or effect')}</option>)}</select></label>}
      <label>{t(`降低音量 ${form.gain} dB`, `Lower to ${form.gain} dB`)}<input aria-label={t('希望降低音量', 'How much quieter')} type="range" min={-60} max={0} step={1} value={form.gain} onChange={(e) => setForm({ ...form, gain: Number(e.target.value) })} /></label>
      <label className="consent-check"><input type="checkbox" checked={form.fill} onChange={(e) => setForm({ ...form, fill: e.target.checked })} />{t('讓配樂補滿這段', 'Let the music fill in')}</label>
    </>}
    <details className="rv-range" open={Boolean(form.end)}><summary>{t('只改其中一段', 'Only part of it')}</summary>
      <div className="rv-row"><input aria-label={t('結束時間', 'End time')} value={form.end} placeholder={t('到 2:55', 'to 2:55')} onChange={(e) => setForm({ ...form, end: e.target.value })} />
        {video && <button type="button" className="button ghost" onClick={() => setForm({ ...form, end: clock(player.current?.currentTime ?? now, true) })}>{t('到目前時間', 'To now')}</button>}</div>
    </details>
    {problem && form.note && <p className="rv-hint">{problem}</p>}
    <div className="rv-row"><button type="button" className="button primary" disabled={Boolean(problem)} onClick={save}>{busy ? t('儲存中…', 'Saving…') : t('記下', 'Save note')}</button>
      <button type="button" className="button ghost" onClick={() => setForm(null)}>{t('取消', 'Cancel')}</button></div>
  </fieldset>
  else panel = <>
    <div className="rv-panel-head"><h4>{t('注記', 'Notes')}</h4>{notes.length > 0 && <span className="rv-count">{notes.length}</span>}
      <button type="button" className="button secondary rv-mark" disabled={disabled || busy} onClick={mark}>{t('記一筆', 'Add note')}<kbd>M</kbd></button></div>
    {outdated && <div className="rv-outdated" role="status"><p>{t(`上一版有一筆沒記下的注記：「${outdated.note}」`, `An unsaved note from the previous version: “${outdated.note}”`)}</p>
      <button type="button" className="button ghost" onClick={() => setForm(null)}>{t('不要了', 'Discard')}</button></div>}
    {notes.length ? <ol className="rv-notes">{notes.map(({ item, at, time, target: label }) => <li key={item.reference_id} className={`is-${item.kind}`}>
      <button type="button" className="rv-note-jump" disabled={at === null} onClick={() => { if (at !== null) seek(at) }} aria-label={t(`跳到 ${time}`, `Go to ${time}`)}>
        <span className="rv-time">{time}</span><span className={`review-kind is-${item.kind}`}>{kindLabel[item.kind]}</span>
        <span className="rv-note-target">{label}</span>
        {item.note && <span className="rv-note-text">{item.note}</span>}
        {(item.current_range?.element_present === false || !item.current_range) && <small>{t('畫面已經改過，AI 會依原始素材找回位置。', 'The picture has changed; the AI finds the spot again from the original footage.')}</small>}
      </button>
      <div className="rv-note-actions"><button type="button" className="rv-text-button" disabled={disabled || busy || Boolean(draft)} onClick={() => edit(item)}>{t('修改', 'Edit')}</button>
        <button type="button" className="rv-text-button" disabled={disabled || busy} onClick={() => void mutate({ delete_id: item.reference_id })}>{t('刪除', 'Delete')}</button></div>
    </li>)}</ol>
      : <div className="rv-empty"><p>{t('看到要改的地方，按 ', 'See something to change? Press ')}<kbd>M</kbd>{t(' 記一筆。', ' to add a note.')}</p><p>{t('想改畫面上的字，點時間線上紫色的元件；拖曳它可以改時間或換軌，拉兩端可以改長度。', 'To change on-screen text, click a purple graphic on the timeline; drag it to move it or change lanes, pull an end to change its length.')}</p></div>}
  </>

  // A note being written or a graphic being edited needs the panel, even when it is folded away.
  const panelShown = side || Boolean(form) || Boolean(selection) || Boolean(watched)
  // The AI's report and the notes share the panel as two tabs; editing takes the whole panel.
  const tabs = Boolean(report) && !form && !selection && !watched
  const showing = tabs ? tab : 'notes'
  return <section className={`rv-studio${panelShown ? '' : ' is-wide'}`} aria-label={t('審片', 'Review')}>
    <div className="rv-stage">
      {stage ?? (selection
        ? <LiveFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={editFrame}
          component={componentDraft(selection)} at={selection.at} duration={selection.duration} limits={SHIFT} onMove={(x, y) => setSelection({ ...selection, x, y })} />
        : watched && captions[watched.item_id]
        ? <LiveFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={editFrame}
          caption={watched.item_id} at={watched.start_frame} duration={watched.duration_frames} />
        : !video
        ? <StillFrame projectId={projectId} csrf={csrf} runId={runId} revisionId={data.revision.revision_id} timeline={timeline} frame={editFrame} />
        : <video ref={player} controls preload="metadata" src={video.media_url} aria-label={t('審片用影片', 'Film under review')} onLoadedMetadata={(e) => { e.currentTarget.currentTime = now }} onTimeUpdate={(e) => setNow(e.currentTarget.currentTime)} onSeeked={(e) => setNow(e.currentTarget.currentTime)} />)}
    </div>
    {panelShown && <aside className={`rv-panel${tabs ? ' has-tabs' : ''}`}>
      {tabs && <div className="rv-tabs" role="tablist">
        <button type="button" role="tab" aria-selected={showing === 'report'} onClick={() => setTab('report')}>{t('AI 說明', 'AI report')}<i aria-hidden="true" /></button>
        <button type="button" role="tab" aria-selected={showing === 'notes'} onClick={() => setTab('notes')}>{t('注記', 'Notes')}{notes.length > 0 && <span className="rv-count">{notes.length}</span>}</button>
      </div>}
      {error && <p role="alert" className="rv-error">{error}</p>}
      {showing === 'report' ? report : panel}
    </aside>}
    {composer}
    <ReviewTimeline unreviewed={unreviewed} timeline={timeline} now={now} video={video?.media_url ?? null} selected={selection?.id ?? watching ?? null} onSelect={form ? undefined : select} liveCaptions={Object.keys(captions)} onSelectCaption={form ? undefined : watchCaption}
      draft={selection ? { id: selection.id, start: selection.at, end: selection.at + selection.duration, lane: selection.lane } : null}
      onPlace={form || disabled || locked || busy ? undefined : place}
      looks={Object.fromEntries(Object.entries(editing?.components ?? {}).flatMap(([id, settings]) => {
        const index = editing?.looks?.findIndex((look) => look.look_id === (id === selection?.id ? selection.look : settings.look_id)) ?? -1
        return index >= 0 ? [[id, { name: editing!.looks![index].name, index }]] : []
      }))}
      onSeek={(seconds) => { seek(seconds); if (form) setForm({ ...form, at: seconds }) }}
      notes={notes.map(({ item, at, target: label }) => ({ id: item.reference_id, at, label: `${kindLabel[item.kind]} ${label}`, kind: item.kind }))} />
  </section>
}
