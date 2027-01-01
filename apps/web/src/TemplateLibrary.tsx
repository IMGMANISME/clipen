import { plural, t } from './i18n'
import { useEffect, useId, useRef, useState } from 'react'
import type { VideoTemplate } from './api'
import { StoryBoard, StoryCover } from './StoryPictures'
import { StudioIcon } from './StudioIcon'

// Every category; a sentinel, not a name, so it never meets a template's own category.
const ALL = ''

/** With onSelect it chooses the template for the next film; with onStart, on the home page, it starts a new project with one. */
/** none: the "no template" choice, shown first so the way back is always on screen. */
type Props = { templates: VideoTemplate[]; selectedId: string; disabled: boolean; onSelect?: (template: VideoTemplate) => void; onStart?: (template: VideoTemplate) => void
  none?: { selected: boolean; onSelect: () => void } }
export function TemplateLibrary({ templates, selectedId, disabled, onSelect, onStart, none }: Props) {
  const id = useId()
  const [category, setCategory] = useState(ALL)
  const [query, setQuery] = useState('')
  const [shown, setShown] = useState<VideoTemplate | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const categories = [ALL, ...new Set(templates.map((template) => template.category))]
  const chosen = selectedId ? templates.find((template) => template.template_id === selectedId) : undefined
  // Verified templates stay ahead of experimental ones purely from each template's `verified` data field.
  const ordered = [...templates].sort((a, b) => Number(a.verified === false) - Number(b.verified === false))
  const matches = ordered.filter((template) => (category === ALL || template.category === category) && [template.name, template.description, template.category, template.editorial_direction, template.design_direction ?? '', ...template.tags].join(' ').toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
  useEffect(() => {
    if (shown) dialog.current?.showModal()
    else dialog.current?.close()
  }, [shown])
  function chooseTemplate(template: VideoTemplate) { onSelect?.(template); setShown(null) }
  function startWith(template: VideoTemplate) { setShown(null); onStart?.(template) }
  return <section className="template-library" aria-labelledby={`${id}-title`}>
    <div className="template-library-heading"><div><h3 id={`${id}-title`}>{t('內建樣板', 'Built-in templates')}</h3></div></div>
    <div className="template-toolbar"><div className="template-categories" role="group" aria-label={t('樣板分類', 'Template categories')}>{categories.map((value) => <button type="button" key={value} aria-pressed={category === value} onClick={() => setCategory(value)}>{value === ALL ? t('全部', 'All') : value}</button>)}</div><input type="search" aria-label={t('搜尋影片樣板', 'Search templates')} placeholder={t('搜尋旅遊、開箱、美食…', 'Search travel, unboxing, food…')} value={query} onChange={(e) => setQuery(e.target.value)} /><span className="sr-only" role="status">{t(`顯示 ${matches.length} 套`, `${matches.length} ${plural(matches.length, 'template', 'templates')}`)}{chosen ? t(` · 已選：${chosen.name}`, ` · chosen: ${chosen.name}`) : ''}</span></div>
    <div className="template-grid">{none && !query.trim() && category === ALL && <article className={`template-card template-none ${none.selected ? 'is-selected' : ''}`}>
      <button type="button" className="template-cover" disabled={disabled} aria-pressed={none.selected} onClick={none.onSelect}>
        <span className="template-none-visual" aria-hidden="true">
          <svg viewBox="0 0 320 180" fill="none" xmlns="http://www.w3.org/2000/svg">
            <rect x="44" y="32" width="118" height="58" rx="4" stroke="currentColor" strokeOpacity="0.3" strokeWidth="1.5" />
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
        <strong className="template-none-name">{t('不用樣板', 'No template')}</strong>
      </button>
    </article>}{matches.map((template) => <article key={template.template_id} className={`template-card ${selectedId === template.template_id ? 'is-selected' : ''}${template.verified === false ? ' is-experimental' : ''}`}>
      <button type="button" className="template-cover" disabled={onSelect && disabled} onClick={() => onSelect ? chooseTemplate(template) : setShown(template)} aria-pressed={onSelect ? selectedId === template.template_id : undefined} aria-label={onSelect ? t(`選用${template.name}`, `Use ${template.name}`) : t(`看${template.name}怎麼說故事`, `How ${template.name} tells its story`)}>
        <StoryCover templateId={template.template_id} />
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
          <button type="button" className="button ghost" onClick={() => setShown(template)}>{t('怎麼說故事', 'How it tells it')}</button>
          {onSelect && selectedId !== template.template_id && <button type="button" className="button secondary" disabled={disabled} onClick={() => chooseTemplate(template)}>{t('使用', 'Use')}</button>}
          {onStart && <button type="button" className="button secondary" onClick={() => startWith(template)}>{t('用這套開始', 'Start with this')}</button>}
        </div>
      </div>
    </article>)}</div>
    {!matches.length && <div className="template-empty"><StudioIcon name="film" size={30} /><p>{t('沒有符合的', 'No matches')}</p><button type="button" className="button secondary" onClick={() => { setQuery(''); setCategory(ALL) }}>{t('查看全部樣板', 'Show all templates')}</button></div>}
    <dialog className="template-dialog" ref={dialog} aria-labelledby={`${id}-title-shown`} onCancel={(e) => { e.preventDefault(); setShown(null) }} onClose={() => setShown(null)}>
      {shown && <>
        <div className="template-dialog-heading">
          <div>
            <span className="studio-section-number">{shown.category}</span>
            {shown.verified === false && <span className="template-experimental">{t('實驗中', 'Experimental')}</span>}
            <h3 id={`${id}-title-shown`}>{shown.name}</h3>
          </div>
          <button type="button" className="button ghost" onClick={() => setShown(null)} aria-label={t('關閉樣板說明', 'Close the template')}>{t('關閉 ×', 'Close ×')}</button>
        </div>
        <StoryBoard templateId={shown.template_id} beats={shown.beats} label={t('故事的順序', 'The order of the story')} />
        <div className="template-dialog-copy">
          <div>
            <p>{shown.editorial_direction}</p>
            <p>{t('配樂：', 'Music: ')}{shown.music_direction}</p>
            {shown.design_direction && <p>{t('畫面：', 'Look: ')}{shown.design_direction}</p>}
            <div className="template-tags">{shown.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>
          </div>
          {onSelect && <button type="button" className="button primary" disabled={disabled} onClick={() => chooseTemplate(shown)}><StudioIcon name="check" />{t('使用這套樣板', 'Use this template')}</button>}
          {onStart && <button type="button" className="button primary" onClick={() => startWith(shown)}><StudioIcon name="plus" />{t('用這套', 'Use this')}</button>}
        </div>
      </>}
    </dialog>
  </section>
}
