import { t } from './i18n'
import type { ProductionSkill } from './api'

/** Skills that stack on any template (a technique or a look), as opposed to a template itself. */
export const isEditingSkill = (skill: ProductionSkill) => skill.custom?.binding.kind === 'editing'

type Props = { skills: Array<Pick<ProductionSkill, 'skill_id' | 'name' | 'description'>>; value: string[]; disabled?: boolean; onChange: (ids: string[]) => void }

/** Tick the editing Skills a film uses; they apply on top of its template, in the order ticked. */
export function EditingSkills({ skills, value, disabled, onChange }: Props) {
  const toggle = (id: string) => onChange(value.includes(id) ? value.filter((each) => each !== id) : [...value, id])
  return <fieldset className="editing-skills">
    <legend>{t('剪輯 Skill（可以多選，疊在樣板上）', 'Editing Skills (pick any; they stack on the template)')}</legend>
    {skills.map((skill) => <label key={skill.skill_id} className="consent-check">
      <input type="checkbox" checked={value.includes(skill.skill_id)} disabled={disabled} onChange={() => toggle(skill.skill_id)} />
      <span><strong>{skill.name}</strong>{skill.description && <> · {skill.description}</>}</span>
    </label>)}
  </fieldset>
}
