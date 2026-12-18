import { useEffect, useId, useState } from 'react'
import { createPortal } from 'react-dom'
import { plural, t, useLocale } from './i18n'
import { getProductionSkills } from './api'
import type { ProductionSkill, VideoTemplate } from './api'
import { TemplateLibrary } from './TemplateLibrary'
import type { TemplateChoice } from './templateChoice'

/** The built-in templates on the home page, opened in a floating modal so expanding them never squishes the project grid. */
export function BuiltInTemplates({ defaultOpen = false, onStart }: { defaultOpen?: boolean; onStart: (choice: TemplateChoice & { name: string }) => void }) {
  const id = useId()
  const [gallery, setGallery] = useState<ProductionSkill | null>(null)
  const [open, setOpen] = useState(defaultOpen)
  const lang = useLocale()
  useEffect(() => {
    let disposed = false
    void getProductionSkills().then((skills) => { if (!disposed) setGallery(skills.find((skill) => skill.templates?.length) ?? null) })
      .catch(() => { /* The gallery is optional on the home page. */ })
    return () => { disposed = true }
  }, [lang])
  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      if (document.querySelector('dialog[open]')) return
      setOpen(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open])
  if (!gallery) return null
  const templates = gallery.templates ?? []
  const start = (template: VideoTemplate) => {
    setOpen(false)
    onStart({ name: template.name, skillId: gallery.skill_id, templateId: template.template_id,
      visualStyleId: template.visual_style_id, fontStyleId: template.font_style_id, aspectRatio: template.aspect_ratio })
  }
  return <section className="home-templates" aria-label={t('內建樣板', 'Built-in templates')}>
    <div className="home-templates-bar">
      <div className="home-templates-meta">
        <strong>{t('內建樣板', 'Built-in templates')}</strong>
        <span className="home-templates-count">{t(`${templates.length} 套`, `${templates.length} ${plural(templates.length, 'template', 'templates')}`)}</span>
        <span className="home-templates-note">{t('挑一套剪輯風格直接建立作品，或先看示例片段。', 'Pick an editing style to start a project, or preview samples.')}</span>
      </div>
      <button type="button" className="button secondary" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? t('收起樣板', 'Hide templates') : t('展開樣板', 'Browse templates')}
      </button>
    </div>
    {open && createPortal(
      <div className="skill-picker-modal-backdrop" role="presentation" onClick={(event) => {
        if (event.target === event.currentTarget) setOpen(false)
      }}>
        <div className="skill-picker-modal" role="dialog" aria-modal="true" aria-labelledby={`${id}-modal-title`}>
          <div className="skill-picker-modal-head">
            <div className="skill-picker-modal-title">
              <h3 id={`${id}-modal-title`}>{t('內建樣板', 'Built-in templates')}</h3>
              <p>{t(`共 ${templates.length} 套 · 挑一套風格建立作品，或先點封面看示例`, `${templates.length} templates · Start a project with one or preview samples`)}</p>
            </div>
            <button type="button" className="button secondary" onClick={() => setOpen(false)}>{t('關閉', 'Close')}</button>
          </div>
          <div className="skill-picker-modal-body">
            <TemplateLibrary skillId={gallery.skill_id} templates={templates} selectedId="" disabled onStart={start} />
          </div>
        </div>
      </div>,
      document.body,
    )}
  </section>
}
