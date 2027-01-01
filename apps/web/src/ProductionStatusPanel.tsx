import { Seen } from './features'
import { desktop } from './desktop'
import { t } from './i18n'
import { useEffect, useState } from 'react'
import type { AiSigns, Doing, EditAgentStatus } from './api'
import { signText } from './doing'
import { deliveryHint, productionProblem } from './productionMessages'
import { AIMark } from './AIMark'
import { AnotherAI } from './AI'
import { providerName, useProvider } from './providerContext'
import { effortName } from './effort'
import { effortOf, modelText, useAI } from './useAI'
import { PowerNotice } from './PowerNotice'
import { StudioIcon } from './StudioIcon'
import { when } from './reviewModel'
import { mainWindow, markRunStart, runSpent } from './useQuota'
import { expected, percentText } from './productionEstimate'
import { UsageCountdown } from './UsageCountdown'
import { changesFilm, elapsedLabel, finishingAlone, latestMove, opening, ownWork, STAGE_NAMES, stageOf, stepClass } from './productionStages'
import { machine } from './system'
import { lastSign, tempoAt } from './aiMotion'
import type { Tempo } from './aiMotion'

type Props = { /** What the AI's program says of itself (doing.ts); null where nothing is known of it yet. */ doing?: Doing | null; /** Stops an AI that is silent and goes on from what it had done. */ onRestart?: () => void; status: EditAgentStatus; busy: boolean; onResume: () => void; onCancel: () => void; onEdit: () => void
  /** The folder of footage can be read just now. */
  footageThere?: boolean
  /** Turns carrying on by itself, once the plan's usage is back, on or off for this draft. */
  onAutoResume?: (enabled: boolean) => void
  /** With the session token, the screen choice can be changed while the AI works. */
  csrf?: string
  }

type Pulse = { tone: Tempo; text: string; hint?: string; /** Said whatever the tone: it is a fact, not a reading of the silence. */ told?: boolean; silent?: boolean }
/** The same from what its program says itself. */
function told(ai: AiSigns, now: number): Pulse | null {
  const said = signText(ai, now, t)
  return said && { tone: said.tone === 'held' ? 'thinking' : said.tone, text: said.text, told: true, silent: said.tone === 'quiet', hint: said.tone === 'quiet' ? t('可能斷了。重來會接著做，會再用一點額度。', 'It may be cut off. Starting again goes on from here and uses a little more quota.') : undefined }
}
/** Whether the AI is visibly at work, from the last moment its process or one of its tools showed life. */
function pulse(progress: Parameters<typeof lastSign>[0], now: number): Pulse | null {
  const last = lastSign(progress)
  if (last === null) return null
  const tone = tempoAt(last, now)
  const seconds = Math.max(0, Math.floor((now - last) / 1000))
  if (tone === 'working') return { tone, text: t('AI 正在工作', 'The AI is working') }
  if (tone === 'thinking') return { tone, text: t('AI 正在想', 'The AI is thinking') }
  return { tone: 'quiet', text: t(`已經 ${Math.floor(seconds / 60)} 分鐘沒有新動作`, `Nothing new for ${Math.floor(seconds / 60)} min`) }
}

function remaining(low: number, high: number): string {
  const [a, b] = [Math.max(1, Math.round(low)), Math.max(1, Math.round(high))]
  return a < b ? `${a}–${b}` : `${b}`
}

function lengthLeft(seconds: number): string {
  return seconds < 55 ? t(`${Math.max(5, Math.ceil(seconds / 5) * 5)} 秒`, `${Math.max(5, Math.ceil(seconds / 5) * 5)}s`) : t(`${Math.round(seconds / 60) || 1} 分鐘`, `${Math.round(seconds / 60) || 1} min`)
}

