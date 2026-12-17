import { plural, t } from './i18n'
import { useEffect, useId, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import type { VideoTemplate } from './api'
import { StudioIcon } from './StudioIcon'

// Every category; a sentinel, not a name, so it never meets a template's own category.
const ALL = ''

type ChapterMark = { range: string; at: number; label: () => string }

const DEFAULT_CHAPTERS: ChapterMark[] = [
  { range: '00–02', at: 0, label: () => t('片頭識別', 'Opening') },
  { range: '02–04', at: 2, label: () => t('章節帶入', 'Chapter') },
  { range: '04–06', at: 4, label: () => t('資訊標註', 'Info') },
  { range: '06–08', at: 6, label: () => t('重點反應', 'Reaction') },
]

const SAMPLE_CHAPTERS: Record<string, ChapterMark[]> = {
  'travel-vlog': [
    { range: '00–02', at: 0, label: () => t('出發開場', 'Departure') },
    { range: '02–04', at: 2, label: () => t('地點小標', 'Location tag') },
    { range: '04–06', at: 4, label: () => t('路上對話', 'On the road') },
    { range: '06–08', at: 6, label: () => t('反應亮點', 'Reaction') },
  ],
  'product-unboxing': [
    { range: '00–02', at: 0, label: () => t('外盒開場', 'Box reveal') },
    { range: '02–04', at: 2, label: () => t('內容物開箱', 'Inside the box') },
    { range: '04–06', at: 4, label: () => t('規格標示', 'Specs callout') },
    { range: '06–08', at: 6, label: () => t('第一印象', 'First look') },
  ],
  'travel-highlight': [
    { range: '00–02', at: 0, label: () => t('氛圍定調', 'Mood opener') },
    { range: '02–04', at: 2, label: () => t('風景轉場', 'Scenic cut') },
    { range: '04–06', at: 4, label: () => t('地點細字', 'Minimal place') },
    { range: '06–08', at: 6, label: () => t('節奏高潮', 'Beat climax') },
  ],
  'food-review': [
    { range: '00–02', at: 0, label: () => t('店名開場', 'Shop intro') },
    { range: '02–04', at: 2, label: () => t('餐點價目', 'Menu & price') },
    { range: '04–06', at: 4, label: () => t('第一口特寫', 'First bite') },
    { range: '06–08', at: 6, label: () => t('真實反應', 'Honest verdict') },
  ],
  'daily-vlog': [
    { range: '00–02', at: 0, label: () => t('手寫片頭', 'Handwritten title') },
    { range: '02–04', at: 2, label: () => t('日常片段', 'Daily moment') },
    { range: '04–06', at: 4, label: () => t('聊天字幕', 'Casual talk') },
    { range: '06–08', at: 6, label: () => t('輕鬆收尾', 'Warm wrap') },
  ],
  'product-demo': [
    { range: '00–02', at: 0, label: () => t('功能開場', 'Overview') },
    { range: '02–04', at: 2, label: () => t('步驟標記', 'Step marker') },
    { range: '04–06', at: 4, label: () => t('特寫箭頭', 'Pointer close-up') },
    { range: '06–08', at: 6, label: () => t('完成示範', 'Result') },
  ],
  'product-review': [
    { range: '00–02', at: 0, label: () => t('實測主題', 'Review topic') },
    { range: '02–04', at: 2, label: () => t('優點打勾', 'Pros') },
    { range: '04–06', at: 4, label: () => t('缺點標註', 'Cons') },
    { range: '06–08', at: 6, label: () => t('結論印章', 'Final verdict') },
  ],
  'event-recap': [
    { range: '00–02', at: 0, label: () => t('典禮片頭', 'Event title') },
    { range: '02–04', at: 2, label: () => t('時間地點', 'Date & venue') },
    { range: '04–06', at: 4, label: () => t('人物致詞', 'Key moment') },
    { range: '06–08', at: 6, label: () => t('現場氣氛', 'Atmosphere') },
  ],
  'shorts-highlight': [
    { range: '00–02', at: 0, label: () => t('首秒抓人', '1s hook') },
    { range: '02–04', at: 2, label: () => t('快速帶入', 'Fast setup') },
    { range: '04–06', at: 4, label: () => t('重點跳字', 'Pop captions') },
    { range: '06–08', at: 6, label: () => t('爆點收尾', 'Punchline') },
  ],
  'travel-program': [
    { range: '00–02', at: 0, label: () => t('節目片頭', 'Show intro') },
    { range: '02–04', at: 2, label: () => t('章節帶入', 'Chapter card') },
    { range: '04–06', at: 4, label: () => t('人物資訊', 'Host & info') },
    { range: '06–08', at: 6, label: () => t('現場反應', 'Live reaction') },
  ],
  'travel-vfx-reels': [
    { range: '00–02', at: 0, label: () => t('實景換景', 'Scene wipe') },
    { range: '02–04', at: 2, label: () => t('遮擋地名', 'Occluded title') },
    { range: '04–06', at: 4, label: () => t('去背合成', 'Cutout composite') },
    { range: '06–08', at: 6, label: () => t('速度差高潮', 'Speed ramp') },
  ],
}

/** With onSelect it chooses the template for the next film; with onStart, on the home page, it starts a new project with one. */
/** none: the "no template" choice, shown first so the way back is always on screen. */
type Props = { skillId: string; templates: VideoTemplate[]; selectedId: string; disabled: boolean; onSelect?: (template: VideoTemplate) => void; onStart?: (template: VideoTemplate) => void
  none?: { selected: boolean; onSelect: () => void } }
export function TemplateLibrary({ skillId, templates, selectedId, disabled, onSelect, onStart, none }: Props) {
  const id = useId()
  const [category, setCategory] = useState(ALL)
  const [query, setQuery] = useState('')
  const [sample, setSample] = useState<VideoTemplate | null>(null)
  const [sampleTime, setSampleTime] = useState(0)
  const [reduceMotion] = useState(() => window.matchMedia('(prefers-reduced-motion: reduce)').matches)
  const dialog = useRef<HTMLDialogElement>(null)
  const sampleVideo = useRef<HTMLVideoElement>(null)
  const categories = [ALL, ...new Set(templates.map((template) => template.category))]
  const chosen = selectedId ? templates.find((template) => template.template_id === selectedId) : undefined
  // Verified templates stay ahead of experimental ones purely from each template's `verified` data field.
  const ordered = [...templates].sort((a, b) => Number(a.verified === false) - Number(b.verified === false))
  const matches = ordered.filter((template) => (category === ALL || template.category === category) && [template.name, template.description, template.category, template.editorial_direction, template.design_direction ?? '', ...template.tags].join(' ').toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
  const preview = (template: VideoTemplate) => `/api/production/skills/${encodeURIComponent(skillId)}/styles/${encodeURIComponent(template.visual_style_id)}/preview`
  useEffect(() => {
    if (sample) dialog.current?.showModal()
    else dialog.current?.close()
  }, [sample])
  function openSample(template: VideoTemplate) { setSampleTime(0); setSample(template) }
  function chooseTemplate(template: VideoTemplate) { onSelect?.(template); setSample(null) }
  function startWith(template: VideoTemplate) { setSample(null); onStart?.(template) }
  const sampleChapters = sample ? SAMPLE_CHAPTERS[sample.template_id] ?? DEFAULT_CHAPTERS : DEFAULT_CHAPTERS
  const sampleVertical = sample?.aspect_ratio === '9:16' || sample?.aspect_ratio === '4:5'
  const sampleAspect = sample?.aspect_ratio ? sample.aspect_ratio.replace(':', ' / ') : '16 / 9'
  return <section className="template-library" aria-labelledby={`${id}-title`}>
    <div className="template-library-heading"><div><h3 id={`${id}-title`}>{t('內建樣板', 'Built-in templates')}</h3>{!onSelect && <p>{t('先挑今天要剪的影片類型。每套樣板都是一份給 AI 的剪輯風格，寫好怎麼說故事、節奏快慢、畫面效果和配樂，AI 會照這個風格剪你的素材。', 'Pick the kind of film you are making today. Each template is an editing style for the AI: how to tell the story, the pace, the captions and the music. The AI cuts your footage in that style.')}</p>}</div></div>
    <div className="template-toolbar"><div className="template-categories" role="group" aria-label={t('樣板分類', 'Template categories')}>{categories.map((value) => <button type="button" key={value} aria-pressed={category === value} onClick={() => setCategory(value)}>{value === ALL ? t('全部', 'All') : value}</button>)}</div><input type="search" aria-label={t('搜尋影片樣板', 'Search templates')} placeholder={t('搜尋旅遊、開箱、美食…', 'Search travel, unboxing, food…')} value={query} onChange={(e) => setQuery(e.target.value)} /><span className="template-result-count" role="status">{t(`顯示 ${matches.length} 套`, `${matches.length} ${plural(matches.length, 'template', 'templates')}`)}{chosen ? t(` · 已選：${chosen.name}`, ` · chosen: ${chosen.name}`) : ''}</span></div>
    <div className="template-grid">{none && !query.trim() && category === ALL && <article className={`template-card template-none ${none.selected ? 'is-selected' : ''}`}>
      <button type="button" className="template-cover" disabled={disabled} aria-pressed={none.selected} onClick={none.onSelect}>
        <span className="template-none-visual" aria-hidden="true">
          <svg viewBox="0 0 320 180" fill="none" xmlns="http://www.w3.org/2000/svg">
            <rect x="44" y="32" width="118" height="58" rx="4" stroke="currentColor" strokeOpacity="0.3" strokeWidth="1.25" />
            <path d="M96 52L114 61L96 70V52Z" fill="currentColor" fillOpacity="0.3" />
            <rect x="174" y="38" width="90" height="10" rx="3" fill="currentColor" fillOpacity="0.18" />
            <rect x="174" y="56" width="72" height="8" rx="3" fill="currentColor" fillOpacity="0.12" />
            <rect x="174" y="70" width="54" height="8" rx="3" fill="currentColor" fillOpacity="0.12" />
            <rect x="44" y="98" width="66" height="8" rx="3" fill="currentColor" fillOpacity="0.24" />
            <rect x="116" y="98" width="84" height="8" rx="3" fill="currentColor" fillOpacity="0.15" />
            <rect x="206" y="98" width="70" height="8" rx="3" fill="currentColor" fillOpacity="0.2" />
          </svg>
        </span>
        {none.selected && <span className="template-selected"><StudioIcon name="check" size={14} />{t('已選用', 'Chosen')}</span>}
        <span className="template-cover-bar">
          <strong>{t('不使用樣板', 'No template')}</strong>
          <span>{t('由 AI 依你的需求決定影片類型與風格。', 'The AI decides the kind of film and its style from your request.')}</span>
        </span>
      </button>
      <div className="template-card-body">
        <div className="template-card-meta">
          <span className="template-card-badges">
            <span className="template-category">{t('自由剪輯', 'Freeform')}</span>
          </span>
          <div className="template-tags">
            <span>{t('依需求編排', 'Prompt-driven')}</span>
            <span>{t('自訂節奏', 'Flexible pace')}</span>
            <span>{t('無固定版型', 'No preset')}</span>
          </div>
        </div>
        <div className="template-card-actions">
          <span className="template-none-note">{t('無固定示例', 'No fixed sample')}</span>
          <button type="button" className={`button ${none.selected ? 'ghost' : 'secondary'}`} disabled={disabled || none.selected} onClick={none.onSelect}>
            {none.selected ? t('目前樣板', 'Current') : t('使用這套', 'Use this')}
          </button>
        </div>
      </div>
    </article>}{matches.map((template) => <article key={template.template_id} className={`template-card ${selectedId === template.template_id ? 'is-selected' : ''}${template.verified === false ? ' is-experimental' : ''}`}>
      <button type="button" className="template-cover" disabled={onSelect && disabled} onClick={() => onSelect ? chooseTemplate(template) : openSample(template)} aria-pressed={onSelect ? selectedId === template.template_id : undefined} aria-label={onSelect ? t(`選用${template.name}`, `Use ${template.name}`) : t(`查看${template.name}示例`, `See the ${template.name} sample`)}>
        <img src={preview(template)} alt={t(`${template.name}畫面設計預覽`, `${template.name} graphics preview`)} loading="lazy" />
        {!onSelect && <span className="template-play"><StudioIcon name="play" size={13} />{t('示例', 'Sample')}</span>}
        {selectedId === template.template_id && <span className="template-selected"><StudioIcon name="check" size={13} />{t('已選用', 'Chosen')}</span>}
        <span className="template-cover-bar">
          <strong>{template.name}</strong>
          <span>{template.description}</span>
        </span>
      </button>
      <div className="template-card-body">
        <div className="template-card-meta">
          <span className="template-card-badges">
            <span className="template-category">{template.category}</span>
            {template.verified === false && <span className="template-experimental">{t('實驗中', 'Experimental')}</span>}
          </span>
          <div className="template-tags">{template.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>
        </div>
        <div className="template-card-actions">
          <button type="button" className="button ghost" onClick={() => openSample(template)}>{t('查看示例', 'See sample')}</button>
          {onSelect && <button type="button" className={`button ${selectedId === template.template_id ? 'ghost' : 'secondary'}`} disabled={disabled || selectedId === template.template_id} onClick={() => chooseTemplate(template)}>{selectedId === template.template_id ? t('目前樣板', 'Current') : t('使用這套', 'Use this')}</button>}
          {onStart && <button type="button" className="button secondary" onClick={() => startWith(template)}>{t('用這套開始', 'Start with this')}</button>}
        </div>
      </div>
    </article>)}</div>
    {!matches.length && <div className="template-empty"><StudioIcon name="film" size={30} /><p>{t('沒有符合的樣板，試試其他關鍵字。', 'No templates match. Try other words.')}</p><button type="button" className="button secondary" onClick={() => { setQuery(''); setCategory(ALL) }}>{t('查看全部樣板', 'Show all templates')}</button></div>}
    {!onSelect && <p className="prompt-draft-hint">{t('點封面可以先看示例，喜歡就按「用這套開始」建立作品，AI 會用這個風格剪。示例是無聲動畫，正式影片會用你的素材和配樂。', 'Click a cover to see a sample. If you like it, choose “Start with this” to create a project the AI edits in that style. Samples are silent animations; your film uses your own footage and music.')}</p>}
    <dialog className="template-dialog" ref={dialog} aria-labelledby={`${id}-sample-title`} onCancel={(e) => { e.preventDefault(); setSample(null) }} onClose={() => setSample(null)}>
      {sample && <>
        <div className="template-dialog-heading">
          <div>
            <span className="studio-section-number">{sample.category}</span>
            {sample.verified === false && <span className="template-experimental">{t('實驗中', 'Experimental')}</span>}
            <h3 id={`${id}-sample-title`}>{sample.name}</h3>
          </div>
          <button type="button" className="button ghost" onClick={() => setSample(null)} aria-label={t('關閉樣板示例', 'Close the sample')}>{t('關閉 ×', 'Close ×')}</button>
        </div>
        <div className={`template-sample-stage${sampleVertical ? ' is-vertical' : ''}`} style={{ ['--sample-aspect']: sampleAspect } as CSSProperties}>
          <video ref={sampleVideo} key={sample.template_id} controls autoPlay={!reduceMotion} muted loop playsInline preload="metadata" poster={preview(sample)}
            src={`/api/production/skills/${encodeURIComponent(skillId)}/templates/${encodeURIComponent(sample.template_id)}/sample`}
            onTimeUpdate={(e) => setSampleTime(e.currentTarget.currentTime)}
            aria-label={t(`${sample.name}片段示例`, `${sample.name} clip sample`)} />
        </div>
        <div className="template-sample-meta">
          <span>{sample.sample_title}{sample.sample_detail ? ` · ${sample.sample_detail}` : ''}</span>
          <span className="template-sample-time">{sample.aspect_ratio ?? '16:9'} · {sample.sample_duration_seconds ?? 8}s</span>
        </div>
        <div className="template-sample-chapters" role="group" aria-label={t('示例段落', 'Sample parts')}>
          {sampleChapters.map((chapter, index) => {
            const active = sampleTime >= chapter.at && (index === sampleChapters.length - 1 || sampleTime < sampleChapters[index + 1].at)
            return <button key={chapter.range} type="button" className={active ? 'is-active' : ''} onClick={() => {
              if (sampleVideo.current) { sampleVideo.current.currentTime = chapter.at; setSampleTime(chapter.at) }
            }}>
              <time>{chapter.range}</time>
              <span>{chapter.label()}</span>
            </button>
          })}
        </div>
        <div className="template-dialog-copy">
          <div>
            <h4>{t('這套樣板怎麼說故事？', 'How this template tells a story')}</h4>
            <p>{sample.editorial_direction}</p>
            <p>{t('配樂方向：', 'Music: ')}{sample.music_direction}</p>
            <div className="template-tags">{sample.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>
            {sample.verified === false && <p className="prompt-draft-hint">{t('這個樣板還在打磨，第一版可能需要多一點注記調整。', 'This template is still being refined; the first cut may need a few more review notes.')}</p>}
            <p className="prompt-draft-hint">{t(`${sample.sample_duration_seconds ?? 8} 秒無聲設計示例，正式影片會依你的內容安排。`, `A ${sample.sample_duration_seconds ?? 8}-second silent design sample; your film follows your own footage.`)}</p>
          </div>
          {onSelect && <button type="button" className="button primary" disabled={disabled} onClick={() => chooseTemplate(sample)}><StudioIcon name="check" />{t('使用這套樣板', 'Use this template')}</button>}
          {onStart && <button type="button" className="button primary" onClick={() => startWith(sample)}><StudioIcon name="plus" />{t('用這套樣板建立作品', 'Create a project with this template')}</button>}
        </div>
      </>}
    </dialog>
  </section>
}
