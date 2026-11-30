import { english, intl, t } from './i18n'
import { useEffect, useState } from 'react'
import type { EditAgentStatus } from './api'
import { productionIssue, productionProblem } from './productionMessages'
import { providerName, useProvider } from './providerContext'

type Props = { status: EditAgentStatus; busy: boolean; onResume: () => void; onCancel: () => void; onRefresh: () => void; onEdit: () => void; onView?: () => void; onRefine?: () => void
  /** One line above the review workbench, so the film, notes and timeline keep the screen; details stay on 影片總覽. */
  compact?: boolean }
const STAGE_NAMES: Record<string, string> = english
  ? { understand: 'Brief', sources: 'Footage', edit: 'Edit', graphics: 'Captions & graphics', music: 'Music', render: 'Render', review: 'Check' }
  : { understand: '理解需求', sources: '選素材', edit: '剪輯', graphics: '字幕與畫面', music: '配樂', render: '輸出影片', review: '檢查' }
// Narrow screens fit seven steps only with two-character names.
const SHORT_NAMES: Record<string, string> = english
  ? { understand: 'Brief', sources: 'Clips', edit: 'Edit', graphics: 'Text', music: 'Music', render: 'Render', review: 'Check' }
  : { understand: '理解', sources: '選材', edit: '剪輯', graphics: '字幕', music: '配樂', render: '輸出', review: '檢查' }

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

/** How far the AI has observably got; an agent has no fixed number of steps, so there is no percentage. */
function StageBar({ stages, reached, active }: { stages: string[]; reached: number; active: boolean }) {
  const current = Math.max(0, Math.min(reached, stages.length - 1))
  return <ol className="production-stages" aria-label={t('製作階段', 'Production stages')}>
    {stages.map((stage, index) => {
      const state = reached >= stages.length || index < current ? 'done' : index === current && active ? 'current' : index === current ? 'stopped' : 'pending'
      const name = STAGE_NAMES[stage] ?? stage
      return <li key={stage} className={`is-${state}`} aria-current={state === 'current' ? 'step' : undefined}
        aria-label={state === 'done' ? t(`${name}，已完成`, `${name}, done`) : name}>
        <span className="production-stage-dot" aria-hidden="true" /><span className="production-stage-name" aria-hidden="true">{name}</span>
        <span className="production-stage-short" aria-hidden="true">{SHORT_NAMES[stage] ?? name}</span>
      </li>
    })}
  </ol>
}

function timeLabel(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleTimeString(intl, { hour12: false, hour: '2-digit', minute: '2-digit' })
}

