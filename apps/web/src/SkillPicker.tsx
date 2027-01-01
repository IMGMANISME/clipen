import { plural, t } from './i18n'
import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { AspectRatio, ImportedTemplate, ProductionSkill, VideoTemplate } from './api'
import { Value } from './SetupRows'
import { TemplateLibrary } from './TemplateLibrary'
import { isEditingSkill } from './EditingSkills'
import { ReferenceFilms } from './ReferenceFilms'
import { changeTemplateCard, getProductionSkills, importTemplate, importTemplateFolder, removeSkill } from './api'
import { Pop } from './Pop'
import { IconButton } from './Tip'
import { StudioIcon } from './StudioIcon'
import { libraryCard, saidOf, TemplateCard, TemplateCover, templateFile } from './TemplateCard'
import type { TemplateLook } from './TemplateCard'

type SkillChoice = { skillId: string; templateId: string; visualStyleId: string; fontStyleId: string; defaultDurationSeconds?: number; aspectRatio?: AspectRatio; /** The list the choice was made from, when it has just changed. */ skills?: ProductionSkill[] }
type Props = { skills: ProductionSkill[]; skillId: string; templateId: string; disabled: boolean; onChoose: (choice: SkillChoice) => void
  /** With these the person can have a style learnt from a finished film; the list then holds the new template. */
  csrf?: string; onSkills?: (skills: ProductionSkill[]) => void }

