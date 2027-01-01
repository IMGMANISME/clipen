import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { t } from './i18n'
import { useProvider } from './providerContext'
import { addReferenceFilm, askingText, atWork, clock, FILM_TYPES, getReferenceFilm, getReferenceFilms, removeReferenceFilm, reworded, saveLearntStyle, shortName, studyCard, tellReferenceFilm, tidied } from './referenceFilmData'
import type { Follow, LearntStyle, ReferenceFilm, StyleSource, StyleTopic } from './referenceFilmData'
import { StudioIcon } from './StudioIcon'
import { saidOf, TemplateCard } from './TemplateCard'
import type { TemplateLook } from './TemplateCard'
import { IconButton } from './Tip'
import './referenceFilms.css'

const TOPICS: Record<StyleTopic, () => string> = {
  opening: () => t('開場', 'Opening'), order: () => t('段落和順序', 'Order'), shots: () => t('鏡頭長短', 'Shot lengths'), joins: () => t('怎麼接', 'Joins'),
  camera: () => t('鏡頭多穩', 'Camera'), framing: () => t('構圖和留白', 'Framing'), words: () => t('字', 'Words'), sound: () => t('聲音和音樂', 'Sound'),
  colour: () => t('顏色', 'Colour'), ending: () => t('收尾', 'Ending'), other: () => t('其他', 'Other'),
}
const SOURCES: Record<StyleSource, () => string> = { measured: () => t('量到', 'Measured'), seen: () => t('看到', 'Seen'), guess: () => t('猜的', 'A guess'), person: () => t('你寫的', 'Yours') }

/** Learning how a finished film was cut: hand one over, watch it being read, put the result right, keep it as a template. It fills the
    templates' own window, with that window's head: the way back stands before the title. */
export function ReferenceFilms({ csrf, titleId, onSaved, onBack, onClose }: { csrf: string; titleId: string; onSaved: (skillId: string) => void; onBack: () => void; onClose: () => void }) {
  const [films, setFilms] = useState<ReferenceFilm[] | null>(null)
  const [openId, setOpenId] = useState<string | null>(null)
  const [problem, setProblem] = useState('')
  const keep = useCallback((film: ReferenceFilm) => setFilms((list) => [film, ...(list ?? []).filter((item) => item.study_id !== film.study_id)]
    .sort((a, b) => b.created_at.localeCompare(a.created_at))), [])
  useEffect(() => {
    let gone = false
    getReferenceFilms().then((list) => {
      if (gone) return
      setFilms(list)
      // Coming back while one is being read, or before the result was looked at, opens that one.
      setOpenId((now) => now ?? list.find((film) => atWork(film) || (film.state === 'ready' && !film.in_library))?.study_id ?? null)
    }).catch((error) => { if (!gone) { setProblem(saidOf(error)); setFilms([]) } })
    return () => { gone = true }
  }, [])
  const open = films?.find((film) => film.study_id === openId) ?? null
  const working = atWork(open)
  useEffect(() => {
    if (!working || !openId) return
    const timer = window.setInterval(() => { getReferenceFilm(openId).then(keep).catch(() => undefined) }, 1000)
    return () => window.clearInterval(timer)
  }, [working, openId, keep])

  async function act(work: () => Promise<void>) {
    setProblem('')
    try { await work() } catch (error) { setProblem(saidOf(error)) }
  }
  const forget = (film: ReferenceFilm) => act(async () => {
    await removeReferenceFilm(csrf, film.study_id)
    setFilms((list) => (list ?? []).filter((item) => item.study_id !== film.study_id)); setOpenId(null)
  })

  const back = open ? t('回上一頁', 'Back') : t('回到樣板', 'Back to templates')
  return <>
    <div className="skill-picker-modal-head reference-films-head">
      <IconButton tone="ghost" icon="arrow-left" label={back} onClick={() => open ? setOpenId(null) : onBack()} />
      <h3 id={titleId}>{t('從成片學風格', 'Learn a style from a film')}</h3>
      <button type="button" className="button secondary" onClick={onClose}>{t('關閉', 'Close')}</button>
    </div>
    <div className="skill-picker-modal-body"><section className="reference-films" aria-labelledby={titleId}>
      {problem && <p className="reference-films-problem" role="alert">{problem}</p>}
      {!films ? <p className="reference-films-note">{t('讀取中…', 'Loading…')}</p>
        : open?.state === 'ready' && open.learned ? <Learnt key={open.study_id} film={open} csrf={csrf} onSaved={(film) => { keep(film); onSaved(film.skill_id) }} onProblem={setProblem} onForget={() => void forget(open)} />
        : open ? <Reading film={open} onStop={() => void act(async () => keep(await tellReferenceFilm(csrf, open.study_id, 'cancel')))}
          onRetry={() => void act(async () => keep(await tellReferenceFilm(csrf, open.study_id, 'retry')))} onForget={() => void forget(open)} />
        : <>
          <HandOver csrf={csrf} onProblem={setProblem} onAdded={(film) => { keep(film); setOpenId(film.study_id) }} />
          {films.length > 0 && <div className="reference-films-earlier"><h5>{t('學過的片', 'Films learnt from')}</h5><ul>{films.map((film) => <li key={film.study_id}>
            <button type="button" title={film.filename} onClick={() => setOpenId(film.study_id)}><Face film={film} name={film.learned?.name ?? shortName(film.filename)}
              says={film.in_library ? t('已存成樣板', 'Saved as a template') : film.learned ? t('還沒存', 'Not saved yet') : atWork(film) ? t('正在學', 'Being read') : t('沒學完', 'Not finished')} /></button></li>)}</ul></div>}
        </>}
    </section></div>
  </>
}

