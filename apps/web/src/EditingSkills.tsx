import { t } from './i18n'
import type { ProductionSkill } from './api'

/** Skills that stack on any template (a technique or a look), as opposed to a template itself. */
export const isEditingSkill = (skill: ProductionSkill) => skill.custom?.binding.kind === 'editing'

type Choice = Pick<ProductionSkill, 'skill_id' | 'name' | 'description'>
/** Everything that can be ticked: the person's own editing Skills first, then Clipen's techniques, then any still on
 *  the film that neither list has any more, each once. */
export function editingChoices(own: Choice[], techniques: Choice[], onFilm: Array<{ skill_id: string; name: string }> = []): Choice[] {
  const seen = new Set<string>()
  return [...own, ...techniques, ...onFilm].filter((each) => !seen.has(each.skill_id) && Boolean(seen.add(each.skill_id)))
}

type Props = { skills: Choice[]; value: string[]; disabled?: boolean; onChange: (ids: string[]) => void }

/** Tick the editing Skills a film uses; they apply on top of its template, in the order ticked. */
export function EditingSkills({ skills, value, disabled, onChange }: Props) {
  const toggle = (id: string) => onChange(value.includes(id) ? value.filter((each) => each !== id) : [...value, id])
  return <fieldset className="editing-skills">
    <legend>{t('剪輯技巧（可以多選，疊在樣板上）', 'Editing Skills (pick any; they stack on the template)')}</legend>
    <div className="editing-skills-list">
      {skills.map((skill) => <label key={skill.skill_id} className="consent-check">
        <input type="checkbox" checked={value.includes(skill.skill_id)} disabled={disabled} onChange={() => toggle(skill.skill_id)} />
        <span><strong>{skill.name}</strong>{skill.description && <small>{skill.description}</small>}</span>
      </label>)}
    </div>
  </fieldset>
}
