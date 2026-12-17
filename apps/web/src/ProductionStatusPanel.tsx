import { t } from './i18n'
import { useEffect, useState } from 'react'
import type { EditAgentStatus } from './api'
import { deliveryHint, productionProblem } from './productionMessages'
import { providerName, useProvider } from './providerContext'
import { PowerNotice } from './PowerNotice'
import { StudioIcon } from './StudioIcon'
import { when } from './reviewModel'
import { mainWindow, markRunStart, runSpent, useQuota } from './useQuota'

type Props = { status: EditAgentStatus; busy: boolean; onResume: () => void; onCancel: () => void; onEdit: () => void; onRefine?: () => void
  /** Go to 審片修改, where the AI can be watched while it edits. */
  onWatch?: () => void
  /** With the session token, the screen choice can be changed while the AI works. */
  csrf?: string
  /** About how many minutes a film like this takes, for a rough time left. */
  expectedMinutes?: [number, number] | null }

const STAGE_NAMES: Record<string, () => string> = {
  understand: () => t('讀懂需求', 'reading the brief'), sources: () => t('看素材', 'viewing the footage'), edit: () => t('剪輯', 'cutting'),
  graphics: () => t('畫面效果', 'effects'), music: () => t('配樂', 'music'), render: () => t('預覽', 'preview'), review: () => t('檢查', 'checks'),
}

function elapsedLabel(started: string | null | undefined, now: number): string | null {
  const start = started ? new Date(started).getTime() : NaN
  if (Number.isNaN(start)) return null
  const seconds = Math.max(0, Math.floor((now - start) / 1000))
  const minutes = Math.floor(seconds / 60)
  if (minutes < 1) return t(`已進行 ${seconds} 秒`, `${seconds}s so far`)
  return minutes < 60 ? t(`已進行 ${minutes} 分 ${String(seconds % 60).padStart(2, '0')} 秒`, `${minutes}m ${String(seconds % 60).padStart(2, '0')}s so far`)
    : t(`已進行 ${Math.floor(minutes / 60)} 小時 ${minutes % 60} 分`, `${Math.floor(minutes / 60)}h ${minutes % 60}m so far`)
}

// How long the AI may stay quiet before the page says so. Thinking through a hard step takes minutes.
const THINKING_SECONDS = 90
const QUIET_SECONDS = 8 * 60

type Pulse = { tone: 'working' | 'thinking' | 'quiet'; text: string; hint?: string }
/** Whether the AI is visibly at work, from the last moment its process or one of its tools showed life. */
function pulse(signals: Array<string | null | undefined>, now: number): Pulse | null {
  const last = Math.max(...signals.map((value) => value ? new Date(value).getTime() : NaN).filter((value) => !Number.isNaN(value)))
  if (!Number.isFinite(last)) return null
  const seconds = Math.max(0, Math.floor((now - last) / 1000))
  const ago = seconds < 60 ? t(`${seconds} 秒前`, `${seconds}s ago`) : t(`${Math.floor(seconds / 60)} 分鐘前`, `${Math.floor(seconds / 60)} min ago`)
  if (seconds < THINKING_SECONDS) return { tone: 'working', text: t(`AI 正在工作 · ${ago}有動作`, `The AI is working · last move ${ago}`) }
  if (seconds < QUIET_SECONDS) return { tone: 'thinking', text: t(`AI 正在想下一步 · ${ago}有動作`, `The AI is thinking about its next step · last move ${ago}`),
    hint: t('複雜的步驟可能要想好幾分鐘，這是正常的。', 'A hard step can take a few minutes of thinking. That is normal.') }
  return { tone: 'quiet', text: t(`已經 ${Math.floor(seconds / 60)} 分鐘沒有新動作`, `Nothing new for ${Math.floor(seconds / 60)} minutes`),
    hint: t('可以再等一下。如果一直沒變化，按「停止製作」：草稿會保留，之後在「審片修改」交給 AI 接著改。', 'You can wait a little longer. If nothing changes, press “Stop”: the draft is kept, and you can hand it back to the AI from “Review”.') }
}

