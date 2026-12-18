import { t } from './i18n'
import { useEffect, useState } from 'react'
import type { EditAgentStatus } from './api'
import { deliveryHint, productionProblem } from './productionMessages'
import { providerName, useProvider } from './providerContext'
import { PowerNotice } from './PowerNotice'
import { StudioIcon } from './StudioIcon'
import { when } from './reviewModel'
import { mainWindow, markRunStart, runSpent, useQuota } from './useQuota'
import { UsageCountdown } from './UsageCountdown'

type Props = { status: EditAgentStatus; busy: boolean; onResume: () => void; onCancel: () => void; onEdit: () => void
  /** Turns carrying on by itself, once the plan's usage is back, on or off for this draft. */
  onAutoResume?: (enabled: boolean) => void
  /** With the session token, the screen choice can be changed while the AI works. */
  csrf?: string
  /** About how many minutes a film like this takes, for a rough time left. */
  expectedMinutes?: [number, number] | null
  /** What the setup page estimated this film would use of the plan's main limit, to set the spend so far against. */
  expectedPercent?: [number, number] | null }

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
  if (seconds < QUIET_SECONDS) return { tone: 'thinking', text: t(`AI 正在想下一步 · ${ago}有動作`, `The AI is thinking · last move ${ago}`) }
  return { tone: 'quiet', text: t(`已經 ${Math.floor(seconds / 60)} 分鐘沒有新動作`, `Nothing new for ${Math.floor(seconds / 60)} min`),
    hint: t('一直沒變化可按停止，草稿會保留，之後可在「剪輯」接著改。', 'If nothing changes, stop it; the draft is kept to continue in Edit.') }
}

