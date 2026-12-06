import { t } from './i18n'
import { useId, useState } from 'react'
import type { AspectRatio, ProductionSkill, VideoTemplate } from './api'
import { TemplateLibrary } from './TemplateLibrary'
import { EditingSkills, isEditingSkill } from './EditingSkills'

type SkillChoice = { skillId: string; templateId: string; visualStyleId: string; fontStyleId: string; defaultDurationSeconds?: number; aspectRatio?: AspectRatio }
type Props = { skills: ProductionSkill[]; skillId: string; templateId: string; disabled: boolean; onChoose: (choice: SkillChoice) => void
  editingIds: string[]; onEditing: (ids: string[]) => void }

/** Choose an editing template: the user's own first, then the built-in gallery. */
export function SkillPicker({ skills, skillId, templateId, disabled, onChoose, editingIds, onEditing }: Props) {
  const id = useId()
  const gallery = skills.find((skill) => skill.templates?.length)
  const basic = skills.find((skill) => skill.kind === 'genre')
  const mine = skills.filter((skill) => skill.source === 'custom' && !isEditingSkill(skill))
  const editing = skills.filter(isEditingSkill)
  const template = templateId ? gallery?.templates?.find((item) => item.template_id === templateId) : undefined
  const chosen = template ?? skills.find((skill) => skill.skill_id === skillId)
  const selected = chosen?.name
  // The gallery stays folded behind the current choice until the person wants another.
  const [browsing, setBrowsing] = useState(!selected)

  function chooseTemplate(value: VideoTemplate) {
    if (gallery) onChoose({ skillId: gallery.skill_id, templateId: value.template_id, visualStyleId: value.visual_style_id, fontStyleId: value.font_style_id, aspectRatio: value.aspect_ratio })
    setBrowsing(false)
  }
  function chooseSkill(skill: ProductionSkill) {
    onChoose({ skillId: skill.skill_id, templateId: '', visualStyleId: skill.selected_visual_style_id ?? 'variety',
      fontStyleId: skill.selected_font_style_id ?? 'default', defaultDurationSeconds: skill.default_duration_seconds })
    setBrowsing(false)
  }

  return <section className="skill-picker" aria-labelledby={`${id}-title`}>
    <div className="skill-picker-heading"><h3 id={`${id}-title`} className="sr-only">{t('選一個剪輯樣板', 'Choose a template')}</h3>
      <div className="skill-picker-current"><p>{t('目前選用：', 'Using: ')}<strong>{selected ?? t('尚未選擇', 'None yet')}</strong>{chosen?.description && <span>{chosen.description}</span>}</p>
        <button type="button" className="button secondary" aria-expanded={browsing} disabled={disabled} onClick={() => setBrowsing(!browsing)}>{browsing ? t('收起樣板', 'Hide templates') : t('換樣板', 'Change template')}</button></div></div>
    {browsing && <>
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
      selectedId={template ? template.template_id : ''} disabled={disabled} onSelect={chooseTemplate} />}
    {basic && <p className="skill-picker-basic">{basic.skill_id === skillId && !template
      ? t('目前不使用樣板，由 AI 依你的需求決定影片類型與風格。', 'No template: the AI decides the kind of video and its style from your request.')
      : <button type="button" className="link-button" disabled={disabled} onClick={() => chooseSkill(basic)}>{t('不使用樣板，由 AI 決定類型與風格', 'Use no template; let the AI decide')}</button>}</p>}
    </>}
    {editing.length > 0 && <EditingSkills skills={editing} value={editingIds} disabled={disabled} onChange={onEditing} />}
  </section>
}
