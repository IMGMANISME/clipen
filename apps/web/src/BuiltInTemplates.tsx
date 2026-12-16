import { useEffect, useRef, useState } from 'react'
import { plural, t } from './i18n'
import { getProductionSkills } from './api'
import type { ProductionSkill, VideoTemplate } from './api'
import { TemplateLibrary } from './TemplateLibrary'
import type { TemplateChoice } from './templateChoice'

function prefersExpandedTemplates(): boolean {
  return typeof window !== 'undefined' && window.innerHeight >= 1120 && window.innerWidth >= 1680
}

/** The built-in templates on the home page, so what Clipen can make is visible, and a project can start from one. */
export function BuiltInTemplates({ defaultOpen = false, onStart }: { defaultOpen?: boolean; onStart: (choice: TemplateChoice & { name: string }) => void }) {
  const [gallery, setGallery] = useState<ProductionSkill | null>(null)
  const [open, setOpen] = useState(() => defaultOpen || prefersExpandedTemplates())
  const userToggled = useRef(false)
  useEffect(() => {
    let disposed = false
    void getProductionSkills().then((skills) => { if (!disposed) setGallery(skills.find((skill) => skill.templates?.length) ?? null) })
      .catch(() => { /* The gallery is optional on the home page. */ })
    return () => { disposed = true }
  }, [])
  useEffect(() => {
    if (defaultOpen || typeof window === 'undefined') return
    const onResize = () => {
      if (!userToggled.current) setOpen(prefersExpandedTemplates())
    }
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [defaultOpen])
  if (!gallery) return null
  const templates = gallery.templates ?? []
  const start = (template: VideoTemplate) => onStart({ name: template.name, skillId: gallery.skill_id, templateId: template.template_id,
    visualStyleId: template.visual_style_id, fontStyleId: template.font_style_id, aspectRatio: template.aspect_ratio })
  return <section className={`home-templates${open ? ' is-open' : ''}`} aria-label={t('內建樣板', 'Built-in templates')}>
    <div className="home-templates-bar">
      <div className="home-templates-meta">
        <strong>{t('內建樣板', 'Built-in templates')}</strong>
        <span className="home-templates-count">{t(`${templates.length} 套`, `${templates.length} ${plural(templates.length, 'template', 'templates')}`)}</span>
        <span className="home-templates-note">{t('挑一套剪輯風格直接建立作品，或先看示例片段。', 'Pick an editing style to start a project, or preview samples.')}</span>
      </div>
      <button type="button" className="button secondary" aria-expanded={open} onClick={() => { userToggled.current = true; setOpen(!open) }}>
        {open ? t('收起樣板', 'Hide templates') : t('展開樣板', 'Browse templates')}
      </button>
    </div>
    {open && <div className="home-templates-scroll">
      <TemplateLibrary skillId={gallery.skill_id} templates={templates} selectedId="" disabled onStart={start} />
    </div>}
  </section>
}
