import { t } from './i18n'
import { useEffect, useState } from 'react'
import { elapsedLabel, latestMove, STAGE_NAMES, stageOf } from './productionStages'
import type { ProductionProgress } from './productionStages'

/** The picture while the AI reads, thinks or works before it saves a change: what it is doing, which step it is on and
 * how long it has been at it, in place of a picture that is not being made yet. */
export function AiWorking({ progress }: { progress: ProductionProgress | null | undefined }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const { planned, step } = stageOf(progress)
  const doing = latestMove(progress) ?? (step >= 0 ? null : t('AI 正在準備', 'The AI is getting ready'))
  const stage = step >= 0 ? t(`第 ${step + 1}／${planned.length} 步：${STAGE_NAMES[planned[step]]?.() ?? planned[step]}`,
    `Step ${step + 1} of ${planned.length}: ${STAGE_NAMES[planned[step]]?.() ?? planned[step]}`) : null
  const elapsed = elapsedLabel(progress?.started_at, now)
  return <div className="rv-ai-stage rv-frame-wait rv-ai-working">
    <div className="rv-ai-working-card">
      <p className="rv-ai-working-now" role="status"><span className="rv-pulse" aria-hidden="true" />{doing ?? stage ?? t('AI 正在工作', 'The AI is working')}</p>
      {(stage && doing) || elapsed ? <p className="rv-ai-working-where">{[doing ? stage : null, elapsed].filter(Boolean).join(t('　·　', ' · '))}</p> : null}
      <ol className="rv-ai-working-steps" aria-hidden="true">
        {planned.map((name, index) => <li key={name} className={index < step ? 'is-done' : index === step ? 'is-now' : ''} />)}
      </ol>
      <p className="rv-ai-working-note">{t('AI 存下第一個修改後，這裡會換成修改的畫面。', 'The picture shows here once the AI saves its first change.')}</p>
    </div>
  </div>
}
