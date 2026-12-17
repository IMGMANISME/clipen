import { t } from './i18n'
import { useEffect, useId, useState } from 'react'
import { createPortal } from 'react-dom'
import type { AspectRatio, ProductionSkill, VideoTemplate } from './api'
import { TemplateLibrary } from './TemplateLibrary'
import { isEditingSkill } from './EditingSkills'

type SkillChoice = { skillId: string; templateId: string; visualStyleId: string; fontStyleId: string; defaultDurationSeconds?: number; aspectRatio?: AspectRatio }
type Props = { skills: ProductionSkill[]; skillId: string; templateId: string; disabled: boolean; onChoose: (choice: SkillChoice) => void }

/** Choose an editing template: the user's own first, then the built-in gallery. */
export function SkillPicker({ skills, skillId, templateId, disabled, onChoose }: Props) {
  const id = useId()
  const gallery = skills.find((skill) => skill.templates?.length)
  const basic = skills.find((skill) => skill.kind === 'genre')
  const mine = skills.filter((skill) => skill.source === 'custom' && !isEditingSkill(skill))
  // A template's own Skill chosen without its card id still marks that card, so the name and the tick agree.
  const template = templateId ? gallery?.templates?.find((item) => item.template_id === templateId)
    : gallery?.templates?.find((item) => item.skill?.skill_id === skillId)
  const chosen = template ?? skills.find((skill) => skill.skill_id === skillId)
  const isNone = !template && Boolean(basic && skillId === basic.skill_id)
  const selected = isNone ? t('不使用樣板', 'No template') : chosen?.name
  const description = isNone
    ? t('不套用樣板，直接依你的需求與素材剪輯。', 'No template; AI edits directly from your brief and footage.')
    : chosen?.description
  // Collapsed by default and opened in a floating modal so expanding templates never shifts or scrolls Setup.
  const [browsing, setBrowsing] = useState(false)

  useEffect(() => {
    if (!browsing) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      // Let a nested sample preview <dialog> handle Escape first.
      if (document.querySelector('dialog[open]')) return
      setBrowsing(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [browsing])

  function chooseTemplate(value: VideoTemplate) {
    if (gallery) onChoose({ skillId: gallery.skill_id, templateId: value.template_id, visualStyleId: value.visual_style_id, fontStyleId: value.font_style_id, aspectRatio: value.aspect_ratio })
    setBrowsing(false)
  }
  function chooseSkill(skill: ProductionSkill) {
    onChoose({ skillId: skill.skill_id, templateId: '', visualStyleId: skill.selected_visual_style_id ?? 'open',
      fontStyleId: skill.selected_font_style_id ?? 'default', defaultDurationSeconds: skill.default_duration_seconds })
    setBrowsing(false)
  }

  return <section className="skill-picker" aria-labelledby={`${id}-title`}>
    <div className="skill-picker-heading"><h3 id={`${id}-title`} className="sr-only">{t('選一個剪輯樣板', 'Choose a template')}</h3>
      <div className="skill-picker-current"><p>{t('目前選用：', 'Using: ')}<strong>{selected ?? t('尚未選擇', 'None yet')}</strong>{template?.verified === false && <span className="template-experimental">{t('實驗中', 'Experimental')}</span>}{description && <span>{description}</span>}</p>
        <button type="button" className="button secondary" aria-haspopup="dialog" aria-expanded={browsing} disabled={disabled} onClick={() => setBrowsing(!browsing)}>{browsing ? t('收起樣板', 'Hide templates') : isNone ? t('選擇樣板', 'Choose template') : t('換樣板', 'Change template')}</button></div></div>
    {browsing && createPortal(
      <div className="skill-picker-modal-backdrop" role="presentation" onClick={(event) => {
        if (event.target === event.currentTarget) setBrowsing(false)
      }}>
        <div className="skill-picker-modal" role="dialog" aria-modal="true" aria-labelledby={`${id}-modal-title`}>
          <div className="skill-picker-modal-head">
            <div className="skill-picker-modal-title">
              <h3 id={`${id}-modal-title`}>{t('選擇剪輯樣板', 'Choose an editing template')}</h3>
              <p>{t('目前選用：', 'Current: ')}<strong>{selected ?? t('尚未選擇', 'None yet')}</strong></p>
            </div>
            <button type="button" className="button secondary" onClick={() => setBrowsing(false)}>{t('關閉', 'Close')}</button>
          </div>
          <div className="skill-picker-modal-body">
            {mine.length > 0 && <div className="skill-picker-mine"><h4>{t('我的樣板', 'My templates')}</h4>
              <div className="skill-grid">{mine.map((skill) => {
                const current = skill.skill_id === skillId && !template
                return <article key={skill.skill_id} className={`skill-card ${current ? 'is-selected' : ''}`}>
                  <h3>{skill.name}</h3>
                  {skill.description && <p>{skill.description}</p>}
                  <div className="skill-actions"><button type="button" className={`button ${current ? 'secondary' : 'primary'}`} disabled={disabled || current}
                    onClick={() => chooseSkill(skill)}>{current ? t('目前樣板', 'Current') : t('使用這套', 'Use this')}</button></div>
                </article>
              })}</div></div>}
            {gallery && <TemplateLibrary skillId={gallery.skill_id} templates={gallery.templates ?? []}
              selectedId={template ? template.template_id : ''} disabled={disabled} onSelect={chooseTemplate}
              none={basic ? { selected: basic.skill_id === skillId && !template, onSelect: () => chooseSkill(basic) } : undefined} />}
          </div>
        </div>
      </div>,
      document.body,
    )}
  </section>
}
