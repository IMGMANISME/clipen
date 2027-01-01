import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { Seen } from './features'
import type { ElementLook, ElementMove, ElementsMoving, FilmElement, LetterStyle, Letters, PartType } from './api'
import { SAFE, align } from './elementAlign'
import type { Box, Guide } from './elementAlign'
import { WHOLE, apart, coloursOf, laidOut, placeOf, sizeOf, styled, typeOf } from './elementParts'
import { english, t } from './i18n'
import { StudioIcon } from './StudioIcon'
import { elementLabels } from './timelineTracks'

const PULL = 8  // screen pixels
const CORNERS = [[0, 0], [1, 0], [0, 1], [1, 1]] as const

/** The picture with one component taken out of it and laid over it, to be dragged; the other components are only outlined. */
export function ElementStage({ look, part, error, canvas, moves, onMove, onSize, onPart, disabled }: {
  look: ElementLook | null; part: number; error: string; canvas: { width: number; height: number }; moves: Record<string, ElementMove>; onMove: (x: number, y: number) => void
  /** So many times as large as it was designed, with one of its corners staying where it is. */ onSize: (times: number, corner: readonly [number, number], at: [number, number]) => void; onPart: (n: number) => void; disabled: boolean
}) {
  const frame = useRef<HTMLDivElement>(null)
  const grab = useRef<{ x: number; y: number; from: Box } | null>(null)
  // A corner that is pulled: the one across from it stays, and it goes along the line between them.
  const pull = useRef<{ corner: readonly [number, number]; at: [number, number]; along: [number, number]; from: Box; size: number } | null>(null)
  const [guides, setGuides] = useState<Guide[]>([])
  const move = look ? moves[look.element] : undefined, box = look && placeOf(look, move, part)
  const share = (value: number, of: number) => `${(value / of) * 100}%`
  const others = (look?.others ?? []).map(({ id, box: [x, y, w, h] }): Box => [x + (moves[id]?.by[0] ?? 0), y + (moves[id]?.by[1] ?? 0), w, h])
  const beside = part === WHOLE ? [] : (look?.parts ?? []).filter((one) => one.n !== part).map((one) => ({ ...one, at: placeOf(look!, move, one.n)! }))
  const across = () => (frame.current?.getBoundingClientRect().width ?? canvas.width) / canvas.width
  const free = Boolean(box && look && !look.fills && !disabled)

  function press(event: PointerEvent<HTMLDivElement>) {
    if (!box || !free) return
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    event.currentTarget.focus()
    grab.current = { x: event.clientX, y: event.clientY, from: box }
  }
  function takeCorner(event: PointerEvent<HTMLElement>, corner: readonly [number, number]) {
    if (!box || !free) return
    event.preventDefault(); event.stopPropagation()
    event.currentTarget.closest<HTMLElement>('.rv-element-box')?.setPointerCapture(event.pointerId)
    const still = [1 - corner[0], 1 - corner[1]] as const, along: [number, number] = [(corner[0] - still[0]) * box[2], (corner[1] - still[1]) * box[3]]
    pull.current = { corner: still, at: [box[0] + still[0] * box[2], box[1] + still[1] * box[3]], along, from: box, size: sizeOf(look!, move)[0] ?? 1 }
  }
  function stretch(event: PointerEvent<HTMLDivElement>) {
    const held = pull.current, edge = frame.current?.getBoundingClientRect()
    if (!held || !edge) return
    const x = (event.clientX - edge.left) / across() - held.at[0], y = (event.clientY - edge.top) / across() - held.at[1], [a, b] = held.along
    const to = Math.max(12 / Math.max(held.from[2], held.from[3]), (x * a + y * b) / (a * a + b * b))
    onSize(to * held.size, held.corner, held.at)
  }
  function drag(event: PointerEvent<HTMLDivElement>) {
    if (pull.current) { stretch(event); return }
    const held = grab.current
    if (!held) return
    const by = across()
    let x = held.from[0] + (event.clientX - held.x) / by, y = held.from[1] + (event.clientY - held.y) / by
    // Shift keeps it on one line, as drawing programs do; with ⌘ or Ctrl nothing pulls it.
    if (event.shiftKey) { if (Math.abs(x - held.from[0]) > Math.abs(y - held.from[1])) y = held.from[1]; else x = held.from[0] }
    const to = align([x, y, held.from[2], held.from[3]], canvas, [...others, ...beside.map((one) => one.at)], event.metaKey || event.ctrlKey ? 0 : PULL / by)
    setGuides(to.guides)
    onMove(event.shiftKey && x === held.from[0] ? x : to.x, event.shiftKey && y === held.from[1] ? y : to.y)
  }
  function drop() { grab.current = null; pull.current = null; setGuides([]) }
  function nudge(event: KeyboardEvent<HTMLDivElement>) {
    const step = ({ ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] } as Record<string, [number, number]>)[event.key]
    if (!step || !box || !free) return
    event.preventDefault(); event.stopPropagation()
    const by = event.shiftKey ? 10 : 1
    onMove(box[0] + step[0] * by, box[1] + step[1] * by)
  }

  return <div className="rv-element">
    <div ref={frame} className="rv-element-frame" style={{ aspectRatio: `${canvas.width}/${canvas.height}`, width: `min(100%, calc(var(--review-frame-height, max(300px, 100vh - 350px)) * ${canvas.width / canvas.height}))` }}>
      {look?.without && <img className="rv-element-film" src={look.without} alt="" draggable={false} />}
      {!look && !error && <p className="rv-element-wait" role="status">{t('讀取中…', 'Reading…')}</p>}
      {error && <p className="rv-element-wait" role="alert">{error}</p>}
      {look && !look.box && <p className="rv-element-reading" role="status">{look.why === 'outside' ? t('在畫面外', 'Outside the picture') : t('沒畫出來', 'Not drawn')}</p>}
      {look && box && <>
        <i className="rv-element-safe" style={{ inset: `${SAFE * 100}%` }} aria-hidden="true" />
        {others.map((one, n) => <i key={look.others[n].id} className="rv-element-other" aria-hidden="true" style={{ left: share(one[0], canvas.width), top: share(one[1], canvas.height), width: share(one[2], canvas.width), height: share(one[3], canvas.height) }} />)}
        {look.parts ? [...(look.rest ? [{ ...look.rest, n: WHOLE }] : []), ...look.parts].map((one) => {
          const [x, y, w] = laidOut(look, move, one.picture_box, one.n === WHOLE ? undefined : apart(look, move, one.n))
          return <img key={one.n} className="rv-element-own" src={one.picture} alt="" draggable={false} style={{ left: share(x, canvas.width), top: share(y, canvas.height), width: share(w, canvas.width) }} />
        }) : look.picture && look.picture_box && [laidOut(look, move, look.picture_box)].map(([x, y, w]) => <img key="own" className="rv-element-own" src={look.picture} alt="" draggable={false} style={{ left: share(x, canvas.width), top: share(y, canvas.height), width: share(w, canvas.width) }} />)}
        {guides.map((one) => <i key={`${one.axis}${one.at}`} className={`rv-element-guide is-${one.axis} is-${one.kind}`} aria-hidden="true" style={one.axis === 'x' ? { left: share(one.at, canvas.width) } : { top: share(one.at, canvas.height) }} />)}
        {beside.map(({ n, kind, texts, at }) => <button key={n} type="button" className="rv-element-part" aria-label={t(`選「${texts.join(' ') || (kind === 'words' ? '文字' : '圖形')}」`, `Take up “${texts.join(' ') || (kind === 'words' ? 'the words' : 'the graphic')}”`)} onClick={() => onPart(n)}
          style={{ left: share(at[0], canvas.width), top: share(at[1], canvas.height), width: share(at[2], canvas.width), height: share(at[3], canvas.height) }} />)}
        <div className={`rv-element-box${free ? '' : ' is-held'}`} role="slider" tabIndex={0} aria-label={t('元件位置，拖曳或用方向鍵移動', 'Where the component stands; drag or use the arrow keys')}
          aria-valuenow={box[0]} aria-valuetext={`X ${box[0]} Y ${box[1]}`} style={{ left: share(box[0], canvas.width), top: share(box[1], canvas.height), width: share(box[2], canvas.width), height: share(box[3], canvas.height) }}
          onPointerDown={press} onPointerMove={drag} onPointerUp={drop} onPointerCancel={drop} onKeyDown={nudge}>
          {free && part === WHOLE && CORNERS.map((corner) => <i key={corner.join('')} className={`rv-element-corner is-${corner.join('')}`} aria-hidden="true" onPointerDown={(event) => takeCorner(event, corner)} />)}
          <span className={`rv-element-at${box[1] < canvas.height * 0.08 ? ' is-under' : ''}`}>X {box[0]} · Y {box[1]}</span>
        </div>
      </>}
    </div>
  </div>
}

