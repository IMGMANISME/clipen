import { useEffect, useState } from 'react'
import { getProductionSkills } from './api'
import type { ProductionSkill, VideoTemplate } from './api'
import { TemplateLibrary } from './TemplateLibrary'
import type { TemplateChoice } from './templateChoice'

/** The built-in templates on the home page, so what Clipen can make is visible, and a project can start from one. */
export function BuiltInTemplates({ onStart }: { onStart: (choice: TemplateChoice & { name: string }) => void }) {
  const [gallery, setGallery] = useState<ProductionSkill | null>(null)
  useEffect(() => {
    let disposed = false
    void getProductionSkills().then((skills) => { if (!disposed) setGallery(skills.find((skill) => skill.templates?.length) ?? null) })
      .catch(() => { /* The gallery is optional on the home page. */ })
    return () => { disposed = true }
  }, [])
  if (!gallery) return null
  const start = (template: VideoTemplate) => onStart({ name: template.name, skillId: gallery.skill_id, templateId: template.template_id,
    visualStyleId: template.visual_style_id, fontStyleId: template.font_style_id, aspectRatio: template.aspect_ratio })
  return <div className="home-templates"><TemplateLibrary skillId={gallery.skill_id} templates={gallery.templates ?? []} selectedId="" disabled onStart={start} /></div>
}