/** Choose an editing template: the user's own first, then the built-in gallery. */
export function SkillPicker({ skills, skillId, templateId, disabled, onChoose, csrf, onSkills }: Props) {
  const id = useId()
  const gallery = skills.find((skill) => skill.templates?.length)
  const basic = skills.find((skill) => skill.kind === 'genre')
  const mine = skills.filter((skill) => skill.source === 'custom' && !isEditingSkill(skill))
  // A template's own Skill chosen without its card id still marks that card, so the name and the tick agree.
  const template = templateId ? gallery?.templates?.find((item) => item.template_id === templateId)
    : gallery?.templates?.find((item) => item.skill?.skill_id === skillId)
  const chosen = template ?? skills.find((skill) => skill.skill_id === skillId)
  const isNone = !template && Boolean(basic && skillId === basic.skill_id)
  const selected = isNone ? t('不用', 'None') : chosen?.name
  // Collapsed by default and opened in a floating modal so expanding templates never shifts or scrolls Setup.
  const [browsing, setBrowsing] = useState(false)
  const [learning, setLearning] = useState(false)
  // A template goes only on the second press; films already made with it keep their own copy.
  const [removing, setRemoving] = useState<string | null>(null)
  const [importing, setImporting] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const [opened, setOpened] = useState<{ skill: ProductionSkill; does: 'change' | 'export' } | null>(null)
  const [brought, setBrought] = useState<{ said: string; wrong?: boolean } | null>(null)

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
  function chooseSkill(skill: ProductionSkill, from?: ProductionSkill[]) {
    onChoose({ skills: from, skillId: skill.skill_id, templateId: '', visualStyleId: skill.selected_visual_style_id ?? 'open',
      fontStyleId: skill.selected_font_style_id ?? 'default', defaultDurationSeconds: skill.default_duration_seconds })
    setBrowsing(false)
  }

  async function remove(skill: ProductionSkill) {
    if (!csrf) return
    setBrought(null)
    if (removing !== skill.skill_id) { setRemoving(skill.skill_id); return }
    await removeSkill(csrf, skill.skill_id)
    setRemoving(null)
    onSkills?.(await getProductionSkills())
  }
  async function bringIn(ask: () => Promise<ImportedTemplate | null>) {
    setImporting(true); setBrought(null)
    try {
      const came = await ask()
      if (!came) return
      onSkills?.(await getProductionSkills())
      const { name, left_out } = came.skill
      const said = [came.there ? t(`「${name}」已經有了`, `“${name}” is here already`) : t(`已匯入「${name}」`, `Imported “${name}”`)]
      if (left_out) said.push(t(`${left_out} 個檔沒收`, `${left_out} ${plural(left_out, 'file', 'files')} left out`))
      if (!came.told_whole) said.push(t('太長，AI 只讀前面', 'Too long: the AI reads only the start'))
      setBrought({ said: said.join(t('，', '. ')) })
    } catch (error) {
      setBrought({ said: saidOf(error), wrong: true })
    } finally { setImporting(false) }
  }
  async function takeLearnt(skillId: string) {
    const list = await getProductionSkills()
    onSkills?.(list)
    const learnt = list.find((skill) => skill.skill_id === skillId)
    setLearning(false)
    if (learnt && !disabled) chooseSkill(learnt, list)
  }

  return <>
    <button type="button" className="pop-button ai-chip" aria-haspopup="dialog" aria-expanded={browsing} aria-label={t(`樣板：${selected ?? ''}`, `Template: ${selected ?? ''}`)} disabled={disabled} onClick={() => { setBrought(null); setBrowsing(true) }}><Value>{selected ?? ''}</Value></button>
    {browsing && createPortal(
      <div className="skill-picker-modal-backdrop" role="presentation" onClick={(event) => {
        if (event.target === event.currentTarget) setBrowsing(false)
      }}>
        <div className={learning ? 'skill-picker-modal is-learning' : 'skill-picker-modal'} role="dialog" aria-modal="true" aria-labelledby={`${id}-modal-title`}>
          {learning && csrf ? <ReferenceFilms csrf={csrf} titleId={`${id}-modal-title`} onClose={() => setBrowsing(false)} onBack={() => setLearning(false)} onSaved={(skillId) => void takeLearnt(skillId).catch(() => setLearning(false))} /> : <>
          <div className="skill-picker-modal-head">
            <div className="skill-picker-modal-title">
              <h3 id={`${id}-modal-title`}>{t('樣板', 'Templates')}</h3>
            </div>
            <button type="button" className="button secondary" onClick={() => setBrowsing(false)}>{t('關閉', 'Close')}</button>
          </div>
          <div className="skill-picker-modal-body">
            {(mine.length > 0 || csrf) && <div className="skill-picker-mine"><div className="skill-picker-mine-head"><h4>{t('我的樣板', 'My templates')}</h4>
              {csrf && <div className="skill-picker-mine-ways">
                <Pop end width={190} className="button secondary" disabled={importing} label={t('匯入', 'Import')} face={t('匯入', 'Import')}>
                  {(close) => <div className="pop-menu">
                    <button type="button" onClick={() => { close(); picker.current?.click() }}>{t('檔案', 'A file')}</button>
                    <button type="button" onClick={() => { close(); void bringIn(() => importTemplateFolder(csrf)) }}>{t('以前存的資料夾', 'A folder saved before')}</button></div>}
                </Pop>
                <input ref={picker} type="file" hidden accept=".clipenstyle,.zip" onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ''; if (file) void bringIn(() => importTemplate(csrf, file)) }} />
                <button type="button" className="button secondary" onClick={() => { setBrought(null); setLearning(true) }}>{t('從成片學風格', 'Learn a style from a film')}</button></div>}</div>
              {brought && <p className={brought.wrong ? 'skill-picker-brought is-wrong' : 'skill-picker-brought'} role={brought.wrong ? 'alert' : 'status'}>{brought.said}</p>}
              {mine.length > 0 && <div className="template-grid">{mine.map((skill) => {
                const current = skill.skill_id === skillId && !template
                return <article key={skill.skill_id} className={`template-card ${current ? 'is-selected' : ''}`}>
                  <button type="button" className="template-cover" disabled={disabled} aria-pressed={current} aria-label={t(`選用${skill.name}`, `Use ${skill.name}`)} onClick={() => chooseSkill(skill)}>
                    <TemplateCover name={skill.name} src={skill.picture ? `${libraryCard(skill.skill_id)}/pictures/${skill.picture}` : null} />
                    {current && <span className="template-selected"><StudioIcon name="check" size={13} />{t('已選用', 'Chosen')}</span>}
                    <span className="template-cover-bar"><strong title={skill.name}>{skill.name}</strong><span title={skill.description}>{skill.description}</span></span>
                  </button>
                  <div className="template-card-body"><div className="template-card-actions">
                    {csrf && <div className="own-template-does">
                      <IconButton tone="ghost" icon="edit" label={t('圖片和標題', 'Picture and title')} onClick={() => setOpened({ skill, does: 'change' })} />
                      <IconButton tone="ghost" icon="download" label={t('匯出', 'Export')} onClick={() => setOpened({ skill, does: 'export' })} />
                      {!current && (removing === skill.skill_id ? <button type="button" className="button ghost" autoFocus onBlur={() => setRemoving(null)} onClick={() => void remove(skill).catch(() => setRemoving(null))}>{t('確定刪除', 'Really delete')}</button>
                        : <IconButton tone="ghost" icon="trash" label={t('刪除', 'Delete')} disabled={disabled} onClick={() => void remove(skill)} />)}</div>}
                    {!current && <button type="button" className="button secondary" disabled={disabled} onClick={() => chooseSkill(skill)}>{t('使用', 'Use')}</button>}</div></div>
                </article>
              })}</div>}</div>}
            {opened && csrf && <OwnTemplate key={opened.skill.skill_id + opened.does} {...opened} csrf={csrf} onClose={() => setOpened(null)} onChanged={async () => onSkills?.(await getProductionSkills())} />}
            {gallery && <TemplateLibrary templates={gallery.templates ?? []}
              selectedId={template ? template.template_id : ''} disabled={disabled} onSelect={chooseTemplate}
              none={basic ? { selected: basic.skill_id === skillId && !template, onSelect: () => chooseSkill(basic) } : undefined} />}
          </div></>}
        </div>
      </div>,
      document.body,
    )}
  </>
}