export function Coordinate({ label, value, disabled, step = 1, unit, onChange }: { label: string; value: number; disabled: boolean; /** The least it changes by. */ step?: number; /** Said behind it. */ unit?: string; onChange: (value: number) => void }) {
  const [text, setText] = useState(String(value))
  useEffect(() => { setText(String(value)) }, [value])
  const put = () => { const next = Math.round(Number(text) / step) * step; if (text.trim() && Number.isFinite(next) && Math.abs(next) < 10000) { if (Number(text) !== value) onChange(Number(next.toFixed(2))) } else setText(String(value)) }
  return <label className={`rv-coordinate${unit ? ' has-unit' : ''}`} data-unit={unit}><span aria-hidden="true">{label}</span><input aria-label={label} type="number" step={step} value={text} disabled={disabled} onChange={(e) => setText(e.target.value)} onBlur={put}
    onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); put() } }} /></label>
}

const WEIGHTS: [number, string, string][] = [[300, '細', 'Light'], [400, '標準', 'Regular'], [500, '中等', 'Medium'], [700, '粗', 'Bold'], [900, '特粗', 'Black']]

/** What the words say and what they are set in, over whatever the design says: of all of a component, or of the part taken up. */
function LettersFields({ look, part, move, disabled, onStyle }: { look: ElementLook; part: number; move?: ElementMove; disabled: boolean; onStyle: (style: LetterStyle | null) => void }) {
  const one = look.parts?.find((some) => some.n === part), letters: Omit<Letters, 'type' | 'texts'> | undefined = one ? one.letters : look.letters
  const whole = typeOf(look, move), type: PartType = one ? whole.parts?.[part] ?? {} : whole, words = move?.style?.words ?? {}
  const texts = one ? one.texts : look.letters?.texts ?? look.texts ?? null
  // A weight between two named ones goes by the nearest name.
  const weight = type.weight ?? letters?.weight ?? 400, font = type.font ?? letters?.font ?? '', range = letters?.weights[font]
  // Only the weights this typeface has: past its lightest and heaviest nothing changes.
  const offered = WEIGHTS.filter(([some]) => range && some >= range[0] && some <= range[1]), near = (offered.length ? offered : WEIGHTS).reduce((a, b) => Math.abs(b[0] - weight) <= Math.abs(a[0] - weight) ? b : a)[0]
  // The size the design gives it: what is laid over it is a share of that.
  const now = type.size ?? 1, [own] = useState(() => (letters?.size ?? 0) / now)
  const put = (key: keyof PartType, value: PartType[keyof PartType]) => { const next = { ...type, [key]: value }; onStyle(styled(look, one ? { ...whole, parts: { ...whole.parts, [part]: next } } : next, words)) }
  const colour = type.colour ?? letters?.colour
  if (one?.kind === 'graphic') return null
  return <div className="rv-letters">
    {texts?.map((was) => <Words key={was} was={was} value={words[was] ?? was} disabled={disabled} onChange={(is) => onStyle(styled(look, whole, { ...words, [was]: is }))} />)}
    {!texts?.length && <p className="rv-hint">{t('字要請 AI 改', 'Ask the AI to change the words')}</p>}
    {letters && <><select aria-label={t('字型', 'Typeface')} value={font} disabled={disabled} onChange={(e) => put('font', e.target.value)}>
      {!letters.fonts.includes(font) && <option value={font}>{font}</option>}
      {letters.fonts.filter((some) => !letters.short?.[some]).map((some) => <option key={some} value={some}>{some}</option>)}
      {letters.fonts.some((some) => letters.short?.[some]) && <optgroup label={t('缺字，會混到別的字型', 'Missing letters, another face fills in')}>
        {letters.fonts.filter((some) => letters.short?.[some]).map((some) => <option key={some} value={some}>{some}</option>)}</optgroup>}</select>
    <div className="rv-letters-row">
      <Coordinate label={t('大小', 'Size')} value={Math.round(own * now)} disabled={disabled} onChange={(px) => { if (px > 0) put('size', Math.max(0.1, Math.min(10, Math.round(px / own * 1000) / 1000))) }} />
      {offered.length > 1 && <select aria-label={t('粗細', 'Weight')} value={weight} disabled={disabled} onChange={(e) => put('weight', Number(e.target.value))}>
        {offered.map(([some, zh, en]) => <option key={some} value={some === near ? weight : some}>{t(zh, en)}</option>)}</select>}
      <label className="rv-letters-colour" data-tip={colour ? t('顏色', 'Colour') : t('選了會整個換掉', 'Replaces every colour')}><input type="color" aria-label={t('顏色', 'Colour')} value={colour ?? '#ffffff'} disabled={disabled} onChange={(e) => put('colour', e.target.value.toLowerCase())} />
        <span style={{ background: colour ?? 'conic-gradient(#e44, #ed4, #4c8, #48e, #e44)' }} /></label>
    </div>
    {letters.lacks && <p className="rv-hint is-warning">{t(`這個字型沒有「${letters.lacks}」`, `This typeface lacks “${letters.lacks}”`)}</p>}</>}
  </div>
}

