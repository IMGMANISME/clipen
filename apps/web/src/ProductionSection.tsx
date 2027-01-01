import { type Told } from './Silence'
import { Trouble, troubleOf } from './Trouble'
import { locale, t, useLocale } from './i18n'
import { PowerNotice } from './PowerNotice'
import { useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { ApiError, answerProduction, cancelEditAgent, getEditAgent, getProductionSkills, resumeProduction, setAutoResume, startProduction } from './api'
import type { AspectRatio, DirectoryAvailability, EditAgentStatus, PersonAnswer, ProductionSkill } from './api'
import { EditingSkills, editingChoices, isEditingSkill } from './EditingSkills'
import { shapeAfterTemplateChange } from './templateShape'
import { ProductionStatusPanel } from './ProductionStatusPanel'
import { ProductionMusicPicker } from './ProductionMusicPicker'
import { ProductionWorkbench } from './ProductionWorkbench'
import { deliveryIssues, deliveryRequest, productionProblem } from './productionMessages'
import { needsTheBar, finishingAlone, settlesSoon } from './productionStages'
import { PromptHistory } from './PromptHistory'
import { SkillPicker } from './SkillPicker'
import { forgetMusicChoice, keepMusicChoice, keptMusicChoice } from './musicWay'
import { forgetTemplateChoice, storedTemplateChoice } from './templateChoice'
import { briefAfterTemplateChange, isLearntStyle, learntStyleBriefs } from './templateBrief'
import { StudioIcon } from './StudioIcon'
import { RequestSays, SettingQuestions, captionsText } from './RequestSettings'
import { BrandRow } from './Brand'
import { CaptionsRow, LengthRow, Row, ShapeRow, WindowRow } from './SetupRows'
import { EffortButton, ModelButton, SignInWindow, usedUpText } from './AI'
import { readRequest } from './requestReading'
import { chosenFromFilm, forgetSetup, settle, storeSetup, storedSetup, withStored } from './requestSettings'
import type { Chosen, Difference } from './requestSettings'
import { usePromptDraft } from './usePromptDraft'
import { useConsent } from './useConsent'
import { WaitingCard } from './WaitingCard'
import { askToNotify, doneTitles, notifyDone } from './notice'
import { useProvider } from './providerContext'
import { useAI } from './useAI'
import { LENGTH_CHOICES, autoLength, lengthText } from './filmLength'
import { expected, expectedText, thinksLong } from './productionEstimate'
import { effortName, longText } from './effort'
import { useDoing } from './doing'
import { WaitingCursors } from './AiCursors'
import { useTempo } from './AiFloat'
import { WaitingFootage, WorkDone } from './WaitingFootage'
import { turnPage } from './motion'
import { firstToRunOut, mainWindow, markHandedOver, markRunStart } from './useQuota'
import { useFootageBack } from './footageBack'

/** onShown tells the project bar which view shows and whether a film has been begun, so its tabs stay the same. */
type Props = { projectId: string; projectName: string; requestedView?: { view: 'edit' | 'new'; nonce: number; seekSeconds?: number; seekVersionId?: string }; csrf: string; brief: string; sourceReady: boolean; /** What the disk of the footage is called, while that is not connected. */ sourceDisk?: string | null; /** Why it cannot be read just now. */ sourceIs?: DirectoryAvailability; sourceFolderName?: string | null; onShown?: (view: 'edit' | 'new', begun: boolean) => void; toolSlot?: Element | null; onAddFootage?: () => void; onNewProject?: () => void
  /** The last whole check of the footage, and the one that goes on now. */ checked?: string | null; /** The last check came to its end. */ checkedWell?: boolean; checking?: { done: number; of: number | null } | null
  /** failed: it was asked for and could not begin. */ onWaitsForCheck?: (waits: boolean, failed?: boolean) => void
  /** Another page is open; this one only waits to begin the film. */ away?: boolean }

const SHAPE_SIZES: Record<AspectRatio, [number, number]> = { '16:9': [16, 9], '9:16': [9, 16], '1:1': [1, 1], '4:5': [4, 5] }

/** The request a film starts from without a template, in both languages. */
const GENERIC_BRIEF: [string, string] = ['用素材剪出一支有清楚故事的影片：保留最值得看的瞬間與真實的對話，加上字幕、配樂、適合的轉場、片頭與跟著畫面節奏的動態設計。',
  'Cut the footage into a film with a clear story: keep the moments most worth watching and the real conversations, with captions, music, fitting transitions, an opening title and motion design that moves with the picture.']

// The last reading of each project's production, so coming back to the edit tab shows it at once
// and refreshes it in place, instead of an empty loading panel each time.
const lastStatus = new Map<string, { locale: string; value: EditAgentStatus }>()
let lastSkills: { locale: string; value: ProductionSkill[] } | null = null

export function ProductionSection({ projectId, projectName, requestedView, csrf, brief, sourceReady, sourceDisk = null, sourceIs, sourceFolderName = null, onShown, toolSlot, onAddFootage, onNewProject, checked = null, checkedWell = false, checking = null, onWaitsForCheck, away = false }: Props) {
  const provider = useProvider()
  const [skills, setSkills] = useState<ProductionSkill[]>(() => lastSkills?.locale === locale ? lastSkills.value : [])
  // The person's own editing Skills for the new film, on top of its template.
  const [chosenSkills, setChosenSkills] = useState<string[]>([])
  const [musicId, setMusicId] = useState('')
  const [homeChoice] = useState(() => storedTemplateChoice(projectId))
  const [skillId, setSkillId] = useState(homeChoice?.skillId ?? 'clipen-basic')
  const [visualStyleId, setVisualStyleId] = useState(homeChoice?.visualStyleId ?? 'open')
  const [templateId, setTemplateId] = useState(homeChoice?.templateId ?? '')
  const [fontStyleId, setFontStyleId] = useState(homeChoice?.fontStyleId ?? 'default')
  // The film's length and shape, and who each is from. An empty length leaves it to the template's default for this
  // shape. The template suggests a shape, the person decides, and it stays for every revision; one they picked by
  // hand outranks the one each template brings. What nobody picked follows the request (requestSettings.ts).
  const [chosen, setChosenNow] = useState<Omit<Chosen, 'music'>>(() => withStored({
    length: { seconds: '', custom: false, by: 'default' }, shape: shapeAfterTemplateChange({ value: '16:9', by: 'default' }, homeChoice?.aspectRatio), captions: null, music: { touched: false, none: false }, kept: {},
  }, storedSetup(projectId)))
  const [noMusic, setNoMusic] = useState<boolean | null>(() => { const kept = keptMusicChoice(projectId); return kept.none ?? (kept.way ? false : null) })
  // Set once the person has touched the music, so a later reading of the film does not bring its song back.
  const musicSet = useRef(false)
  function setChosen(change: Partial<Omit<Chosen, 'music'>>) {
    const next = { ...chosen, ...change }
    setChosenNow(next)
    storeSetup(projectId, { ...next, music: { touched: false, none: false } })
  }
  function chooseMusic(next: string, none: boolean | null) {
    musicSet.current = true
    setMusicId(next); setNoMusic(none)
    keepMusicChoice(projectId, { musicId: next || undefined, none: none ?? undefined })
  }
  const skillChoices = editingChoices(skills.filter(isEditingSkill))
  const [musicLabel, setMusicLabel] = useState('')
  const { account, ready: aiReady } = useAI()
  const usedUp = usedUpText(account)
  const [signing, setSigning] = useState(false)
  const quota = account?.quota ?? null
  const genericBrief = t(...GENERIC_BRIEF)
  const [intent, setIntent] = usePromptDraft(projectId, 'production', brief || genericBrief)
  // The request the template just replaced, so the switch is visible and can be undone.
  const [replaced, setReplaced] = useState<{ previous: string } | null>(null)
  function followTemplateBrief(nextTemplateId: string, from: ProductionSkill[], announce = true) {
    const templates = [...from.flatMap((skill) => skill.templates ?? []), ...learntStyleBriefs(from)]
    const next = briefAfterTemplateChange(intent, nextTemplateId, templates, brief || genericBrief, genericBrief)
    if (next === null) return
    if (announce && intent.trim()) setReplaced({ previous: intent })
    setIntent(next)
  }
  const briefDefaults = new Set([genericBrief, ...[...skills.flatMap((skill) => skill.templates ?? []), ...learntStyleBriefs(skills)].map((item) => item.default_brief ?? '').filter(Boolean)])
  // Words the person wrote (or the project's own brief) are theirs: switching templates leaves them alone.
  const typedBrief = Boolean(intent.trim()) && !briefDefaults.has(intent.trim())
  // What the person's own words say of the settings. Clipen's words for a template are left out in either language.
  const given = useMemo(() => [...GENERIC_BRIEF, ...skills.flatMap((skill) => skill.templates ?? []).flatMap((item) => item.given_briefs ?? [item.default_brief ?? '']), ...learntStyleBriefs(skills).map((item) => item.default_brief)], [skills])
  const reading = useMemo(() => readRequest(intent, given), [intent, given])
  const setup = settle(reading, { ...chosen, music: { touched: Boolean(musicId) || noMusic !== null, none: !musicId && noMusic === true } }, LENGTH_CHOICES)
  const targetSeconds = setup.length.seconds, customLength = setup.length.custom, aspect = setup.shape.value
  const targetDuration = Math.round(Number(targetSeconds))
  const autoDuration = targetSeconds.trim() === ''
  const durationValid = autoDuration || (Number.isFinite(targetDuration) && targetDuration >= 10 && targetDuration <= 1200)
  const chooseLength = (seconds: string, custom: boolean) => setChosen({ length: { seconds, custom, by: 'hand' } })
  // Pressing start with a difference still open asks about it first; the last answer starts the film.
  const [asked, setAsked] = useState<string[] | null>(null)
  const [answered, setAnswered] = useState(0)
  // Only the differences there were at the press: one that turns up later waits for the next press.
  const asking = asked !== null && setup.differences.length > 0 && setup.differences.every((difference) => asked.includes(difference.key))
  /** The request wins: the setting goes back to following it. */
  function follow(difference: Difference) {
    if (difference.setting === 'length') setChosen({ length: { seconds: '', custom: false, by: 'default' } })
    else if (difference.setting === 'shape') setChosen({ shape: { value: difference.written, by: 'default' } })
    else { forgetMusicChoice(projectId); chooseMusic('', null) }
  }
  function answerDifference(difference: Difference, side: 'written' | 'set') {
    if (side === 'written') follow(difference)
    else setChosen({ kept: { ...chosen.kept, [difference.setting]: difference.key } })
    if (setup.differences.length === 1) setAnswered((value) => value + 1)
  }
  const startAnswered = useEffectEvent(() => { if (asked) { setAsked(null); void start() } })
  useEffect(() => { if (answered) startAnswered() }, [answered])
  // A template chosen on the home page brings its own request once the templates arrive; reading the
  // field then, not when the request went out, keeps words typed in the meantime. Without one, a request
  // left from another template is brought back in line with the template shown.
  const followHomeTemplate = useEffectEvent((from: ProductionSkill[]) => {
    followTemplateBrief(homeChoice?.templateId ?? templateId, from, false)
  })
  const [status, setStatus] = useState<EditAgentStatus | null>(() => { const seen = lastStatus.get(projectId); return seen?.locale === locale ? seen.value : null })
  // Asked once per AI and remembered; the person can untick it any time.
  const [, setConsent] = useConsent(provider.id)
  // A short sample before the whole film, on unless the person chose to go straight through.
  const [view, setView] = useState<'edit' | 'new'>(requestedView?.view ?? 'edit')
  // A button elsewhere (the footage page) can open the film or the new-film form.
  // Followed while rendering, so the asked-for view shows on the very first paint.
  const [askedView, setAskedView] = useState(requestedView?.nonce)
  if (requestedView && askedView !== requestedView.nonce) {
    setAskedView(requestedView.nonce)
    setView(requestedView.view)
  }
  const [told, setTold] = useState<Told | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const footageAway = sourceDisk ? t(`素材磁碟「${sourceDisk}」未連接`, `The footage disk “${sourceDisk}” is not connected`) : null
  useFootageBack(setError, null)
  const [loading, setLoading] = useState(() => status === null)
  const [connectionError, setConnectionError] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)
  const active = Boolean(status?.latest_run && ['queued', 'running'].includes(status.latest_run.state))
  // When the AI finishes while the person is on another tab, tell them.
  const wasActive = useRef(active)
  useEffect(() => {
    if (wasActive.current && !active && status?.latest_run) {
      const done = status.latest_run.state === 'succeeded'
      const waiting = status.production?.waiting?.kind
      if (waiting) notifyDone(waiting === 'sample' ? doneTitles.sample() : doneTitles.question(), t('AI 在等你回答', 'The AI is waiting for your answer'))
      else if (finishingAlone(status, Date.now())) notifyDone(doneTitles.cut(), t('正在做預覽', 'The preview is being made'))
      else notifyDone(done ? doneTitles.film() : doneTitles.stopped(), done ? t('可以看了', 'Ready to watch') : t('打開看看怎麼了', 'Open it to see what happened'))
    }
    wasActive.current = active
  }, [active, status]) // eslint-disable-line react-hooks/exhaustive-deps
  // The server words its status and skills in the page's language; ask again when it changes.
  const lang = useLocale()
  useEffect(() => {
    let disposed = false
    let timer = 0
    const read = () => void getProductionSkills().then((value) => {
      if (disposed) return
      lastSkills = { locale, value }
      setSkills(value)
      followHomeTemplate(value)
    })
      // Without them nothing can be started: asked for until they are there.
      .catch(() => { if (!disposed) timer = window.setTimeout(read, 3000) })
    read()
    return () => { disposed = true; window.clearTimeout(timer) }
  }, [projectId, lang])
  useEffect(() => {
    let disposed = false
    let timer: number | undefined
    const poll = async () => {
      let retry = false
      let slow = false
      try {
        const next = await getEditAgent(projectId)
        if (disposed) return
        lastStatus.set(projectId, { locale, value: next })
        setStatus(next); setConnectionError(false); setTold(null)
        setMusicId((value) => value || (musicSet.current ? '' : next.production ? next.production.intent.music_choice?.asset_id : keptMusicChoice(projectId).musicId) || '')
        retry = Boolean(next.latest_run && (['queued', 'running'].includes(next.latest_run.state)
          || (next.latest_run.state === 'succeeded' && next.latest_run.provider_attempt_id === null)))
          || Boolean(next.production?.local_jobs.some((job) => job.state === 'running'))
          || Boolean(next.production?.preview && ['queued', 'running'].includes(next.production.preview.state))
        // A draft that carries on by itself once usage is back: look now and then so the page follows it.
        // And a version made from another window is there without being asked for.
        if (!retry) slow = true
        // Once the preview of a held-back draft is made, Clipen measures it and may pass it, a while after it plays.
        if (!retry && (settlesSoon(next, Date.now()) || ['making', 'checking'].includes(finishingAlone(next, Date.now()) ?? ''))) retry = true
      } catch (caught) {
        if (disposed) return
        setConnectionError(true); setTold(troubleOf(caught)); retry = true
      } finally {
        if (!disposed) {
          setLoading(false)
          if (retry || slow) timer = window.setTimeout(() => void poll(), retry ? 3000 : 15000)
        }
      }
    }
    void poll()
    return () => { disposed = true; window.clearTimeout(timer) }
  }, [projectId, refreshKey, lang])

  // Pressed while the footage is still looked into: nobody has to come back and press again.
  const [waitsForCheck, setWaitsForCheck] = useState(false)
  function waitForCheck(waits: boolean) { setWaitsForCheck(waits); onWaitsForCheck?.(waits) }
  const startChecked = useEffectEvent(() => { 
    if (!waitsForCheck) return
    if (!checkedWell) { waitForCheck(false); return }
    setWaitsForCheck(false)
    void start().then((begun) => onWaitsForCheck?.(false, !begun))
  })
  const isChecking = Boolean(checking)
  useEffect(() => { if (!isChecking) startChecked() }, [isChecking])

  async function start(): Promise<boolean> {
    if (busy || loading || connectionError || active || !sourceReady || !intent.trim() || !durationValid) return false
    if (!aiReady) { setSigning(true); return false }
    if (setup.differences.length) { setAsked(setup.differences.map((difference) => difference.key)); return false }
    if (checking) { askToNotify(); setError(null); waitForCheck(true); return false }
    askToNotify()
    setBusy(true); setError(null)
    // Pressing the button is the agreement to spend the plan's usage; it is said on the button itself.
    setConsent(true)
    const before = mainWindow(quota)
    try {
      const started = await startProduction(csrf, projectId, skillId, intent, visualStyleId, fontStyleId, autoDuration ? undefined : targetDuration, setup.music.none ? undefined : musicId || undefined, templateId || undefined, aspect, chosenSkills, {
        ...(setup.captions.value !== 'free' ? { captions: setup.captions.value } : {}), ...(chosen.spoken && setup.captions.value !== 'none' ? { caption_language: 'spoken' as const } : {}), ...(setup.music.none ? { no_music: true } : {}),
        ...(setup.overruled.length ? { brief_overruled: setup.overruled } : {}),
      })
      markRunStart(started.run_id, before)
      forgetTemplateChoice(projectId)
      forgetMusicChoice(projectId)
      forgetSetup(projectId)
      musicSet.current = false
      const next = await getEditAgent(projectId)
      const there = () => { setStatus(next); setView('edit') }
      if (away) there(); else turnPage('next', there)
      return true
    } catch (caught) {
      // Clipen answered and said why: show that, and leave the button for another try. Only a request
      // that got no readable answer leaves it unknown whether the run started.
      const answered = caught instanceof ApiError && caught.code !== 'response_invalid'
      if (!answered) setConnectionError(true)
      setError(answered ? caught.message : t('正在確認有沒有開始…', 'Checking whether it started…'))
      return false
    } finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  async function resume() {
    if (!status?.latest_run || busy || active) return
    setBusy(true); setError(null)
    try {
      // The AI in use now is the one the button named, whether it was at this film or another was.
      await resumeProduction(csrf, projectId, status.latest_run.run_id, provider.id)
      if (status.latest_run.provider !== provider.id && !status.production?.only_to_be_made) markHandedOver(status.latest_run.run_id, mainWindow(quota))
      setStatus(await getEditAgent(projectId)); setView('edit')
    } catch (caught) { setError(caught instanceof Error ? caught.message : t('無法接續製作。', 'Could not continue the production.')) }
    finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  async function answer(value: PersonAnswer) {
    if (!status?.latest_run || busy || active) return
    askToNotify()
    setBusy(true); setError(null)
    try {
      await answerProduction(csrf, projectId, status.latest_run.run_id, value)
      setStatus(await getEditAgent(projectId)); setView('edit')
    } catch (caught) { setError(caught instanceof Error ? caught.message : t('無法送出你的回覆，請再試一次。', 'Your answer could not be sent. Try again.')) }
    finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  async function autoResume(enabled: boolean) {
    if (!status?.latest_run || busy) return
    setBusy(true); setError(null)
    try {
      const plan = await setAutoResume(csrf, projectId, status.latest_run.run_id, enabled)
      setStatus((current) => current ? { ...current, auto_resume: plan } : current)
    } catch (caught) { setError(caught instanceof Error ? caught.message : t('無法變更自動繼續。', 'Could not change auto-continue.')) }
    finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  /** Stops an AI that gives no sign any more and has it go on from what it had done: asked for by the person, never by itself. */
  async function restart() {
    const runId = status?.latest_run?.run_id
    if (!runId || busy) return
    setBusy(true); setError(null)
    try {
      await cancelEditAgent(csrf, projectId, runId)
      // Its program needs a moment to be gone.
      for (let left = 40; ; left -= 1) {
        try { await resumeProduction(csrf, projectId, runId); break } catch (caught) {
          if (!(caught instanceof ApiError) || caught.code !== 'edit_agent_busy' || left <= 0) throw caught
          await new Promise((done) => window.setTimeout(done, 500))
        }
      }
      setStatus(await getEditAgent(projectId))
    } catch (caught) { setError(caught instanceof Error ? caught.message : t('沒成功，影片還在。請再按一次「接著改」。', 'That did not work; the film is kept. Press “Go on” again.')) }
    finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  async function cancel() {
    if (!status?.latest_run || busy) return
    setBusy(true); setError(null)
    try {
      await cancelEditAgent(csrf, projectId, status.latest_run.run_id)
      setStatus(await getEditAgent(projectId))
    } catch (caught) { setError(caught instanceof Error ? caught.message : t('無法取消製作。', 'Could not stop the production.')) }
    finally { setBusy(false); setRefreshKey((value) => value + 1) }
  }

  const production = status?.production
  const run = production ? status?.latest_run : null
  const timeline = production?.draft.timeline
  const doing = useDoing(projectId, run?.run_id, active && view === 'edit' && Boolean(run))
  // A draft the delivery checks held back opens review with the fix already written.
  const alone = status ? finishingAlone(status, Date.now()) : null
  const blockedRequest = run?.state === 'failed' && run.error_code === 'delivery_blocked' && production && !alone ? deliveryRequest(production.validation, production.draft.timeline.frame_rate) : null
  // On the edit page a draft the checks held back is a small status in the review bar, not a banner over the
  // film: what failed and the way to make it again open from it, and the request above still fills the box.
  const blockedDraft = run?.state === 'failed' && run.error_code === 'delivery_blocked' && !alone && Boolean(timeline && timeline.duration_frames > 0)
  const remake = () => {
    setView('new')
    window.requestAnimationFrame(() => document.getElementById('production-intent')?.focus())
  }
  const delivery = blockedDraft && production ? {
    title: productionProblem('delivery_blocked').title,
    issues: deliveryIssues(production.validation, production.draft.timeline.frame_rate),
  } : null
  // The film page and the review page before its first cut share one frame, so the status bar stays put between them.
  const waiting = production?.waiting ?? null
  const pendingReview = Boolean(production) && !waiting && view === 'edit' && (!run || !timeline || timeline.duration_frames <= 0)
  const begun = Boolean(production)
  useEffect(() => { if (!loading) onShown?.(begun ? view : 'new', begun) }, [view, begun, loading]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    document.documentElement.classList.toggle('is-pending-review', pendingReview)
    return () => document.documentElement.classList.remove('is-pending-review')
  }, [pendingReview])

  function reuseSettings(keepTyped = false) {
    if (!production) return
    const style = production.skill.selected_visual_style_id ?? 'open'
    // A film made from a gallery template records the template's own Skill; pick the gallery card for it, so the
    // name shown and the ticked card always agree.
    const gallery = skills.find((s) => s.templates?.length)
    const card = gallery?.templates?.find((item) => item.skill?.skill_id === production.skill.skill_id)
    const owner = card ? gallery : skills.find((s) => s.skill_id === production.skill.skill_id) ?? skills.find((s) => s.visual_styles?.some((v) => v.visual_style_id === style))
    if (!owner) { setError(t('這個樣板不能用了，請換一個', 'This template can no longer be used; choose another')); return }
    setSkillId(owner.skill_id); setVisualStyleId(card ? card.visual_style_id : style)
    setTemplateId(card?.template_id ?? '')
    setFontStyleId(card ? card.font_style_id : production.skill.selected_font_style_id ?? 'default')
    const film = chosenFromFilm(production.intent, readRequest(production.intent.brief, given), LENGTH_CHOICES)
    // What the person had chosen for the next film before leaving stands over the film's own settings.
    const kept = keepTyped ? keptMusicChoice(projectId) : {}
    if (!keepTyped) { forgetSetup(projectId); forgetMusicChoice(projectId) }
    setChosenNow(keepTyped ? withStored(film, storedSetup(projectId)) : film)
    setNoMusic(kept.none ?? (kept.way ? false : film.music.touched && !production.intent.music_choice?.asset_id ? film.music.none : null))
    // Opening the form keeps words already typed there; the button brings the film's own request back too.
    if (keepTyped && typedBrief && intent.trim() !== production.intent.brief.trim()) { setReplaced(null) }
    else setIntent(production.intent.brief)
    setMusicId(kept.none ? '' : production.intent.music_choice?.asset_id ?? '')
  }
  // The new-film form starts from the film already made: its template, shape, length, music and request.
  // Done once while rendering, as soon as the templates and the film have loaded.
  const [settled, setSettled] = useState(false)
  if (!settled && skills.length && !loading) {
    setSettled(true)
    if (production && !homeChoice) reuseSettings(true)
  }

  // What the start step says before anything is spent: the template, the length it will aim for and a rough cost.
  const gallery = skills.find((skill) => skill.templates?.length)
  const chosenTemplate = templateId
    ? gallery?.templates?.find((item) => item.template_id === templateId)
    : gallery?.templates?.find((item) => item.skill?.skill_id === skillId)
  // A template suggests a shape only through the shapes its own Skill is made for: food reviews list every shape,
  // so 9:16 gets no hint; a template made for 16:9 alone suggests 16:9 when another shape is chosen.
  // A template whose Skill lists no shapes speaks only through a default that differs from the usual 16:9 (a vertical reel).
  const declared = Object.keys(chosenTemplate?.skill?.duration_seconds ?? {}) as AspectRatio[]
  const madeFor: AspectRatio[] = declared.length ? declared : chosenTemplate?.aspect_ratio && chosenTemplate.aspect_ratio !== '16:9' ? [chosenTemplate.aspect_ratio] : []
  const suggestedAspect = madeFor.length && !madeFor.includes(aspect)
    ? (chosenTemplate?.aspect_ratio && madeFor.includes(chosenTemplate.aspect_ratio) ? chosenTemplate.aspect_ratio : madeFor[0]) : undefined
  const autoRange = autoLength(skills, skillId, templateId, aspect)
  const quotaWindow = mainWindow(quota)
  const effort = account?.selected_effort ?? account?.model?.effort
  const costs = expectedText(expected(status?.rounds, account, false, quotaWindow))
  const first = firstToRunOut(account), left = first ? Math.max(0, Math.round(100 - first.used_percent)) : null

  // Every player and every empty frame here takes the shape chosen for this film, from its first moment.
  const chosenShape = production?.intent.aspect_ratio ? SHAPE_SIZES[production.intent.aspect_ratio] : undefined
  const canvas = timeline?.canvas && timeline.canvas.width > 0 && timeline.canvas.height > 0 ? timeline.canvas
    : chosenShape ? { width: chosenShape[0], height: chosenShape[1] } : undefined
  const shape = canvas ? { ['--film-aspect']: `${canvas.width} / ${canvas.height}`, ['--film-ratio']: canvas.width / canvas.height } as CSSProperties : undefined
  // Upright and square films are limited by screen height, so review puts them beside the timeline, not above it.
  const upright = canvas ? canvas.width <= canvas.height : false
  const workspace = useRef<HTMLElement>(null), pendingPage = useRef<HTMLElement>(null)
  // Cut off from Clipen nobody knows whether it still works: the light goes out until it is heard of again.
  useTempo(workspace, production?.progress, active && !connectionError)
  return <section ref={workspace} className="production-workspace" style={shape} data-upright={upright || undefined} aria-labelledby="production-heading" onPlayCapture={(event) => {
    // A shot shown over the film plays along with it.
    if ((event.target as HTMLElement).classList.contains('rv-piece')) return
    event.currentTarget.querySelectorAll('video').forEach((video) => { if (video !== event.target) video.pause() })
  }}>
    <h2 id="production-heading" className="sr-only">{t('剪輯', 'Edit')}</h2>
    {error && <p className="inline-message error" role="alert">{error}</p>}
    {loading && (
      <div className="skeleton-panel" role="status" aria-label={t('讀取中…', 'Loading…')}>
        <div className="skeleton-stack">
          <span className="skeleton-bar is-title" />
          <span className="skeleton-bar is-sub" />
        </div>
        <div className="skeleton-frame" />
        <p className="skeleton-caption">{t('讀取中…', 'Loading…')}</p>
      </div>
    )}
    {connectionError && <Trouble told={told ?? troubleOf(null)} onAgain={() => setRefreshKey((value) => value + 1)} />}
    {/* The bar is for work in progress and for problems. */}
    {waiting && view === 'edit' && <WaitingCard key={run?.completed_at ?? ''} waiting={waiting} message={production?.progress?.ai_message} busy={busy} onAnswer={(value) => void answer(value)} />}
    {status?.production && !connectionError && !waiting && !(view === 'edit' && delivery) && ((view === 'edit' && (!timeline || timeline.duration_frames <= 0)) || needsTheBar(run?.state, status.production.only_to_be_made || Boolean(status.production.left_of_a_change))) && <ProductionStatusPanel status={status} busy={busy} csrf={csrf} footageThere={sourceReady}
      onResume={() => void resume()} onCancel={() => void cancel()} onRestart={() => void restart()} doing={doing} onAutoResume={(enabled) => void autoResume(enabled)}
      onEdit={remake} />}
    {pendingReview && <section ref={pendingPage} className="rv-pending" aria-labelledby="rv-pending-title">
      {active && !connectionError && <WaitingCursors studio={pendingPage} doing={doing} provider={run?.provider} />}
      <div className="rv-pending-message">
        <h3 id="rv-pending-title">{active ? t('還沒剪好', 'Not cut yet') : t('還沒剪', 'Nothing cut yet')}</h3>
        {active && run
          ? <WaitingFootage key={run.run_id} projectId={projectId} runId={run.run_id} progress={production?.progress}
            fallback={null} />
          : null}
        {!active && !status?.production && <button type="button" className="button secondary" onClick={() => { setView('new') }}>{t('重剪一次', 'Cut it again')}</button>}
      </div>
      {/* Where the timeline will be: what the AI has done so far, or the shape the page is about to take. */}
      {active ? <div className="rv-pending-timeline"><WorkDone progress={production?.progress} /></div> : <div className="rv-pending-timeline" aria-hidden="true">
        <span className="rv-pending-ruler" />
        {[[0, 18, 34, 22, 26], [6, 30, 20, 30], [14, 44, 28], [0, 92]].map((track, row) => <span className="rv-pending-track" key={row}>
          {track.map((width, index) => index === 0 ? <i key={index} className="is-gap" style={{ flexBasis: `${width}%` }} /> : <i key={index} style={{ flexBasis: `${width}%` }} />)}
        </span>)}
      </div>}
    </section>}
    {production && run && !waiting && timeline && timeline.duration_frames > 0 && <div hidden={view !== 'edit'}><ProductionWorkbench key={run.run_id} projectName={projectName} sourceFolderName={sourceFolderName} footageAway={footageAway} visible={view === 'edit'} aiProgress={active ? production.progress ?? null : null} doing={doing} halfDone={production.left_of_a_change ?? 0} previous={status?.result && status.result.run_id !== status.latest_run?.run_id ? status.result : null} toolSlot={toolSlot} rounds={status?.rounds} onAddFootage={onAddFootage} runProvider={run.provider} runState={run.state} runCompletedAt={run.completed_at} providerAttemptId={run.provider_attempt_id} projectId={projectId} csrf={csrf} runId={run.run_id} revisionId={production.draft.revision_id} previews={[production.preview, production.draft_preview, production.finished_preview, production.last_successful_preview, production.film]} editingSkills={production.skill.editing_skills ?? []} skills={skills} aiReview={production.ai_review ?? null} suggestion={blockedRequest} delivery={delivery} onRemake={delivery ? remake : undefined} onNewProject={onNewProject} jumpTo={requestedView?.view === 'edit' && requestedView.seekSeconds !== undefined ? { seconds: requestedView.seekSeconds, nonce: requestedView.nonce, versionId: requestedView.seekVersionId } : null} active={active} onChanged={() => setRefreshKey((value) => value + 1)} musicId={musicId} onMusicChange={setMusicId} /></div>}
    {!loading && <div className="setup" hidden={Boolean(production) && view !== 'new'}>
      <div className="setup-page">
        <div className="ask-box">
          <textarea id="production-intent" aria-label={t('想剪成什麼樣子？', 'What film do you want?')} placeholder={t('補充節奏或風格（例：日系雜誌、輕鬆快節奏）', 'Add pacing or mood (e.g. calm vlog, snappy highlights)')} value={active && production ? production.intent.brief : intent} maxLength={8000} rows={4} disabled={busy} readOnly={active} onChange={(event) => { setIntent(event.target.value); setReplaced(null) }} />
          <div className="ask-foot"><ModelButton disabled={active} /><EffortButton disabled={active} /><span className="ask-gap" />
            {!active && <PromptHistory projectId={projectId} csrf={csrf} kind="production" text={intent} onUse={setIntent} disabled={busy} />}</div>
        </div>
        {!active && <div className="setup-says">
          {replaced && <p><button type="button" className="link-button" onClick={() => { setIntent(replaced.previous); setReplaced(null) }}>{t('換回我寫的', 'Put my words back')}</button></p>}
          <RequestSays settled={setup} reading={reading} disabled={busy} onFollow={follow} />
          {!sourceReady && <p role="status">{sourceDisk ? t(`素材磁碟「${sourceDisk}」未連接。作品已保留，連接後自動恢復。`, `The footage disk “${sourceDisk}” is not connected. Your work is kept; it resumes automatically once connected.`)
            : sourceIs === 'offline' ? t(`找不到素材資料夾「${sourceFolderName}」。還原位置後自動恢復。`, `The footage folder “${sourceFolderName}” cannot be found. This resumes automatically once its location is restored.`) : t('讀不到素材資料夾', 'The footage folder cannot be read')}</p>}
        </div>}
        {active && production ? <div className="set-rows" aria-label={t('這支片的設定', "This film's settings")}>
          <Row label={t('比例', 'Shape')}>{production.intent.aspect_ratio ?? '16:9'}</Row>
          <Row label={t('片長', 'Length')}>{production.intent.target_duration_seconds ? lengthText(production.intent.target_duration_seconds) : t('自動', 'Auto')}</Row>
          <Row label={t('樣板', 'Template')}>{production.skill.name === '不使用樣板' ? t('不用', 'None') : production.skill.name}</Row>
          <Row label={t('配樂', 'Music')}>{production.intent.music_choice?.mode === 'none' ? t('不放', 'None') : production.intent.music_choice?.name ?? t('讓 AI 自己挑', 'Let the AI choose')}</Row>
          {production.intent.captions && <Row label={t('講話字幕', 'Captions')}>{captionsText(production.intent.captions)}</Row>}
        </div> : <div className="set-rows">
          <ShapeRow value={aspect} written={setup.shape.written} disabled={busy} suggested={suggestedAspect !== aspect ? suggestedAspect : undefined}
            onChange={(value) => setChosen({ shape: { value, by: 'hand' } })} onSuggested={() => { if (suggestedAspect) setChosen({ shape: { value: suggestedAspect, by: reading.shape ? 'hand' : 'default' } }) }} />
          <LengthRow seconds={targetSeconds} custom={customLength} valid={durationValid} written={setup.length.written} disabled={busy} auto={autoRange} onChange={chooseLength} />
          <Row label={t('樣板', 'Template')}>{chosenTemplate?.verified === false && <span className="template-experimental">{t('實驗中', 'Experimental')}</span>}{skills.length > 0 && <SkillPicker skills={skills} skillId={skillId} templateId={templateId} disabled={busy} csrf={csrf} onSkills={setSkills} onChoose={(choice) => {
            setSkillId(choice.skillId); setTemplateId(choice.templateId); setVisualStyleId(choice.visualStyleId); setFontStyleId(choice.fontStyleId)
            const shape = shapeAfterTemplateChange(chosen.shape, choice.aspectRatio)
            // A style learnt from a film brings that film's length; one the person set by hand stays.
            const seconds = choice.defaultDurationSeconds
            const length: Chosen['length'] = seconds && chosen.length.by !== 'hand' ? { seconds: String(seconds), custom: !LENGTH_CHOICES.includes(seconds), by: 'default' } : chosen.length
            setChosen({ shape, length })
            followTemplateBrief(isLearntStyle(choice.skillId) ? choice.skillId : choice.templateId, choice.skills ?? skills)
          }} />}</Row>
          <WindowRow label={t('配樂', 'Music')} written={setup.music.written} disabled={busy} value={setup.music.none ? t('不放', 'None') : musicLabel || t('讓 AI 自己挑', 'Let the AI choose')}>
            <ProductionMusicPicker projectId={projectId} csrf={csrf} checked={checked} value={musicId} onChange={(next) => chooseMusic(next, next ? null : noMusic)} disabled={busy} onInUse={setMusicLabel}
              none={{ chosen: setup.music.none, onChoose: (none) => { setNoMusic(none); keepMusicChoice(projectId, { none }) } }} suggested={chosenTemplate?.music_direction} seconds={autoDuration || !durationValid ? undefined : targetDuration} />
          </WindowRow>
          <CaptionsRow settled={setup.captions} spoken={Boolean(chosen.spoken)} disabled={busy} onChange={(captions) => setChosen({ captions })} onSpoken={(spoken) => setChosen({ spoken })} />
          <BrandRow projectId={projectId} csrf={csrf} disabled={busy} />
          <details className="set-more"><summary>{t('更多設定', 'More')}<StudioIcon name="chevron" size={14} /></summary><div className="set-more-body">
            {skillChoices.length > 0 && <div><h4>{t('你的剪輯 Skill', 'Your editing Skills')}{chosenSkills.length > 0 && ` ${chosenSkills.length}`}</h4><EditingSkills skills={skillChoices} value={chosenSkills} disabled={busy} onChange={setChosenSkills} /></div>}
            <PowerNotice csrf={csrf} />
            {!production && status?.result && status.result.run_id !== status.latest_run?.run_id && <div><h4>{t('上一次完成的版本', 'The last finished version')}</h4>
              {status.result.preview_url && <video controls preload="metadata" src={status.result.preview_url} aria-label={t('上一次完成的版本', 'The last finished version')} />}
              {status.result.export_url && <a className="button ghost icon-btn" href={status.result.export_url} download data-tip={t('下載可編輯時間軸', 'Download editable timeline')} aria-label={t('下載可編輯時間軸', 'Download editable timeline')}><StudioIcon name="download" size={16} /></a>}</div>}
          </div></details>
        </div>}
        {active ? <div className="setup-foot"><span role="status">{t('剪片中，不能改', 'The AI is at work; nothing can be changed')}</span></div>
          : asking ? <SettingQuestions differences={setup.differences} disabled={busy} onAnswer={answerDifference} onBack={() => setAsked(null)} />
            : <div className="setup-foot">
              {production && <button type="button" className="pop-button ai-chip is-plain" disabled={busy} onClick={() => reuseSettings()}>{t('用這支片的設定', "Use this film's settings")}</button>}
              {production && <span className="setup-stays">{t('現在這支會留著', 'The film there is now stays')}</span>}
              {usedUp ? <span className="is-long">{t(`額度${usedUp}`, usedUp)}</span> : thinksLong(effort) ? <span className="is-long">{t(`強度${effortName(effort!)}，${longText()}`, `${effortName(effort!)}: ${longText()}`)}</span> : (costs || left !== null) && <span>{[costs, left !== null && t(`剩 ${left}%`, `${left}% left`)].filter(Boolean).join(' · ')}</span>}
              {waitsForCheck && checking ? <><span role="status">{t('素材檢查完成後自動開始', 'Starts by itself once the footage is checked')} {checking.done.toLocaleString()}{checking.of !== null && ` / ${checking.of.toLocaleString()}`}</span>
                <button type="button" className="button secondary" onClick={() => waitForCheck(false)}>{t('取消', 'Cancel')}</button></>
              : <button className={`button ${usedUp || !aiReady ? 'secondary' : 'primary'}`} disabled={busy || loading || connectionError || !sourceReady || !intent.trim() || !durationValid || skills.length === 0} onClick={() => void start()}>{busy ? t('啟動中…', 'Starting…') : usedUp ? t('還是開始', 'Start anyway') : t('開始製作', 'Start')}</button>}
            </div>}
        <SignInWindow open={signing} onClose={() => setSigning(false)} />
      </div>
    </div>}
  </section>
}