/** Its picture and title: changed for good, or only for the file it is handed on as. */
function OwnTemplate({ skill, does, csrf, onClose, onChanged }: { skill: ProductionSkill; does: 'change' | 'export'; csrf: string; onClose: () => void; onChanged: () => Promise<void> }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const base = libraryCard(skill.skill_id), title = does === 'export' ? t('匯出樣板', 'Export the template') : t('圖片和標題', 'Picture and title')
  const [look, setLook] = useState<TemplateLook | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { if (!dialog.current?.open) dialog.current?.showModal() }, [])
  const ready = Boolean(look?.title.trim()) && !busy
  async function keep() {
    if (!look) return
    setBusy(true); setError('')
    try { await changeTemplateCard(csrf, skill.skill_id, look.title, look.picture); await onChanged(); onClose() } catch (e) { setError(saidOf(e)); setBusy(false) }
  }
  return <dialog ref={dialog} className="rv-dialog" aria-label={title} onClose={onClose} onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <form className="rv-dialog-body" onSubmit={(event) => { event.preventDefault(); if (does === 'change' && ready) void keep() }}>
      <h3>{title}</h3>
      <TemplateCard base={base} csrf={csrf} disabled={busy} look={look} onLook={setLook} />
      {error && <p className="template-look-wrong" role="alert">{error}</p>}
      <div className="rv-row rv-dialog-actions"><button type="button" className="button ghost" onClick={onClose}>{t('取消', 'Cancel')}</button>
        {does === 'change' ? <button type="submit" className="button primary" disabled={!ready}>{t('儲存', 'Save')}</button>
          : <a className="button primary" download aria-disabled={!ready} href={look && ready ? templateFile(base, look) : undefined} onClick={() => { if (ready) window.setTimeout(onClose) }}>{t('匯出', 'Export')}</a>}</div>
    </form>
  </dialog>
}
