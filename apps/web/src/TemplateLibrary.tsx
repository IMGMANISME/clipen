import { plural, t } from './i18n'
import { useEffect, useId, useRef, useState } from 'react'
import type { VideoTemplate } from './api'
import { StudioIcon } from './StudioIcon'

// Every category; a sentinel, not a name, so it never meets a template's own category.
const ALL = ''

/** With onSelect it chooses the template for the next film; with onStart, on the home page, it starts a new project with one. */
/** none: the "no template" choice, shown first so the way back is always on screen. */
type Props = { skillId: string; templates: VideoTemplate[]; selectedId: string; disabled: boolean; onSelect?: (template: VideoTemplate) => void; onStart?: (template: VideoTemplate) => void
  none?: { selected: boolean; onSelect: () => void } }
export function TemplateLibrary({ skillId, templates, selectedId, disabled, onSelect, onStart, none }: Props) {
  const id = useId()
  const [category, setCategory] = useState(ALL)
  const [query, setQuery] = useState('')
  const [sample, setSample] = useState<VideoTemplate | null>(null)
  const [reduceMotion] = useState(() => window.matchMedia('(prefers-reduced-motion: reduce)').matches)
  const dialog = useRef<HTMLDialogElement>(null)
  const categories = [ALL, ...new Set(templates.map((template) => template.category))]
  const chosen = selectedId ? templates.find((template) => template.template_id === selectedId) : undefined
  const matches = templates.filter((template) => (category === ALL || template.category === category) && [template.name, template.description, template.category, template.editorial_direction, template.design_direction ?? '', ...template.tags].join(' ').toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
  const preview = (template: VideoTemplate) => `/api/production/skills/${encodeURIComponent(skillId)}/styles/${encodeURIComponent(template.visual_style_id)}/preview`
  useEffect(() => {
    if (sample) dialog.current?.showModal()
    else dialog.current?.close()
  }, [sample])
  function chooseTemplate(template: VideoTemplate) { onSelect?.(template); setSample(null) }
  function startWith(template: VideoTemplate) { setSample(null); onStart?.(template) }
  return <section className="template-library" aria-labelledby={`${id}-title`}>
    <div className="template-library-heading"><div><h3 id={`${id}-title`}>{t('內建樣板', 'Built-in templates')}</h3>{!onSelect && <p>{t('先挑今天要剪的影片類型。每套樣板都是一份給 AI 的剪輯風格，寫好怎麼說故事、節奏快慢、畫面效果和配樂，AI 會照這個風格剪你的素材。', 'Pick the kind of film you are making today. Each template is an editing style for the AI: how to tell the story, the pace, the captions and the music. The AI cuts your footage in that style.')}</p>}</div><StudioIcon name="layers" size={25} /></div>
    <div className="template-toolbar"><div className="template-categories" role="group" aria-label={t('樣板分類', 'Template categories')}>{categories.map((value) => <button type="button" key={value} aria-pressed={category === value} onClick={() => setCategory(value)}>{value === ALL ? t('全部', 'All') : value}</button>)}</div><input type="search" aria-label={t('搜尋影片樣板', 'Search templates')} placeholder={t('搜尋旅遊、開箱、美食…', 'Search travel, unboxing, food…')} value={query} onChange={(e) => setQuery(e.target.value)} /></div>
    <p className="template-result-count" role="status">{t(`顯示 ${matches.length} 套`, `${matches.length} ${plural(matches.length, 'template', 'templates')}`)}{chosen ? t(` · 已選：${chosen.name}`, ` · chosen: ${chosen.name}`) : ''}</p>
    <div className="template-grid">{none && !query.trim() && category === ALL && <article className={`template-card template-none ${none.selected ? 'is-selected' : ''}`}>
      <button type="button" className="template-cover" disabled={disabled} aria-pressed={none.selected} onClick={none.onSelect}><StudioIcon name="film" size={30} />{none.selected && <span className="template-selected"><StudioIcon name="check" size={14} />{t('已選用', 'Chosen')}</span>}</button>
      <div className="template-card-body"><h4>{t('不使用樣板', 'No template')}</h4><p>{t('由 AI 依你的需求決定影片類型與風格。', 'The AI decides the kind of film and its style from your request.')}</p></div>
    </article>}{matches.map((template) => <article key={template.template_id} className={`template-card ${selectedId === template.template_id ? 'is-selected' : ''}`}>
      <button type="button" className="template-cover" disabled={onSelect && disabled} onClick={() => onSelect ? chooseTemplate(template) : setSample(template)} aria-pressed={onSelect ? selectedId === template.template_id : undefined} aria-label={onSelect ? t(`選用${template.name}`, `Use ${template.name}`) : t(`查看${template.name}示例`, `See the ${template.name} sample`)}><img src={preview(template)} alt={t(`${template.name}畫面設計預覽`, `${template.name} graphics preview`)} loading="lazy" />{!onSelect && <span className="template-play"><StudioIcon name="play" size={14} />{t('動態示例', 'Sample')}</span>}{selectedId === template.template_id && <span className="template-selected"><StudioIcon name="check" size={14} />{t('已選用', 'Chosen')}</span>}</button>
      <div className="template-card-body"><span className="template-category">{template.category}</span><h4>{template.name}</h4><p>{template.description}</p><div className="template-tags">{template.tags.map((tag) => <span key={tag}>{tag}</span>)}</div><div className="template-card-actions"><button type="button" className="button ghost" onClick={() => setSample(template)}>{t('查看示例', 'See sample')}</button>{onSelect && <button type="button" className={`button ${selectedId === template.template_id ? 'ghost' : 'secondary'}`} disabled={disabled || selectedId === template.template_id} onClick={() => chooseTemplate(template)}>{selectedId === template.template_id ? t('目前樣板', 'Current') : t('使用這套', 'Use this')}</button>}{onStart && <button type="button" className="button secondary" onClick={() => startWith(template)}>{t('用這套開始', 'Start with this')}</button>}</div></div>
    </article>)}</div>
    {!matches.length && <div className="template-empty"><StudioIcon name="film" size={30} /><p>{t('沒有符合的樣板，試試其他關鍵字。', 'No templates match. Try other words.')}</p><button type="button" className="button secondary" onClick={() => { setQuery(''); setCategory(ALL) }}>{t('查看全部樣板', 'Show all templates')}</button></div>}
    {!onSelect && <p className="prompt-draft-hint">{t('點封面可以先看示例，喜歡就按「用這套開始」建立作品，AI 會用這個風格剪。示例是無聲動畫，正式影片會用你的素材和配樂。', 'Click a cover to see a sample. If you like it, choose “Start with this” to create a project the AI edits in that style. Samples are silent animations; your film uses your own footage and music.')}</p>}
    <dialog className="template-dialog" ref={dialog} aria-labelledby={`${id}-sample-title`} onCancel={(e) => { e.preventDefault(); setSample(null) }} onClose={() => setSample(null)}>
      {sample && <><div className="template-dialog-heading"><div><span className="studio-section-number">{sample.category}</span><h3 id={`${id}-sample-title`}>{sample.name}</h3></div><button type="button" className="button ghost" onClick={() => setSample(null)} aria-label={t('關閉樣板示例', 'Close the sample')}>{t('關閉 ×', 'Close ×')}</button></div><video key={sample.template_id} controls autoPlay={!reduceMotion} muted loop playsInline preload="metadata" poster={preview(sample)} src={`/api/production/skills/${encodeURIComponent(skillId)}/templates/${encodeURIComponent(sample.template_id)}/sample`} aria-label={t(`${sample.name}動畫示例`, `${sample.name} animated sample`)} /><div className="template-sample-chapters" aria-label={t('示例段落', 'Sample parts')}><span>{t('00–02 片頭識別', '00–02 Opening')}</span><span>{t('02–04 章節帶入', '02–04 Chapter')}</span><span>{t('04–06 資訊標註', '04–06 Info')}</span><span>{t('06–08 重點反應', '06–08 Reaction')}</span></div><div className="template-dialog-copy"><div><h4>{t('這套樣板怎麼說故事？', 'How this template tells a story')}</h4><p>{sample.editorial_direction}</p><p>{t('配樂方向：', 'Music: ')}{sample.music_direction}</p><div className="template-tags">{sample.tags.map((tag) => <span key={tag}>{tag}</span>)}</div><p className="prompt-draft-hint">{t(`${sample.sample_duration_seconds ?? 3} 秒無聲設計示例，正式影片會依你的內容安排。`, `A ${sample.sample_duration_seconds ?? 3}-second silent design sample; your film follows your own footage.`)}</p></div>{onSelect && <button type="button" className="button primary" disabled={disabled} onClick={() => chooseTemplate(sample)}><StudioIcon name="check" />{t('使用這套樣板', 'Use this template')}</button>}{onStart && <button type="button" className="button primary" onClick={() => startWith(sample)}><StudioIcon name="plus" />{t('用這套樣板建立作品', 'Create a project with this template')}</button>}</div></>}
    </dialog>
  </section>
}