/** One light line above the film, so the film keeps the screen: what the AI is doing, and what to do next. */
export function ProductionStatusPanel({ status, busy, footageThere = false, onResume, onCancel, onEdit, onAutoResume, onRestart, doing, csrf }: Props) {
  const provider = useProvider()
  const [now, setNow] = useState(() => Date.now())
  // The silence the person chose to wait out, by the last sign before it.
  const [quietOver, setQuietOver] = useState<string | null>(null)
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
  const { account } = useAI()
  const quotaWindow = mainWindow(account?.quota ?? null)
  const runId = status.latest_run?.run_id
  // A film started elsewhere (or before this page opened) is counted from the first reading seen here.
  useEffect(() => { if (running && runId) markRunStart(runId, quotaWindow, true) }, [running, runId, quotaWindow])
  // An AI that says nobody is signed in: the page then says so too, and notices once somebody is.
  const signedOut = status.latest_run?.state === 'failed' && status.latest_run.error_code === 'provider_authentication_required' && status.latest_run.provider === provider.id
  const { look } = provider
  const [lookedAt, setLookedAt] = useState<string | null>(null)
  const gone = signedOut || (status.latest_run?.state === 'failed' && status.latest_run.error_code === 'provider_unavailable' && status.latest_run.provider === provider.id)
  useEffect(() => { if (gone && runId) void look?.().then(() => setLookedAt(runId)) }, [gone, runId, look])
  const signedInAgain = signedOut && lookedAt === runId && provider.ready === true
  const production = status.production
  const run = production ? status.latest_run : null
  if (!production || !run) return null
  const active = ['queued', 'running'].includes(run.state)
  // The AI is done and only Clipen's own work is left: news of a film on its way, not of something wrong.
  const alone = finishingAlone(status, now)
  const failed = ['failed', 'interrupted'].includes(run.state) && alone !== 'making' && alone !== 'checking'
  const stopped = run.state === 'cancelled'
  const done = run.state === 'succeeded'
  // Timeouts, a lost connection, account usage limits and early stops leave a valid draft that can continue later.
  const continues = (run.state === 'failed' && ['provider_timed_out', 'provider_usage_limit', 'provider_stopped_early', 'provider_protocol_error', 'provider_authentication_required', 'provider_model_unavailable', 'clipen_error', 'footage_gone', 'footage_folder_gone', 'footage_missing', 'workspace_gone', 'workspace_moved', 'disk_full', 'disk_readonly', 'provider_network_error'].includes(run.error_code ?? ''))
    || (run.state === 'interrupted' && run.error_code === 'controller_stopped')
  // A draft held back by delivery checks, or an AI that stopped to ask for something, is fixed through a revision request.
  const refused = run.state === 'failed' && run.error_code === 'provider_mismatch'
  const canResume = continues || refused || (stopped && (production.only_to_be_made === true || (production.left_of_a_change ?? 0) > 0))
  // Another AI than the one that was at it is in use now: it goes on from there, and the button says whose usage that takes.
  const handing = canResume && !production.only_to_be_made && provider.id !== undefined && run.provider !== provider.id
  // The words name the button that is there.
  const goesOn = production.only_to_be_made ? t('接著算完', 'Finish making it') : (production.left_of_a_change ?? 0) > 0 ? t('接著改', 'Go on') : t('接著剪', 'Carry on')
  const changes = (production.left_of_a_change ?? 0) > 0 || changesFilm(production.progress)
  const problem = handing ? { title: refused ? t(`${providerName(run.provider)} 剪到一半`, `${providerName(run.provider)} was cutting this`) : productionProblem(run.error_code, providerName(run.provider), production.progress?.error_reason).title, next: t('做好的會留著。', 'What is done is kept.') }
    : refused ? { title: t('可以接著剪', 'Ready to carry on'), next: '' }
    : signedInAgain ? { title: t(`${provider.name} 可以用了`, `${provider.name} can be used again`), next: '' }
    // Said of now, not of when it stopped: the disk may be there again.
    : productionProblem(footageThere && run.error_code === 'footage_gone' ? 'footage_back' : run.error_code, provider.name, production.progress?.error_reason)
  const progress = production.progress
  const sampling = active && progress?.before_sample === true
  const own = active ? ownWork(progress) : null
  const job = production.local_jobs.find((entry) => entry.state === 'running')
  const previewRunning = production.preview && ['queued', 'running'].includes(production.preview.state)
  const title = own ? own.title : alone === 'checking' ? t('正在檢查聲音和畫面', 'Checking sound and picture') : alone === 'making' ? t('正在做預覽', 'Making the preview') : alone ? production.preview?.state === 'cancelled' ? t('預覽停了', 'The preview stopped') : t('預覽沒做成', 'The preview was not made') : failed ? problem.title : stopped ? (production.left_of_a_change ?? 0) > 0 ? t('停了，片子沒變', 'Stopped; the film is as it was') : t('已停止製作', 'Production stopped')
    : run.phase === 'user_edit' ? t('修改已儲存', 'Your change is saved') : done ? t('影片完成了', 'Your film is ready')
      : run.state === 'queued' ? t('等待開始製作', 'Waiting to start') : sampling ? t('AI 正在做樣片', 'The AI is making the sample') : changesFilm(progress) ? t('AI 正在修改', 'The AI is changing your film') : t('AI 正在製作', 'The AI is making your film')
  const current = progress?.footage_waiting && active ? t('等你按「允許」', 'Waiting for you to press “Allow”') : job ? (job.kind === 'setup' ? t('正在準備語音（只有第一次）', 'Preparing speech (first time only)') : t('正在整理對話與字幕', 'Working through speech and captions'))
    : previewRunning ? (production.preview!.state === 'running' ? t(`正在更新預覽 · ${Math.round(Math.max(0, Math.min(1, production.preview!.progress)) * 100)}%`, `Updating the preview · ${Math.round(Math.max(0, Math.min(1, production.preview!.progress)) * 100)}%`) : t('準備更新預覽', 'Getting ready to update the preview')) : progress?.activity.at(-1)?.label ?? t('正在準備製作', 'Getting ready')
  const elapsed = elapsedLabel(progress?.started_at, now)
  // Local work (rendering, preparing speech) reports its own progress; the pulse is for the AI itself.
  const beat = active && run.state === 'running' && !job && !previewRunning && !own ? (doing?.ai ? told(doing.ai, now) : pulse(progress, now)) : null
  const slept = progress?.slept_seconds ?? 0
  // An activity line that only restates that it started adds nothing.
  const asked = active && progress?.footage_waiting === true
  const generic = /開始製作|準備製作|started|getting ready/i.test(current)
  const move = latestMove(progress)
  // What to do next, in one short line under the status, only when something needs the person.
  const blocked = run.state === 'failed' && run.error_code === 'delivery_blocked' ? deliveryHint(production.validation, production.draft.timeline.frame_rate) : null
  // Out of usage, the countdown says when it carries on, in place of the general line.
  const usagePlan = !handing && outOfUsage && status.auto_resume?.run_id === run.run_id ? status.auto_resume : null
  const hint = (stopped || failed) && production.only_to_be_made ? t('剩下的不用 AI 額度', 'The rest uses no AI quota')
    : (stopped || handing) && (production.left_of_a_change ?? 0) > 0 ? t(`改好的 ${production.left_of_a_change} 處還在`, `${production.left_of_a_change} done so far, kept`)
    : alone ? null
    : failed ? usagePlan ? null : blocked ?? problem.next.replace(t('接著剪', 'Carry on'), goesOn) : asked ? t('要讀毛片的硬碟，請在跳出的視窗按「允許」。', 'To read the disk with your footage, press “Allow” in the window that opened.') : beat?.hint ?? (slept >= 60 && active ? t(`${machine()}睡著，剪片暫停過。請接電源。`, `The ${machine()} slept and the work paused. Plug it in.`) : null)
  // Time left, from what films like this usually take; never a countdown it cannot keep.
  // The time a film waited for the person is not work; what the AI did before the pause is.
  const minutesSoFar = progress?.started_at ? (now - new Date(progress.started_at).getTime()) / 60000 + (progress.worked_seconds_before ?? 0) / 60 : null
  const next = active ? expected(status.rounds, account, Boolean(progress?.request), quotaWindow) : null
  const expectedMinutes = next?.seconds?.map((seconds) => seconds / 60) ?? null
  // Once the AI is through, how fast the shots are being made says more than any film before.
  const making = own && progress?.own_work?.left_seconds
  const left = own ? making ? t(`約 ${lengthLeft(making)}`, `about ${lengthLeft(making)}`) : null : sampling ? null : active && expectedMinutes && minutesSoFar !== null
    ? minutesSoFar < expectedMinutes[1] ? t(`約 ${remaining(expectedMinutes[0] - minutesSoFar, expectedMinutes[1] - minutesSoFar)} 分鐘`, `about ${remaining(expectedMinutes[0] - minutesSoFar, expectedMinutes[1] - minutesSoFar)} min`)
      // Only against films made here the same way: a harder thinking AI has no "usual" yet.
      : next?.rough ? null : t('比平常久一些', 'taking longer than usual')
    : null
  const spent = runSpent(run.run_id, quotaWindow)
  const windowName = quotaWindow?.kind === 'weekly' ? t('每週額度', 'weekly limit') : t('5 小時額度', '5-hour limit')
  const spentPercent = !spent ? null : spent.percent < 1 ? t('不到 1%', 'under 1%') : `${spent.percent}%${spent.late ? '+' : ''}`
  const about = next?.percent ? percentText(next.percent) : null
  const spentText = spentPercent && active ? t(`這次用了${windowName} ${spentPercent}${about ? `（預計 ${about}）` : ''}`, `This round has used ${spentPercent} of the ${windowName}${about ? `; about ${about} expected` : ''}`)
    : spentPercent && done ? t(`用了${windowName} ${spentPercent}`, `Used ${spentPercent} of the ${windowName}`) : null
  const finishedAt = done && run.completed_at ? when(run.completed_at) : null
  const stages = progress?.stages ?? []
  const reached = typeof progress?.reached === 'number' ? progress.reached : -1
  // Where it stopped, in a few words, ahead of what to do next, so a stopped film reads as one line.
  const stoppedBefore = failed && !alone && !changesFilm(progress) && reached >= 0 && stages[reached + 1] ? STAGE_NAMES[stages[reached + 1]]?.() : undefined
  const where = stoppedBefore ? t(`已停在${stoppedBefore}前。`, `Stopped before ${stoppedBefore}.`) : ''

  const toneClass = failed ? 'has-problem' : stopped ? 'is-stopped' : done ? 'is-done' : active || alone ? 'is-active' : ''
  // The steps show from the first second, empty until the first one starts, so the bar never appears halfway through.
  const { planned, step: at, reached: been } = stageOf(progress)
  const step = active ? at : -1
  const search = progress?.music_search && active ? t('也在找配樂', 'Also looking for music') : null
  // Stopped by hand there is one thing more to say, and room for it beside.
  const besides = stopped && !own && !alone && Boolean(hint)
  const detail = own ? own.detail : alone === 'making' && previewRunning ? current : failed ? [handing ? null : where, hint].filter(Boolean).join(t('', ' ')) : besides ? hint : search ?? ''
  // While the AI works the line opens with what it is doing right now, in words: it goes back and forth between the steps, so a
  // step number would only say how far it once got. Local work (speech, preview) and a wait name themselves.
  const doingNow = !active || own ? null : asked || job || previewRunning ? current : step < 0 ? (generic ? t('正在交給 AI', 'Handing it to the AI') : current) : move ?? STAGE_NAMES[planned[step]]?.() ?? planned[step]
  const effort = effortOf(account)
  const by = active && run.provider === provider.id ? [modelText(account), effort && effortName(effort)].filter(Boolean).join(' · ') : ''
  return <section className={`production-status-line ${toneClass} ${beat ? `is-${beat.tone}` : ''}`} aria-label={t('製作狀態', 'Production status')}>
    <div className="production-status-top">
      <span className="production-status-dot" aria-hidden="true" />
      {/* One row: the state, the step and the time left, then the actions. Only the title is announced; the ticking clock beside it would interrupt every second. */}
      <p className="production-status-headline">
        {(active || failed) && <AIMark id={run.provider} />}
        <strong>{doingNow ? opening(doingNow) : title}</strong><span className="sr-only" role="status">{title}</span>
        {finishedAt && <span className="production-status-time">{finishedAt}</span>}
        {active && elapsed && <span className="production-status-time">{[elapsed, left].filter(Boolean).join(' · ')}</span>}
        {!active && left && <span className="production-status-time">{left}</span>}
        {beat?.silent && <span className="production-status-beat">{beat.text}</span>}
      </p>
      {(detail || usagePlan || (done && spentText)) && <p className="production-status-detail">
        {detail && <span data-tip={detail}>{detail}</span>}
        {usagePlan && <UsageCountdown plan={usagePlan} />}
        {done && spentText && <span>{spentText}</span>}
      </p>}
      {by && <span className="production-status-by" data-tip={spentText ?? undefined}>{by}</span>}
      <div className="production-status-actions">
        {active && csrf && <PowerNotice csrf={csrf} compact />}
        {beat?.silent && onRestart && quietOver !== doing?.ai?.at && <><button className="button secondary" type="button" disabled={busy} onClick={() => setQuietOver(doing!.ai!.at)}>{t('繼續等', 'Keep waiting')}</button>
          <button className="button secondary" type="button" disabled={busy} onClick={onRestart}>{t('重來', 'Start again')}</button></>}
        {active && <button className="button secondary production-stop" type="button" disabled={busy} onClick={onCancel}><StudioIcon name="stop" size={16} />{t('停止', 'Stop')}</button>}
        {usagePlan && onAutoResume && <Seen of="auto_resume" />}
        {canResume && <Seen of="resume" />}
        {usagePlan && onAutoResume && <button className="button secondary" type="button" disabled={busy} onClick={() => onAutoResume(!usagePlan.enabled)}>
          {usagePlan.enabled ? t('關掉自動繼續', 'Turn off auto-continue') : t('恢復後自動繼續', 'Auto-continue')}</button>}
        {desktop && provider.id && run.state === 'failed' && run.error_code === 'provider_authentication_required' && !handing && !signedInAgain
          && <button className="button primary" type="button" disabled={busy} onClick={() => desktop?.getAI('sign-in', provider.id!)}>{t('登入', 'Sign in')}</button>}
        {canResume && !production.only_to_be_made && <AnotherAI disabled={busy} />}
        {canResume && (handing ? <button className="button primary production-hand-over" type="button" disabled={busy} onClick={onResume}><AIMark id={provider.id} />
          {changes ? t(`用 ${provider.name} 的額度接著改`, `Go on with ${provider.name}’s quota`) : t(`用 ${provider.name} 的額度接著剪`, `Carry on with ${provider.name}’s quota`)}</button>
          : <button className="button secondary" type="button" disabled={busy} onClick={onResume}>{goesOn}</button>)}
        {(failed || stopped) && !alone && <button className="button secondary" type="button" disabled={busy} onClick={onEdit}><StudioIcon name="refresh" size={16} />{t('重新製作', 'Make it again')}</button>}
      </div>
    </div>
    {active && <ol className="production-steps" aria-hidden="true">
      {planned.map((stage, index) => <li key={stage} className={stepClass(index, step, been)} />)}
    </ol>}
    {hint && !failed && !besides && <p className="production-status-hint">{hint}</p>}
    {active && progress?.unguarded && <p className="production-status-hint" role="status">{t('毛片保護有一層沒開；剪完會比對毛片。', 'One layer of footage protection is off; the footage is compared at the end.')}</p>}
  </section>
}