/** When something is there: the second it comes and how long it stays. */
export function TimeFields({ start, long, fps, total, disabled, onWhen }: { start: number; long: number; fps: number; total: number; disabled: boolean; onWhen: (start: number, long: number) => void }) {
  const second = (frames: number) => Math.round(frames / fps * 100) / 100, frames = (seconds: number) => Math.round(seconds * fps)
  return <div className="rv-coordinates is-times">
    <Coordinate label={t('開始', 'Start')} unit={t('秒', 's')} step={0.1} value={second(start)} disabled={disabled} onChange={(to) => onWhen(Math.max(0, Math.min(total - long, frames(to))), long)} />
    <Coordinate label={t('長度', 'Length')} unit={t('秒', 's')} step={0.1} value={second(long)} disabled={disabled} onChange={(to) => onWhen(start, Math.max(6, Math.min(total - start, frames(to))))} /></div>
}

const MOST_COLOURS = 6
/** The colours a design draws with, whatever draws it, each of which may be given another. */
function Colours({ look, move, but, disabled, onColour }: { look: ElementLook; move?: ElementMove; /** What its words are set in, which has a field of its own. */ but?: string | null; disabled: boolean; onColour: (own: string, to: string) => void }) {
  const now = coloursOf(look, move), some = (look.colours ?? []).filter((own) => own !== but).slice(0, MOST_COLOURS)
  if (!some.length) return null
  return <div className="rv-colours" role="group" aria-label={t('顏色', 'Colours')}>{some.map((own, n) => <label key={own} className="rv-letters-colour" data-tip={t('換顏色', 'Change this colour')}>
    <input type="color" aria-label={t(`第 ${n + 1} 個顏色`, `Colour ${n + 1}`)} value={now[own] ?? own} disabled={disabled} onChange={(e) => onColour(own, e.target.value.toLowerCase())} /><span style={{ background: now[own] ?? own }} /></label>)}</div>
}