export function ProductionStatusPanel({ status, busy, onResume, onCancel, onRefresh, onEdit, onView, onRefine, compact = false }: Props) {
  const provider = useProvider()
  const [copied, setCopied] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  const running = status.latest_run && ['queued', 'running'].includes(status.latest_run.state)
  useEffect(() => {
    if (!running) return
    // A clock that visibly moves is the plainest sign the page is live.
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [running])
  const production = status.production
  const run = production ? status.latest_run : null
  if (!production || !run) return null
  const active = ['queued', 'running'].includes(run.state)
  const failed = ['failed', 'interrupted'].includes(run.state)
  // Timeouts, account usage limits and early stops leave a valid draft that can continue later.
  const canResume = run.state === 'failed' && ['provider_timed_out', 'provider_usage_limit', 'provider_stopped_early', 'provider_authentication_required'].includes(run.error_code ?? '')
  // A draft held back by delivery checks, or an AI that stopped to ask for something, is fixed through a revision request.
  const blocked = run.state === 'failed' && run.error_code === 'delivery_blocked'
  const canRefine = run.state === 'failed' && ['delivery_blocked', 'provider_stopped_early', 'provider_mismatch'].includes(run.error_code ?? '')
  // Another AI made this draft: name both, and offer a revision that hands it over.
  const mismatch = run.state === 'failed' && run.error_code === 'provider_mismatch'
  const problem = mismatch ? { title: t(`這支片是用 ${providerName(run.provider)} 做的`, `This film was made with ${providerName(run.provider)}`),
    reason: t(`Clipen 現在用的是 ${provider.name}。中斷的工作只會由原本的 AI 接續，避免花到另一個帳號的額度。`,
      `Clipen is using ${provider.name} now. A stopped job is continued only by the AI that started it, so another account's usage is never spent.`),
    next: t(`到「審片修改」送出修改，就會改由 ${provider.name} 接手，從目前的版本繼續；想讓 ${providerName(run.provider)} 繼續，請用 clipen ${run.provider} 重新啟動 Clipen。`,
      `Send a revision from “Review” and ${provider.name} takes over from the current version. To let ${providerName(run.provider)} carry on, restart Clipen with clipen ${run.provider}.`) }
    : productionProblem(run.error_code, provider.name)
  const progress = production.progress
  const activity = progress?.activity ?? []
  // Show the AI's last words only when they are its own explanation, not a login or network error it relayed.
  const explains = !failed || ['provider_stopped_early', 'delivery_blocked'].includes(run.error_code ?? '')
  const message = explains ? progress?.ai_message?.trim() || null : null
  const job = production.local_jobs.find((entry) => entry.state === 'running')
  const previewRunning = production.preview && ['queued', 'running'].includes(production.preview.state)
  const title = failed ? problem.title : run.state === 'cancelled' ? t('已停止製作', 'Production stopped')
    : run.phase === 'user_edit' ? t('修改已儲存', 'Your change is saved') : run.state === 'succeeded' ? t('影片完成了', 'Your film is ready')
      : run.state === 'queued' ? t('等待開始製作', 'Waiting to start') : t('AI 正在製作', 'The AI is making your film')
  const current = job ? (job.kind === 'setup' ? t('首次使用，正在準備語音功能。', 'First run: preparing speech recognition.') : t('正在整理對話與字幕。', 'Working through speech and captions.'))
    : previewRunning ? t('正在輸出影片。', 'Rendering the film.') : activity.at(-1)?.label ?? t('正在準備製作。', 'Getting ready.')
  const download = job?.kind === 'setup' && job.total_bytes && job.total_bytes > 0
    ? Math.max(0, Math.min(100, Math.round((job.completed_bytes ?? 0) / job.total_bytes * 100))) : null
  const elapsed = elapsedLabel(progress?.started_at, now)
  // Local work (rendering, preparing speech) reports its own progress; the pulse is for the AI itself.
  const beat = active && run.state === 'running' && !job && !previewRunning ? pulse([progress?.ai_output_at, progress?.updated_at, progress?.started_at], now) : null
  const steps = activity.at(-1)?.count ?? 0
  const slept = progress?.slept_seconds ?? 0
  const sleptMinutes = Math.max(1, Math.round(slept / 60))
  const sleptLabel = sleptMinutes < 60 ? t(`${sleptMinutes} 分鐘`, `${sleptMinutes} min`) : t(`${Math.floor(sleptMinutes / 60)} 小時 ${sleptMinutes % 60} 分鐘`, `${Math.floor(sleptMinutes / 60)} h ${sleptMinutes % 60} min`)
  const issues = [...new Map((production.validation?.issues ?? []).map((issue) => [issue.code, issue])).values()]
  // When the AI stopped on its own, its last message is the clearest explanation; show it up front.
  const messageUpFront = failed && message !== null
  const diagnostics = JSON.stringify({ run_id: run.run_id, state: run.state, phase: run.phase, error_code: run.error_code,
    tool_calls: run.budget.tool_calls, max_tool_calls: run.budget.max_tool_calls,
    preview_error: production.preview?.error_code ?? null, local_jobs: production.local_jobs,
    validation: production.validation, recent_tools: activity.filter((entry) => entry.tool).map((entry) => ({ tool: entry.tool, at: entry.created_at })) }, null, 2)
  async function copyDiagnostics() {
    try { await navigator.clipboard.writeText(diagnostics); setCopied(true) } catch { setCopied(false) }
  }

  if (compact) {
    // The review page shows its own render progress, so while a film renders the line only says the AI is at work.
    const line = failed ? problem.title : active && !previewRunning ? t(`${title}：${current}`, `${title}: ${current}`) : title
    return <section className={`production-status-line ${failed ? 'has-problem' : ''} ${active ? 'is-active' : ''} ${beat ? `is-${beat.tone}` : ''}`} aria-label={t('製作狀態', 'Production status')}>
      <span className="production-status-dot" aria-hidden="true" />
      {/* Only the line is announced; the ticking clock beside it would interrupt every second. */}
      <p><span role="status">{line}</span>{beat ? <small>{beat.text}</small> : active && elapsed ? <small>{elapsed}</small> : null}</p>
      {canResume && <button className="button secondary" type="button" disabled={busy} onClick={onResume}>{t('繼續這份草稿', 'Continue this draft')}</button>}
      {active && <button className="button ghost" type="button" disabled={busy} onClick={onCancel}>{t('停止製作', 'Stop')}</button>}
      {onView && <button className="button ghost" type="button" onClick={onView}>{t('查看詳情', 'Details')}</button>}
    </section>
  }

  return <section className={`production-status-panel ${failed ? 'has-problem' : ''} ${active ? 'is-active' : ''}`} aria-labelledby="production-status-heading">
    <div className="production-status-heading"><h3 id="production-status-heading" role="status">{active && <span className={`production-live ${beat ? `is-${beat.tone}` : ''}`} aria-hidden="true" />}{title}</h3>
      {active && elapsed && <span className="production-elapsed">{elapsed}</span>}</div>
    {(active || failed) && !mismatch && progress?.stages && <StageBar stages={progress.stages} reached={progress.reached ?? -1} active={active} />}
    <p className="production-now">{failed ? problem.next : active ? <>{run.state === 'queued' ? t('排隊中，馬上開始。', 'Queued; starting shortly.') : current}{steps > 1 && !job && !previewRunning ? <small>{t(`這一步做了 ${steps} 次操作`, `${steps} actions in this step`)}</small> : null}</>
      : run.state === 'cancelled' ? t('草稿已保留。可以先看影片，或到「審片修改」交給 AI 接著改。', 'The draft is kept. Watch it, or hand it back to the AI from “Review”.')
        : t('滿意就按「下載影片」存到電腦；想改的話按「審片並交給 AI 修改」。', 'Happy with it? Press “Download the film”. To change it, press “Review and have the AI change it”.')}</p>
    {beat && <p className={`production-pulse is-${beat.tone}`}>{beat.text}{beat.hint && <small>{beat.hint}</small>}</p>}
    {active && previewRunning && <div className="production-job"><progress aria-label={t('輸出影片進度', 'Render progress')} value={production.preview?.progress ?? 0} max={1} /><span>{t('輸出影片', 'Rendering')} {Math.round((production.preview?.progress ?? 0) * 100)}%{production.preview?.stage ? ` · ${production.preview.stage}` : ''}</span></div>}
    {slept >= 60 && <p className="production-slept" role="note">{t(`這次製作期間 Mac 睡眠了約 ${sleptLabel}，製作在這段時間暫停${failed ? '，這可能是沒有完成的原因' : ''}。製作時請接上電源，或不要闔上螢幕。`,
      `The Mac slept for about ${sleptLabel} during this production, and the work paused meanwhile${failed ? ', which may be why it did not finish' : ''}. Plug in, or keep the lid open, while a film is made.`)}</p>}
    {active && /Mac/.test(navigator.platform) && <p className="production-status-note">{t('製作時別闔上螢幕：用電池時闔上會讓 Mac 睡著，製作也會暫停。', 'Keep the lid open: on battery, closing it puts the Mac to sleep and pauses the work.')}</p>}
    {active && download !== null && <div className="production-job"><progress aria-label={t('準備語音功能', 'Preparing speech recognition')} value={download} max={100} /><span>{t(`語音功能準備進度 ${download}%`, `Preparing speech recognition ${download}%`)}</span></div>}
    {messageUpFront && <blockquote className="production-ai-message"><strong>{t('AI 的說明', 'What the AI says')}</strong><p>{message}</p></blockquote>}
    {blocked && issues.length > 0 && <ul className="production-blockers">{issues.map((issue) => <li key={issue.code}>{productionIssue(issue.code)}</li>)}</ul>}
    <div className="production-recovery-actions">
      {failed && (production.preview?.state === 'succeeded' || production.last_successful_preview?.state === 'succeeded') && <a className="button secondary" href="#production-output" onClick={onView}>{t('查看影片', 'Watch the film')}</a>}
      {canRefine && onRefine && <button className="button primary" type="button" disabled={busy} onClick={onRefine}>{mismatch ? t(`審片後用 ${provider.name} 修改`, `Review, then revise with ${provider.name}`) : t('審片並交給 AI 修改', 'Review and hand to the AI')}</button>}
      {canResume && <button className={`button ${canRefine && onRefine ? 'secondary' : 'primary'}`} type="button" disabled={busy} onClick={onResume}>{t('繼續這份草稿', 'Continue this draft')}</button>}
      {failed && <button className="button secondary" type="button" disabled={busy} onClick={onEdit}>{t('重新製作', 'Make it again')}</button>}
      {active && <button className="button ghost" type="button" disabled={busy} onClick={onCancel}>{t('停止製作', 'Stop')}</button>}
    </div>
    <details className="production-more"><summary>{t('查看製作詳情', 'Production details')}</summary>
      {progress?.request && <div className="production-detail"><strong>{t('你這次的要求', 'What you asked for')}</strong><p>{progress.request}</p></div>}
      {failed && <div className="production-detail"><strong>{t('發生了什麼', 'What happened')}</strong>
        <p>{problem.reason}</p>
        <p>{t(`你的草稿都還在，沒有被刪掉。${canResume ? '「繼續這份草稿」會接著目前的進度做，' : ''}「重新製作」會另外做一支新影片。`,
          `Your draft is safe. ${canResume ? '“Continue this draft” carries on from where it got to; ' : ''}“Make it again” makes a separate new film.`)}</p>
      </div>}
      {message && !messageUpFront && <div className="production-detail"><strong>{t('AI 的說明', 'What the AI says')}</strong><p className="production-ai-text">{message}</p></div>}
      {issues.length > 0 && !blocked && <div className="production-checks"><strong>{active ? t('AI 還在處理的事', 'What the AI is still working on') : t('還需要處理的事', 'What is left to do')}</strong>
        <ul>{issues.map((issue) => <li key={issue.code}>{productionIssue(issue.code)}</li>)}</ul>
      </div>}
      {activity.length > 0 && <div className="production-activity"><strong>{t('AI 做了哪些事', 'What the AI did')}</strong>
        <ol>{activity.map((entry) => <li key={entry.sequence}><time dateTime={entry.created_at}>{timeLabel(entry.created_at)}</time><span>{entry.label}</span></li>)}</ol>
        <p>{t('這是製作過程的步驟，實際結果請以影片為準。', 'These are steps along the way; the film itself is what counts.')}</p>
      </div>}
      <div className="production-detail-footer">
        <button className="button ghost" type="button" onClick={onRefresh}>{t('重新整理', 'Refresh')}</button>
        <details className="production-diagnostics"><summary>{t('回報問題用的技術資料', 'Technical details for bug reports')}</summary>
          <p>{t('一般不需要看這裡。向我們回報問題時，可以複製這段資料一起附上，裡面不含你的影片或聲音檔案。', 'You normally will not need this. When you report a problem, copy it in; it contains none of your video or sound.')}</p>
          <button className="button ghost" type="button" onClick={() => void copyDiagnostics()}>{copied ? t('已複製', 'Copied') : t('複製技術資料', 'Copy details')}</button>
          <pre>{diagnostics}</pre>
        </details>
      </div>
    </details>
  </section>
}