/** One light line above the film, so the film keeps the screen: what the AI is doing, and what to do next. */
export function ProductionStatusPanel({ status, busy, onResume, onCancel, onEdit, onAutoResume, csrf, expectedMinutes, expectedPercent }: Props) {
  const provider = useProvider()
  const [now, setNow] = useState(() => Date.now())
  const running = status.latest_run && ['queued', 'running'].includes(status.latest_run.state)
  useEffect(() => {
    if (!running) return
    // A clock that visibly moves is the plainest sign the page is live.
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [running])
  const outOfUsage = status.latest_run?.state === 'failed' && status.latest_run.error_code === 'provider_usage_limit'
  // The banner says the usage ran out, so the account badge's own "limit reached" stays quiet meanwhile.
  useEffect(() => {
    document.documentElement.classList.toggle('has-usage-banner', Boolean(outOfUsage))
    return () => document.documentElement.classList.remove('has-usage-banner')
  }, [outOfUsage])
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
  // Another AI made this draft: name both, and say how to hand it over.
  const mismatch = run.state === 'failed' && run.error_code === 'provider_mismatch'
  const problem = mismatch ? { title: t(`這支片是用 ${providerName(run.provider)} 做的`, `This film was made with ${providerName(run.provider)}`),
    next: t(`到「剪輯」送出修改，就會改由 ${provider.name} 接手；想讓 ${providerName(run.provider)} 繼續，請用 clipen ${run.provider} 重新啟動 Clipen。`,
      `Send a revision from “Edit” and ${provider.name} takes over; to let ${providerName(run.provider)} carry on, restart Clipen with clipen ${run.provider}.`) }
    : productionProblem(run.error_code, provider.name, production.progress?.error_reason)
  const progress = production.progress
  const job = production.local_jobs.find((entry) => entry.state === 'running')
  const previewRunning = production.preview && ['queued', 'running'].includes(production.preview.state)
  const title = failed ? problem.title : stopped ? t('已停止製作', 'Production stopped')
    : run.phase === 'user_edit' ? t('修改已儲存', 'Your change is saved') : done ? t('影片完成了', 'Your film is ready')
      : run.state === 'queued' ? t('等待開始製作', 'Waiting to start') : t('AI 正在製作', 'The AI is making your film')
  const current = job ? (job.kind === 'setup' ? t('首次使用，正在準備語音功能', 'First run: preparing speech recognition') : t('正在整理對話與字幕', 'Working through speech and captions'))
    : previewRunning ? (production.preview!.state === 'running' ? t(`正在更新預覽 · ${Math.round(Math.max(0, Math.min(1, production.preview!.progress)) * 100)}%`, `Updating the preview · ${Math.round(Math.max(0, Math.min(1, production.preview!.progress)) * 100)}%`) : t('準備更新預覽', 'Getting ready to update the preview')) : progress?.activity.at(-1)?.label ?? t('正在準備製作', 'Getting ready')
  const elapsed = elapsedLabel(progress?.started_at, now)
  // Local work (rendering, preparing speech) reports its own progress; the pulse is for the AI itself.
  const beat = active && run.state === 'running' && !job && !previewRunning ? pulse([progress?.ai_output_at, progress?.updated_at, progress?.started_at], now) : null
  const slept = progress?.slept_seconds ?? 0
  // The step names say what the AI is at; an activity line that only restates that it started adds nothing.
  const generic = /開始製作|準備製作|started|getting ready/i.test(current)
  // What to do next, in one short line under the status, only when something needs the person.
  const blocked = run.state === 'failed' && run.error_code === 'delivery_blocked' ? deliveryHint(production.validation, production.draft.timeline.frame_rate) : null
  // Out of usage, the countdown says when it carries on, in place of the general line.
  const usagePlan = outOfUsage && status.auto_resume?.run_id === run.run_id ? status.auto_resume : null
  const hint = failed ? usagePlan ? null : blocked ?? problem.next : beat?.hint ?? (slept >= 60 && active ? t('製作期間 Mac 睡著過，製作也暫停了；請接上電源或不要闔上螢幕。', 'The Mac slept during this production and the work paused; plug in or keep the lid open.') : null)
  // Time left, from what films like this usually take; never a countdown it cannot keep.
  const minutesSoFar = progress?.started_at ? (now - new Date(progress.started_at).getTime()) / 60000 : null
  const left = active && expectedMinutes && minutesSoFar !== null
    ? minutesSoFar < expectedMinutes[0] ? t(`大約還要 ${Math.max(1, Math.round(expectedMinutes[0] - minutesSoFar))}–${Math.round(expectedMinutes[1] - minutesSoFar)} 分鐘`, `about ${Math.max(1, Math.round(expectedMinutes[0] - minutesSoFar))}–${Math.round(expectedMinutes[1] - minutesSoFar)} min left`)
      : minutesSoFar < expectedMinutes[1] ? t(`應該快好了，最多約 ${Math.max(1, Math.round(expectedMinutes[1] - minutesSoFar))} 分鐘`, `nearly done; at most about ${Math.max(1, Math.round(expectedMinutes[1] - minutesSoFar))} min`)
        : t('比平常久一些', 'taking longer than usual')
    : null
  const spent = runSpent(run.run_id, quotaWindow)
  const windowName = quotaWindow?.kind === 'weekly' ? t('每週額度', 'weekly limit') : t('5 小時額度', '5-hour limit')
  const spentPercent = spent ? `${spent.percent}%${spent.late ? '+' : ''}` : null
  const expected = expectedPercent ? `${expectedPercent[0]}–${expectedPercent[1]}%` : null
  const spentText = spentPercent && active ? t(`${windowName}已用 ${spentPercent}${expected ? `（預計 ${expected}）` : ''}`, `${spentPercent} of the ${windowName} used so far${expected ? `; about ${expected} expected` : ''}`)
    : spentPercent && done ? t(`這支片用了${windowName} ${spentPercent}`, `This film used ${spentPercent} of the ${windowName}`) : null
  const finishedAt = done && run.completed_at ? when(run.completed_at) : null
  const stages = progress?.stages ?? []
  const reached = typeof progress?.reached === 'number' ? progress.reached : -1
  // Where it stopped, in a few words, ahead of what to do next, so a stopped film reads as one line.
  const stoppedBefore = failed && reached >= 0 && stages[reached + 1] ? STAGE_NAMES[stages[reached + 1]]?.() : undefined
  const where = stoppedBefore ? t(`已停在${stoppedBefore}前。`, `Stopped before the ${stoppedBefore} step.`) : ''

  const toneClass = failed ? 'has-problem' : stopped ? 'is-stopped' : done ? 'is-done' : active ? 'is-active' : ''
  // The steps show from the first second, empty until the first one starts, so the bar never appears halfway through.
  const planned = stages.length > 0 ? stages : Object.keys(STAGE_NAMES)
  const step = active && reached >= 0 ? Math.min(reached, planned.length - 1) : -1
  const detail = failed ? [where, hint].filter(Boolean).join(t('', ' ')) : active ? [step >= 0 ? t(`第 ${step + 1}／${planned.length} 步：${STAGE_NAMES[planned[step]]?.() ?? planned[step]}`, `Step ${step + 1} of ${planned.length}: ${STAGE_NAMES[planned[step]]?.() ?? planned[step]}`)
    : t(`準備開始，共 ${planned.length} 步`, `Getting ready · ${planned.length} steps`),
    // The AI's last tool can lag behind the step it reports, so its words show only before the first step;
    // local work (speech, preview) always names itself.
    generic || (step >= 0 && !job && !previewRunning) ? null : current].filter(Boolean).join(t('　·　', ' · ')) : ''
  return <section className={`production-status-line ${toneClass} ${beat ? `is-${beat.tone}` : ''}`} aria-label={t('製作狀態', 'Production status')}>
    <div className="production-status-top">
      <span className="production-status-dot" aria-hidden="true" />
      {/* One row: the state, the step and the time left, then the actions. Only the title is announced; the ticking clock beside it would interrupt every second. */}
      <p className="production-status-headline">
        <strong role="status">{title}</strong>
        {finishedAt && <span className="production-status-time">{finishedAt}</span>}
        {active && elapsed && <span className="production-elapsed">{elapsed}</span>}
        {beat && beat.tone !== 'working' && <span className="production-status-beat">{beat.text}</span>}
      </p>
      {(detail || left || spentText || usagePlan) && <p className="production-status-detail">
        {detail && <span data-tip={detail}>{detail}</span>}
        {usagePlan && <UsageCountdown plan={usagePlan} providerName={provider.name} />}
        {(left || spentText) && <span className="production-status-facts" data-tip={active ? t('只要 Clipen 開著且 Mac 不睡著，AI 會在背景繼續，完成會通知你。', 'As long as Clipen stays open and the Mac stays awake, the AI keeps going and tells you when it is done.') : undefined}>{[left, spentText].filter(Boolean).join(t('　·　', ' · '))}</span>}
      </p>}
      <div className="production-status-actions">
        {active && csrf && <PowerNotice csrf={csrf} compact />}
        {active && <button className="button secondary production-stop" type="button" disabled={busy} onClick={onCancel}><StudioIcon name="stop" size={16} />{t('停止製作', 'Stop production')}</button>}
        {usagePlan && onAutoResume && <button className="button secondary" type="button" disabled={busy} onClick={() => onAutoResume(!usagePlan.enabled)}>
          {usagePlan.enabled ? t('關掉自動繼續', 'Turn off auto-continue') : t('恢復後自動繼續', 'Auto-continue')}</button>}
        {canResume && <button className="button secondary" type="button" disabled={busy} onClick={onResume}>{t('繼續這份草稿', 'Continue this draft')}</button>}
        {(failed || stopped) && <button className="button secondary" type="button" disabled={busy} onClick={onEdit}><StudioIcon name="refresh" size={16} />{t('重新製作', 'Make it again')}</button>}
      </div>
    </div>
    {active && <ol className="production-steps" aria-hidden="true">
      {planned.map((stage, index) => <li key={stage} className={index < step ? 'is-done' : index === step ? 'is-now' : ''} />)}
    </ol>}
    {hint && !failed && <p className="production-status-hint">{hint}</p>}
  </section>
}