/** Which thing of a component is taken up: its title, the line under it, its arrow, or all of it. */
function Parts({ look, part, words, onPart }: { look: ElementLook; part: number; words: Record<string, string>; onPart: (n: number) => void }) {
  const drawn = look.parts!.filter((one) => one.kind === 'graphic').length
  let count = 0
  const names = look.parts!.map((one) => one.kind === 'words' ? one.texts.map((was) => words[was] ?? was).join(' ') || t('文字', 'Text') : t('圖形', 'Graphic') + (drawn > 1 ? ` ${++count}` : ''))
  return <div className="rv-element-parts" role="group" aria-label={t('要調的部分', 'The part to change')}>
    {look.parts!.map((one, k) => <button key={one.n} type="button" aria-pressed={part === one.n} data-tip={names[k]} onClick={() => onPart(one.n)}>{names[k]}</button>)}
    <button type="button" aria-pressed={part === WHOLE} onClick={() => onPart(WHOLE)}>{t('整組', 'All')}</button>
  </div>
}

function Words({ was, value, disabled, onChange }: { was: string; value: string; disabled: boolean; onChange: (value: string) => void }) {
  return <input type="text" aria-label={t(`文字：${was}`, `Words: ${was}`)} maxLength={200} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} onBlur={(e) => { if (!e.target.value.trim()) onChange(was) }} />
}