/** One light line above the film, so the film keeps the screen: what the AI is doing, and what to do next. */
export function ProductionStatusPanel({ status, busy, onResume, onCancel, onEdit, onRefine, onWatch, csrf, expectedMinutes }: Props) {
  const provider = useProvider()
  const [now, setNow] = useState(() => Date.now())
  const running = status.latest_run && ['queued', 'running'].includes(status.latest_run.state)
  useEffect(() => {
    if (!running) return
    // A clock that visibly moves is the plainest sign the page is live.
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [running])
  const quota = useQuota(running ? 60_000 : 600_000)
  const quotaWindow = mainWindow(quota)
  const runId = status.latest_run?.run_id
  // A film started elsewhere (or before this page opened) is counted from the first reading seen here.
  useEffect(() => { if (running && runId) markRunStart(runId, quotaWindow, true) }, [running, runId, quotaWindow])
  const production = status.production
  const run = production ? status.latest_run : null
  if (!production || !run) return null
  const active = ['queued', 'running'].includes(run.state)
  const failed = ['failed', 'interrupted'].includes(run.state)
  const stopped = run.state === 'cancelled'
  const done = run.state === 'succeeded'
  // Timeouts, account usage limits and early stops leave a valid draft that can continue later.
  const canResume = (run.state === 'failed' && ['provider_timed_out', 'provider_usage_limit', 'provider_stopped_early', 'provider_authentication_required'].includes(run.error_code ?? ''))
    || (run.state === 'interrupted' && run.error_code === 'controller_stopped')
  // A draft held back by delivery checks, or an AI that stopped to ask for something, is fixed through a revision request.
  const canRefine = run.state === 'failed' && ['delivery_blocked', 'provider_stopped_early', 'provider_mismatch'].includes(run.error_code ?? '')
  // Another AI made this draft: name both, and say how to hand it over.
  const mismatch = run.state === 'failed' && run.error_code === 'provider_mismatch'
  const problem = mismatch ? { title: t(`這支片是用 ${providerName(run.provider)} 做的`, `This film was made with ${providerName(run.provider)}`),
    next: t(`到「審片修改」送出修改，就會改由 ${provider.name} 接手；想讓 ${providerName(run.provider)} 繼續，請用 clipen ${run.provider} 重新啟動 Clipen。`,
      `Send a revision from “Review” and ${provider.name} takes over; to let ${providerName(run.provider)} carry on, restart Clipen with clipen ${run.provider}.`) }
    : productionProblem(run.error_code, provider.name, production.progress?.error_reason)
  const progress = production.progress
  const job = production.local_jobs.find((entry) => entry.state === 'running')
  const previewRunning = production.preview && ['queued', 'running'].includes(production.preview.state)
  const title = failed ? problem.title : stopped ? t('已停止製作', 'Production stopped')
    : run.phase === 'user_edit' ? t('修改已儲存', 'Your change is saved') : done ? t('影片完成了', 'Your film is ready')
      : run.state === 'queued' ? t('等待開始製作', 'Waiting to start') : t('AI 正在製作', 'The AI is making your film')
  const current = job ? (job.kind === 'setup' ? t('首次使用，正在準備語音功能', 'First run: preparing speech recognition') : t('正在整理對話與字幕', 'Working through speech and captions'))
    : previewRunning ? t('正在更新預覽', 'Updating the preview') : progress?.activity.at(-1)?.label ?? t('正在準備製作', 'Getting ready')
  const elapsed = elapsedLabel(progress?.started_at, now)
  // Local work (rendering, preparing speech) reports its own progress; the pulse is for the AI itself.
  const beat = active && run.state === 'running' && !job && !previewRunning ? pulse([progress?.ai_output_at, progress?.updated_at, progress?.started_at], now) : null
  const slept = progress?.slept_seconds ?? 0
  const line = active && run.state !== 'queued' ? t(`${title}：${current}`, `${title}: ${current}`) : title
  // What to do next, in one short line under the status, only when something needs the person.
  const blocked = run.state === 'failed' && run.error_code === 'delivery_blocked' ? deliveryHint(production.validation, production.draft.timeline.frame_rate) : null
  const hint = failed ? blocked ?? problem.next : beat?.hint ?? (slept >= 60 && active ? t('製作期間 Mac 睡著過，製作也暫停了；請接上電源或不要闔上螢幕。', 'The Mac slept during this production and the work paused; plug in or keep the lid open.') : null)
  // Time left, from what films like this usually take; never a countdown it cannot keep.
  const minutesSoFar = progress?.started_at ? (now - new Date(progress.started_at).getTime()) / 60000 : null
  const left = active && expectedMinutes && minutesSoFar !== null
    ? minutesSoFar < expectedMinutes[0] ? t(`大約還要 ${Math.max(1, Math.round(expectedMinutes[0] - minutesSoFar))}–${Math.round(expectedMinutes[1] - minutesSoFar)} 分鐘`, `about ${Math.max(1, Math.round(expectedMinutes[0] - minutesSoFar))}–${Math.round(expectedMinutes[1] - minutesSoFar)} min left`)
      : minutesSoFar < expectedMinutes[1] ? t(`應該快好了，最多約 ${Math.max(1, Math.round(expectedMinutes[1] - minutesSoFar))} 分鐘`, `nearly done; at most about ${Math.max(1, Math.round(expectedMinutes[1] - minutesSoFar))} min`)
        : t('比平常久一些', 'taking longer than usual')
    : null
  const spent = runSpent(run.run_id, quotaWindow)
  const spentText = spent && (active || done) ? t(`額度 ${spent.percent}%${spent.late ? '+' : ''}`, `Quota ${spent.percent}%${spent.late ? '+' : ''}`) : null
  const finishedAt = done && run.completed_at ? when(run.completed_at) : null
  const stages = progress?.stages ?? []
  const reached = typeof progress?.reached === 'number' ? progress.reached : -1
  const kept = failed && reached >= 0
    ? stages.slice(0, reached + 1).map((stage) => STAGE_NAMES[stage]?.()).filter(Boolean).join(t('、', ', ')) : ''

  const toneClass = failed ? 'has-problem' : stopped ? 'is-stopped' : done ? 'is-done' : active ? 'is-active' : ''
  return <section className={`production-status-line ${toneClass} ${beat ? `is-${beat.tone}` : ''}`} aria-label={t('製作狀態', 'Production status')}>
    <div className="production-status-top">
      {active ? (
        <span className="ai-live-bars" aria-hidden="true"><i /><i /><i /></span>
      ) : (
        <span className="production-status-dot" aria-hidden="true" />
      )}
      <div className="production-status-copy">
        {/* Only the line is announced; the ticking clock beside it would interrupt every second. */}
        <p className="production-status-headline">
          <span role="status">{line}</span>
          {finishedAt && <span className="production-status-time">{finishedAt}</span>}
          {active && elapsed && <span className="production-elapsed">{elapsed}</span>}
          {beat && <small>{beat.text}</small>}
          {active && (left || spentText) && <small className="production-status-facts" data-tip={spentText ? t('額度：這支片已用的比例', 'Quota this film has used') : undefined}>{[left, spentText].filter(Boolean).join(' · ')}</small>}
          {!active && spentText && <small className="production-status-facts" data-tip={t('額度：這支片已用的比例', 'Quota this film has used')}>{spentText}</small>}
        </p>
        {active && <span className="production-status-hint">{t('可以關掉這個分頁或做別的事，AI 會在背景繼續，做完會通知你；只要 Clipen 開著、Mac 不睡著就好。', 'You can close this tab or do something else: the AI keeps going and tells you when it is done, as long as Clipen stays open and the Mac stays awake.')}</span>}
        {kept && <span className="production-status-hint">{t(`已完成的部分都保留著：${kept}。`, `What was done is kept: ${kept}.`)}</span>}
        {hint && <span className="production-status-hint">{hint}</span>}
      </div>
      <div className="production-status-actions">
        {active && csrf && <PowerNotice csrf={csrf} compact />}
        {active && onWatch && <button className="button primary production-watch" type="button" onClick={onWatch}>{t('看 AI 剪輯 →', 'Watch the AI edit →')}</button>}
        {canRefine && onRefine && <button className="button primary" type="button" disabled={busy} onClick={onRefine}>{mismatch ? t(`審片後用 ${provider.name} 修改`, `Review, then revise with ${provider.name}`) : t('審片並交給 AI 修改', 'Review and hand to the AI')}</button>}
        {canResume && <button className="button secondary" type="button" disabled={busy} onClick={onResume}>{t('繼續這份草稿', 'Continue this draft')}</button>}
        {(failed || stopped) && <button className="button ghost" type="button" disabled={busy} onClick={onEdit}>{t('重新製作', 'Make it again')}</button>}
        {active && <button className="button ghost" type="button" disabled={busy} onClick={onCancel}>{t('停止製作', 'Stop')}</button>}
      </div>
    </div>
    {active && stages.length > 0 && (
      <ol className="production-stages" aria-label={t('製作階段', 'Production stages')}>
        {stages.map((stage, index) => {
          const state = index < reached ? 'is-done' : index === reached ? 'is-now' : ''
          return <li key={stage} className={state} aria-current={index === reached ? 'step' : undefined}>
            <span className="production-stage-mark" aria-hidden="true">
              {index < reached ? <StudioIcon name="check" size={12} /> : index + 1}
            </span>
            <span>{STAGE_NAMES[stage]?.() ?? stage}</span>
          </li>
        })}
      </ol>
    )}
    {active && (
      <div className="ai-progress-track" aria-hidden="true">
        <span className="ai-progress-runner" />
      </div>
    )}
  </section>
}
