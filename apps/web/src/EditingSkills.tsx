import { Seen } from './features'
import { t } from './i18n'
import type { ProductionSkill } from './api'

/** Skills that stack on any template (the person's way of working or look), as opposed to a template itself. */
export const isEditingSkill = (skill: ProductionSkill) => skill.custom?.binding.kind === 'editing'

type Choice = Pick<ProductionSkill, 'skill_id' | 'name' | 'description'>
/** Everything that can be ticked: the person's own editing Skills first, then any still on the film that the library
 *  no longer has, each once. */
export function editingChoices(own: Choice[], onFilm: Array<{ skill_id: string; name: string }> = []): Choice[] {
  const seen = new Set<string>()
  return [...own, ...onFilm].filter((each) => !seen.has(each.skill_id) && Boolean(seen.add(each.skill_id)))
}

type Props = { skills: Choice[]; value: string[]; disabled?: boolean; onChange: (ids: string[]) => void }

/** Tick the editing Skills a film uses; they apply on top of its template, in the order ticked. */
export function EditingSkills({ skills, value, disabled, onChange }: Props) {
  const toggle = (id: string) => onChange(value.includes(id) ? value.filter((each) => each !== id) : [...value, id])
  return <fieldset className="editing-skills">
    <Seen of="own_skill" /><legend>{t('你的 Skill', 'Your Skills')}</legend>
    <div className="editing-skills-list">
      {skills.map((skill) => <label key={skill.skill_id} className="consent-check">
        <input type="checkbox" checked={value.includes(skill.skill_id)} disabled={disabled} onChange={() => toggle(skill.skill_id)} />
        <span><strong>{skill.name}</strong>{skill.description && <small>{skill.description}</small>}</span>
      </label>)}
    </div>
  </fieldset>
}
