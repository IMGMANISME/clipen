import { useState } from 'react'
import type { PersonAnswer, ProductionWaiting } from './api'
import { t } from './i18n'
import { StudioIcon } from './StudioIcon'

type Props = {
  waiting: ProductionWaiting
  /** What the AI said about the sample, in its own words. */
  message?: string | null
  busy: boolean
  onAnswer: (answer: PersonAnswer) => void
}

/** The film is paused for the person: a sample to watch and say yes to, or the one question before cutting. */
export function WaitingCard({ waiting, message, busy, onAnswer }: Props) {
  return waiting.kind === 'sample'
    ? <SampleCard waiting={waiting} message={message} busy={busy} onAnswer={onAnswer} />
    : <QuestionCard waiting={waiting} busy={busy} onAnswer={onAnswer} />
}

function SampleCard({ waiting, message, busy, onAnswer }: Props & { waiting: Extract<ProductionWaiting, { kind: 'sample' }> }) {
  const [change, setChange] = useState('')
  const seconds = Math.round(waiting.seconds)
  return <section className="waiting-card" aria-labelledby="waiting-title">
    <header className="waiting-head">
      <h3 id="waiting-title" role="status">{t('樣片好了，方向對嗎？', 'The sample is ready. Is this the right direction?')}</h3>
      <p>{t(`先看 ${seconds} 秒`, `${seconds} seconds to look at first`)}</p>
    </header>
    {waiting.media_url
      ? <video className="waiting-film" src={waiting.media_url} controls playsInline preload="auto" aria-label={t('樣片', 'Sample')} />
      : <p className="inline-message error" role="alert">{t('讀不到，請重做或直接做完。', 'It cannot be read. Redo it, or finish the film.')}</p>}
    {message?.trim() && <p className="waiting-message"><span>{t('AI 說', 'The AI says')}</span>{message.trim()}</p>}
    <div className="waiting-actions">
      <button type="button" className="button primary" disabled={busy} onClick={() => onAnswer({ approve: true })}>
        <StudioIcon name="check" size={16} />{t('對，做完', 'Yes, finish it')}</button>
    </div>
    <div className="waiting-change">
      <label htmlFor="waiting-change">{t('哪裡不對', 'What is off')}</label>
      <textarea id="waiting-change" rows={3} maxLength={2000} value={change} disabled={busy} onChange={(event) => setChange(event.target.value)}
        placeholder={t('例：太快了，鏡頭再長一點；字少一點；顏色暖一點', 'e.g. too fast, hold the shots longer; less text; warmer colour')} />
      <button type="button" className="button secondary" disabled={busy || !change.trim()} onClick={() => onAnswer({ change: change.trim() })}>
        {t('照這樣改，再看一次', 'Change this and show me again')}</button>
    </div>
  </section>
}

function QuestionCard({ waiting, busy, onAnswer }: Omit<Props, 'message'> & { waiting: Extract<ProductionWaiting, { kind: 'question' }> }) {
  const [own, setOwn] = useState('')
  return <section className="waiting-card" aria-labelledby="waiting-title">
    <header className="waiting-head">
      <h3 id="waiting-title" role="status">{waiting.question}</h3>
      <p>{waiting.why}</p>
    </header>
    <div className="waiting-options">
      {waiting.options.map((option) => <button key={option} type="button" className="button secondary" disabled={busy} onClick={() => onAnswer({ text: option })}>{option}</button>)}
    </div>
    <div className="waiting-change">
      <label htmlFor="waiting-own">{t('或自己寫', 'Or in your own words')}</label>
      <textarea id="waiting-own" rows={2} maxLength={1000} value={own} disabled={busy} onChange={(event) => setOwn(event.target.value)} />
      <button type="button" className="button primary" disabled={busy || !own.trim()} onClick={() => onAnswer({ text: own.trim() })}>{t('送出，開始剪', 'Send and start cutting')}</button>
    </div>
  </section>
}