/** A film as one knows it again: a picture of it, and its name. */
function Face({ film, name, says }: { film: ReferenceFilm; name: string; says?: string }) {
  return <span className="film-face"><span className="film-face-picture" aria-hidden="true">{film.picture ? <img src={`${studyCard(film.study_id)}/pictures/${film.picture}`} alt="" draggable={false} /> : <StudioIcon name="film" size={20} />}</span>
    <span className="film-face-says"><strong>{name}</strong>{says && <small>{says}</small>}</span></span>
}

function HandOver({ csrf, onAdded, onProblem }: { csrf: string; onAdded: (film: ReferenceFilm) => void; onProblem: (text: string) => void }) {
  const id = useId()
  const { name: ai } = useProvider()
  const picker = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [wish, setWish] = useState('')
  const [over, setOver] = useState(false)
  const [sending, setSending] = useState(false)
  async function begin() {
    if (!file || sending) return
    onProblem(''); setSending(true)
    try { onAdded(await addReferenceFilm(csrf, file, wish.trim())) } catch (error) { onProblem(saidOf(error)); setSending(false) }
  }
  return <div className="reference-films-new">
    <div className={`reference-films-drop ${over ? 'is-over' : ''} ${file ? 'has-film' : ''}`} onDragOver={(event) => { event.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
      onDrop={(event) => { event.preventDefault(); setOver(false); const dropped = event.dataTransfer.files[0]; if (dropped) setFile(dropped) }}>
      <input ref={picker} type="file" hidden accept={FILM_TYPES} onChange={(event) => { const picked = event.target.files?.[0]; event.target.value = ''; if (picked) setFile(picked) }} />
      {file ? <span className="film-face" title={file.name}><FirstLook key={`${file.name}${file.size}${file.lastModified}`} file={file} />
        <span className="film-face-says"><strong>{shortName(file.name)}</strong><small>{(file.size / 1024 / 1024).toFixed(file.size < 10485760 ? 1 : 0)} MB</small></span></span>
        : <p>{t('把影片拖到這裡', 'Drop a film here')}</p>}
      <button type="button" className="button secondary" disabled={sending} onClick={() => picker.current?.click()}>{file ? t('換一支', 'Choose another') : t('選影片檔', 'Choose a video file')}</button>
      {!file && <small>{t('3 秒到 15 分鐘', '3 seconds to 15 minutes')}</small>}
    </div>
    <label htmlFor={`${id}-wish`}>{t('最想學哪裡（可不填）', 'What to learn most (optional)')}</label>
    <input id={`${id}-wish`} type="text" maxLength={300} value={wish} disabled={sending} placeholder={t('例如：字卡跳出來的時機', 'For example: when the titles pop up')} onChange={(event) => setWish(event.target.value)} />
    <div className="reference-films-go"><button type="button" className="button primary" disabled={!file || sending} onClick={() => void begin()}>{sending ? t('放入中…', 'Adding…') : t('開始學', 'Start')}</button>
      <small>{t(`會把幾張截圖傳給 ${ai}，用一點額度`, `Sends a few sheets of stills to ${ai}; uses a little quota`)}</small></div>
  </div>
}

/** The film before Clipen has it, where this window can play its kind. */
function FirstLook({ file }: { file: File }) {
  const [src, setSrc] = useState('')
  useEffect(() => {
    const url = URL.createObjectURL(file)
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSrc(url)
    return () => URL.revokeObjectURL(url)
  }, [file])
  const [unseen, setUnseen] = useState(false)
  return <span className="film-face-picture" aria-hidden="true">{src && !unseen ? <video src={`${src}#t=1`} muted playsInline preload="metadata" onError={() => setUnseen(true)} /> : <StudioIcon name="film" size={20} />}</span>
}

function Reading({ film, onStop, onRetry, onForget }: { film: ReferenceFilm; onStop: () => void; onRetry: () => void; onForget: () => void }) {
  const { name: ai } = useProvider()
  const failed = film.state === 'failed', at = film.state === 'asking' || (failed && film.numbers) ? 1 : 0
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (failed) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [failed])
  const percent = Math.round(film.progress * 100), spent = film.since ? Math.max(0, (now - Date.parse(film.since)) / 1000) : null
  const says = film.state === 'asking' && spent !== null ? askingText(film, ai, spent, now, t) : null
  return <div className="reference-films-reading">
    <Face film={film} name={shortName(film.filename)} />
    <ol className="reference-films-steps">{[t('量剪法', 'Read the cutting'), t(`${ai} 寫風格`, `${ai} writes the style`), t('你看過再存', 'You check and save it')].map((step, n) => {
      const state = n < at ? 'is-done' : n > at ? '' : film.stopped && failed ? 'is-stopped' : failed ? 'is-failed' : 'is-now'
      return <li key={step} className={state} aria-current={state === 'is-now' ? 'step' : undefined}><i aria-hidden="true">{n < at ? <StudioIcon name="check" size={14} /> : state === 'is-failed' ? '!' : n + 1}</i>
        <span>{step}</span>{state === 'is-now' && <><small>{n === 0 ? `${percent}%` : spent !== null && clock(spent)}</small>
          <b className={n === 0 ? 'reference-films-bar' : 'reference-films-bar is-moving'} aria-hidden="true"><b style={n === 0 ? { width: `${percent}%` } : undefined} /></b>{n === 1 && says && <small className="reference-films-says" role="status">{says}</small>}</>}</li>
    })}</ol>
    {failed && (film.stopped ? <p className="reference-films-note" role="status">{t('已停止', 'Stopped')}</p> : <p className="reference-films-problem" role="alert">{film.error}</p>)}
    <div className="reference-films-go">{!failed ? <button type="button" className="button secondary" onClick={onStop}><StudioIcon name="stop" size={16} />{t('停止', 'Stop')}</button>
      : <>{film.can_retry && <button type="button" className="button primary" onClick={onRetry}>{t('再試一次', 'Try again')}</button>}<Forget onForget={onForget} /></>}</div>
    {film.numbers && <Numbers lines={film.numbers} />}
  </div>
}

/** Taken away on the second press: what was learnt from it goes with it. */
function Forget({ onForget }: { onForget: () => void }) {
  const [asked, setAsked] = useState(false)
  return <button type="button" className={asked ? 'button secondary' : 'button ghost'} onBlur={() => setAsked(false)} onClick={() => asked ? onForget() : setAsked(true)}>{asked ? t('確定刪除', 'Really delete') : t('刪掉這支', 'Remove this film')}</button>
}

function Numbers({ lines }: { lines: string[] }) {
  return <details className="reference-films-numbers"><summary>{t('量到的數字', 'What was measured')}</summary><ul>{lines.map((line) => <li key={line}>{line}</li>)}</ul></details>
}

function Learnt({ film, csrf, onSaved, onProblem, onForget }: { film: ReferenceFilm; csrf: string; onSaved: (film: ReferenceFilm) => void; onProblem: (text: string) => void; onForget: () => void }) {
  const id = useId()
  const [style, setStyle] = useState<LearntStyle>(film.learned as LearntStyle)
  const [follow, setFollow] = useState<Follow>(film.follow)
  const [saving, setSaving] = useState(false)
  const [look, setLook] = useState<TemplateLook | null>(null)
  const ready = tidied(style)
  async function save() {
    onProblem(''); setSaving(true)
    try { onSaved(await saveLearntStyle(csrf, film.study_id, ready, follow, look?.picture ?? null)) } catch (error) { onProblem(saidOf(error)) } finally { setSaving(false) }
  }
  const list = (key: 'must' | 'avoid' | 'drawn' | 'needs' | 'unknown', title: string, hint?: string) => <Lines title={title} hint={hint} lines={style[key]} onChange={(lines) => setStyle({ ...style, [key]: lines })} />
  return <form className="reference-films-learnt" onSubmit={(event) => { event.preventDefault(); void save() }}>
    <div className="reference-films-top">
      <TemplateCard base={studyCard(film.study_id)} csrf={csrf} disabled={saving} untitled look={look && { ...look, title: style.name }}
        onLook={(next) => { setLook(next); if (!look && next.title) setStyle((now) => ({ ...now, name: next.title })) }} />
      <div><label htmlFor={`${id}-name`}>{t('標題', 'Title')}</label>
        <input id={`${id}-name`} type="text" maxLength={64} value={style.name} onChange={(event) => setStyle({ ...style, name: event.target.value })} />
        <label htmlFor={`${id}-summary`}>{t('一句話', 'In one line')}</label>
        <textarea id={`${id}-summary`} rows={3} maxLength={300} value={style.summary} onChange={(event) => setStyle({ ...style, summary: event.target.value })} />
        <small className="reference-films-from" title={film.filename}>{shortName(film.filename, 36)}</small></div>
    </div>
    <fieldset className="reference-films-follow"><legend>{t('要多像', 'How close')}</legend>
      {([['close', t('照它剪', 'Cut it like the film'), t('接近這支', 'Close to this film')],
        ['feel', t('學感覺', 'The feel of it'), t('只學手法', 'Methods only')]] as const).map(([value, label, hint]) => <label key={value} className={follow === value ? 'is-chosen' : ''}>
          <input type="radio" name={`${id}-follow`} checked={follow === value} onChange={() => setFollow(value)} /><strong>{label}</strong><span>{hint}</span></label>)}</fieldset>
    {list('must', t('拿掉就不像的', 'Without these it is not this style'))}
    <section><h5>{t('怎麼剪', 'How it is cut')}</h5><ul className="reference-films-rules">{style.rules.map((rule, index) => <li key={index}>
      <span className="reference-films-topic">{TOPICS[rule.topic]()}</span>
      <div><textarea rows={Math.min(4, Math.ceil(rule.do.length / 34) || 1)} maxLength={400} value={rule.do} aria-label={TOPICS[rule.topic]()} onChange={(event) => setStyle(reworded(style, index, event.target.value))} />
        {rule.why && <small>{rule.why}</small>}</div>
      <span className={`reference-films-source is-${rule.source}`}>{SOURCES[rule.source]()}</span>
      <Remove onClick={() => setStyle({ ...style, rules: style.rules.filter((_, at) => at !== index) })} /></li>)}</ul>
      <button type="button" className="button ghost reference-films-add" onClick={() => setStyle({ ...style, rules: [...style.rules, { topic: 'other', do: '', why: '', source: 'person' }] })}><StudioIcon name="plus" size={16} />{t('加一條', 'Add a line')}</button></section>
    {list('avoid', t('不做的事', 'What it does not do'))}
    {list('drawn', t('後製加的東西', 'Added in the edit'), t('只會加這幾類', 'Only these are added'))}
    {list('needs', t('需要的毛片', 'Footage it needs'))}
    {list('unknown', t('這次學不到的', 'What could not be learnt'))}
    {film.numbers && <Numbers lines={film.numbers} />}
    <div className="reference-films-go"><button type="submit" className="button primary" disabled={saving || !look || !ready.name || !ready.rules.length}>{saving ? t('存檔中…', 'Saving…') : film.in_library ? t('更新樣板並使用', 'Update and use it') : t('存成樣板並使用', 'Save and use it')}</button>
      <Forget onForget={onForget} /></div>
  </form>
}

function Lines({ title, hint, lines, onChange }: { title: string; hint?: string; lines: string[]; onChange: (lines: string[]) => void }) {
  return <section><h5>{title}</h5>{hint && <p className="reference-films-note">{hint}</p>}<ul className="reference-films-lines">{lines.map((line, index) => <li key={index}>
    <input type="text" maxLength={200} value={line} aria-label={title} onChange={(event) => onChange(lines.map((other, at) => at === index ? event.target.value : other))} />
    <Remove onClick={() => onChange(lines.filter((_, at) => at !== index))} /></li>)}</ul>
    <button type="button" className="button ghost reference-films-add" onClick={() => onChange([...lines, ''])}><StudioIcon name="plus" size={16} />{t('加一條', 'Add a line')}</button></section>
}

function Remove({ onClick }: { onClick: () => void }) {
  return <button type="button" className="reference-films-remove" aria-label={t('拿掉這條', 'Take this line out')} onClick={onClick}><span aria-hidden="true">×</span></button>
}
