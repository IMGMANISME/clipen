import { useState } from 'react'
import type { FilmElement, ShotFact } from './api'
import { TimeFields } from './ElementEditor'
import { factText } from './filmFacts'
import { may } from './handEdit'
import { t } from './i18n'
import { clock } from './reviewModel'
import { StudioIcon } from './StudioIcon'

const Close = ({ onClose }: { onClose: () => void }) => <button type="button" className="rv-icon" aria-label={t('關閉', 'Close')} data-tip={t('關閉（Esc）', 'Close (Esc)')} onClick={onClose}>×</button>
const Gone = ({ what, disabled, onGone }: { what: string; disabled: boolean; onGone: () => void }) => <button type="button" className="rv-icon" disabled={disabled} aria-label={t(`刪除「${what}」`, `Delete “${what}”`)} data-tip={t('刪除', 'Delete')} onClick={onGone}><StudioIcon name="trash" size={16} /></button>

/** Something that has no place of its own in the picture to be dragged about: a caption of what is said, or what lies on a wall or goes
 *  along with somebody. What it says and when it is there can be changed; where it stands is asked of the AI. */
export function ThingPanel({ one, name, fps, total, disabled, held, onApply, onGone, onAsk, onClose }: {
  one: FilmElement; name: string; fps: number; total: number; disabled: boolean; /** An AI is at the film. */ held?: boolean
  onApply: (said: { words?: string; when?: [number, number] }) => void; onGone: () => void; onAsk?: () => void; onClose: () => void
}) {
  const [words, setWords] = useState(one.text ?? ''), [when, setWhen] = useState<[number, number]>([one.start_frame, one.duration_frames])
  const said = may(one, 'words') && words.trim() !== one.text, moved = when[0] !== one.start_frame || when[1] !== one.duration_frames, still = disabled || Boolean(held)
  return <div className="rv-inspector rv-element-panel">
    <div className="rv-panel-head"><h4 data-tip={name}>{may(one, 'words') ? t('字幕', 'Caption') : name}</h4><Close onClose={onClose} /></div>
    {may(one, 'words') && <textarea aria-label={t('字幕內容', 'What the caption says')} rows={2} maxLength={200} value={words} disabled={still} onChange={(event) => setWords(event.target.value.replace(/\n/g, ''))} />}
    {may(one, 'when') && <TimeFields start={when[0]} long={when[1]} fps={fps} total={total} disabled={still} onWhen={(start, long) => setWhen([start, long])} />}
    <div className="rv-element-foot">
      <button type="button" className="button primary" disabled={still || !(said || moved) || !words.trim() && may(one, 'words')} onClick={() => onApply({ ...(said ? { words: words.trim() } : {}), ...(moved ? { when } : {}) })}>{t('套用', 'Apply')}</button>
      {onAsk && <button type="button" className="button secondary" disabled={disabled} onClick={onAsk}>{t('寫一筆給 AI', 'Note for the AI')}</button>}
      {may(one, 'gone') && <button type="button" className="rv-icon rv-element-gone" disabled={still} aria-label={t('刪除', 'Delete')} data-tip={t('刪除（Delete）', 'Delete (Delete key)')} onClick={onGone}><StudioIcon name="trash" size={16} /></button>}
    </div>
  </div>
}

/** A shot that is picked: what it does with its footage and how it comes in, each of which can be taken out, and the shot itself. */
export function ShotPanel({ name, start, end, facts, join, disabled, only, onFact, onJoin, onGone, onAsk, onClose }: {
  name: string; start: number; end: number; facts: { id: string; fact: ShotFact }[]; join: string | null; disabled: boolean; /** It is the only one there is. */ only: boolean
  onFact: (id: string, what: string) => void; onJoin: (id: string) => void; onGone: () => void; onAsk?: () => void; onClose: () => void
}) {
  return <div className="rv-inspector rv-element-panel">
    <div className="rv-panel-head"><h4>{name}</h4><span className="rv-time">{clock(start)}–{clock(end)}</span><Close onClose={onClose} /></div>
    {(facts.length > 0 || join) && <ul className="rv-element-changed is-facts" aria-label={t('這顆的效果', 'What it does')}>
      {join && <li><span>{t('轉場', 'Transition')}</span><Gone what={t('轉場', 'Transition')} disabled={disabled} onGone={() => onJoin(join)} /></li>}
      {facts.map(({ id, fact }) => <li key={fact.is}><span>{factText(fact, t)}</span><Gone what={factText(fact, t)} disabled={disabled} onGone={() => onFact(id, fact.is)} /></li>)}</ul>}
    <div className="rv-element-foot">
      {onAsk && <button type="button" className="button secondary" onClick={onAsk}>{t('寫一筆給 AI', 'Note for the AI')}</button>}
      <button type="button" className="button ghost" disabled={disabled || only} onClick={onGone}><StudioIcon name="trash" size={16} />{t('刪除片段', 'Delete shot')}</button>
    </div>
  </div>
}