/** The numbers beside it, and what was moved so far: nothing is made anew until the person says so. */
export function ElementPanel({ elements, open, look, part, onPart, canvas, moves, moving, drawing, disabled, held, unread, onAsk, onAskAll, lost: lacking = 0, fps, total, onMove, onStyle, onSize, onColour, onWhen, onTune, onGone, onPick, onDrop, onApply, onCancel, onClose, onStop }: {
  elements: readonly FilmElement[]; open: string; look: ElementLook | null; part: number; onPart: (n: number) => void; canvas: { width: number; height: number }; moves: Record<string, ElementMove>; moving: ElementsMoving | null; drawing: boolean; disabled: boolean
  /** An AI is at the film: all of this can be tried out, and goes into it once the AI is done. */ held?: boolean; /** What it looks like could not be read. */ unread: boolean
  onAsk?: (wish: string) => void; /** All that shows nothing, in one round, and how many that are. */ onAskAll?: () => void; lost?: number; fps: number; /** How many frames the film has. */ total: number; onMove: (x: number, y: number) => void; onStyle: (style: LetterStyle | null) => void
  onSize: (times: number) => void; onColour: (own: string, to: string) => void; onWhen?: (start: number, long: number) => void; /** What was changed goes into the film, and a note asks the AI to take it from there. */ onTune?: () => void; onGone?: () => void; onPick: (id: string) => void; onDrop: (id: string) => void; onApply: () => void; onCancel: () => void; onClose: () => void; onStop: () => void
}) {
  const labels = elementLabels(elements, t), name = labels[open] ?? t('元件', 'Component')
  const move = moves[open], box = look && placeOf(look, move, part), changed = Object.keys(moves)
  const still = disabled || Boolean(moving)
  const own = look?.parts?.find((one) => one.n === part), said = own ? own.reach : look?.reach, reach = said && laidOut(look!, move, [said[0], said[1], said[2] - said[0], said[3] - said[1]], own ? apart(look!, move, part) : undefined)
  const out = Boolean(reach && (reach[0] < -1 || reach[1] < -1 || reach[0] + reach[2] > canvas.width + 1 || reach[1] + reach[3] > canvas.height + 1))
  const element = elements.find((one) => one.id === open), when = move?.when ?? [element?.start_frame ?? 0, element?.duration_frames ?? 0], graphic = !own || own.kind === 'graphic', size = look ? sizeOf(look, move)[0] ?? 1 : 1
  const empty = Object.values(moves).some((one) => Object.values(one.style?.words ?? {}).some((is) => !is.trim()))
  // Nothing of it is in the picture: there is nothing to set by hand, and the AI is who can do something about it.
  const lost = unread || Boolean(look && !look.box), away = look?.why === 'outside'
  const reading = !look && !unread
  const done = moving && moving.of > 0 ? moving.done / moving.of : undefined
  return <div className="rv-inspector rv-element-panel" data-reading={look ? undefined : '1'}>
    <div className="rv-panel-head"><h4 data-tip={name}>{name}</h4>
      <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} data-tip={t('關閉（Esc）', 'Close (Esc)')} onClick={onClose}>×</button></div>
    {/* Where its fields will stand; that it is being read is said over the picture. */}
    {reading && <div className="rv-letters rv-element-soon" aria-hidden="true"><i /><i /><i /><i /></div>}
    {look?.parts && <Parts look={look} part={part} words={move?.style?.words ?? {}} onPart={onPart} />}
    {(look?.letters || look?.texts) && <Seen of="edit_text" />}
    {box && !look!.fills && <Seen of="move_item" />}
    {(look?.letters || look?.texts) && <LettersFields key={`${open} ${part}`} look={look} part={part} move={move} disabled={still} onStyle={onStyle} />}
    {out && <p className="rv-hint is-warning" role="status">{t('超出畫面了', 'Past the edge of the picture')}</p>}
    {changed.length > 1 && <ul className="rv-element-changed" aria-label={t('移過的元件', 'Moved')}>{changed.map((id) => <li key={id} className={id === open ? 'is-open' : undefined}>
      <button type="button" className="rv-text-button" onClick={() => onPick(id)}>{labels[id] ?? t('元件', 'Component')}</button>
      <button type="button" className="rv-icon" disabled={still} aria-label={t(`${labels[id]} 恢復原樣`, `${labels[id]} as it was`)} data-tip={t('恢復原樣', 'As it was')} onClick={() => onDrop(id)}><StudioIcon name="undo" size={16} /></button></li>)}</ul>}
    {box && !look!.fills && <div className="rv-coordinates"><Coordinate label="X" value={box[0]} disabled={still} onChange={(x) => onMove(x, box[1])} /><Coordinate label="Y" value={box[1]} disabled={still} onChange={(y) => onMove(box[0], y)} /></div>}
    {!reading && element && onWhen && <TimeFields start={when[0]} long={when[1]} fps={fps} total={total} disabled={still} onWhen={onWhen} />}
    {look && box && <div className="rv-coordinates is-wrapping">{/* What is set in letters has their size already; made larger by a corner, it says by how much. */part === WHOLE && !look.fills && (!look.letters || size !== 1) && <Coordinate label={t('縮放', 'Scale')} unit="%" value={Math.round(size * 100)} disabled={still} onChange={(to) => { if (to > 0) onSize(to / 100) }} />}
      {graphic && <Colours look={look} move={move} but={own ? undefined : look.letters?.colour} disabled={still} onColour={onColour} />}</div>}
    {/* What is done with it: its button is always in the same place, whatever comes after it. */}
    <div className={`rv-element-foot${lost || moving ? '' : ' is-row'}${english || changed.length > 1 ? ' is-tight' : ''}`}>
      {moving ? <div role="status" className="rv-element-moving"><progress max={1} value={done} aria-label={t('正在更新影片', 'Updating the film')} />
      <span>{done === undefined ? '' : `${Math.round(done * 100)}%`}</span><button type="button" className="button ghost" onClick={onStop}>{t('停止', 'Stop')}</button></div>
      : <>{lost && onAsk && <button type="button" className={`button ${changed.length ? 'secondary' : 'primary'}`} disabled={still || held} onClick={() => onAsk(away ? t('移回畫面裡', 'bring it back into the picture') : t('重畫', 'draw it again'))}>
          {away ? t('請 AI 移回來', 'Ask the AI to bring it back') : t('請 AI 重畫', 'Ask the AI to draw it again')}</button>}
        {lost && onAskAll && <button type="button" className="button secondary" disabled={still || held} onClick={onAskAll}>{t(`全部重畫 ${lacking}`, `Redraw all ${lacking}`)}</button>}
        {((!lost && !reading) || changed.length > 0) && <span className="tip-wrap" data-tip={held ? t('AI 剪完才能套用', 'Apply it when the AI finishes') : undefined}><button type="button" className="button primary" disabled={disabled || held || changed.length === 0 || drawing || empty} onClick={onApply}>{t('套用', 'Apply')}</button></span>}
        {!lost && !reading && onTune && <span className="tip-wrap is-long" data-tip={t('套用，再幫你記一筆', 'Applies it and leaves a note')}><button type="button" className="button secondary" disabled={disabled || held || drawing || empty} onClick={onTune}>{t('讓 AI 微調', 'Let the AI refine')}</button></span>}
        {changed.length > 0 && <button type="button" className="button ghost" disabled={disabled} onClick={onCancel}>{changed.length > 1 ? t('全部取消', 'Undo all') : t('取消', 'Undo')}</button>}
        {onGone && <button type="button" className="rv-icon rv-element-gone" disabled={disabled || held} aria-label={t('刪除', 'Delete')} data-tip={held ? t('AI 剪完才能刪', 'Once the AI finishes') : t('刪除（Delete）', 'Delete (Delete key)')} onClick={onGone}><StudioIcon name="trash" size={16} /></button>}</>}</div>
  </div>
}
