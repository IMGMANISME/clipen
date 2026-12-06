import { t } from './i18n'
import { useEffect, useId, useState } from 'react'
import { getSkillLibrary, importSkill, removeSkill } from './api'
import type { LibrarySkill } from './api'
import { StudioIcon } from './StudioIcon'

/** The user's own editing templates; built on custom skills, shown without technical detail. */
export function SkillLibrary({ csrf }: { csrf: string }) {
  const id = useId()
  const [library, setLibrary] = useState<LibrarySkill[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [added, setAdded] = useState<string | null>(null)
  const [confirming, setConfirming] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  useEffect(() => {
    let disposed = false
    void getSkillLibrary().then((entries) => { if (!disposed) { setLibrary(entries); setError(null) } })
      .catch((caught) => { if (!disposed) setError(caught instanceof Error ? caught.message : t('無法讀取剪輯樣板。', 'Could not read the templates.')) })
      .finally(() => { if (!disposed) setLoading(false) })
    return () => { disposed = true }
  }, [version])
  const refresh = () => setVersion((value) => value + 1)

  async function add() {
    setBusy(true); setError(null); setAdded(null)
    try {
      const template = await importSkill(csrf)
      if (template) { setAdded(template.name); refresh() }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t('無法加入這個樣板。', 'Could not add this template.'))
    } finally { setBusy(false) }
  }

  async function remove(skillId: string) {
    setBusy(true); setError(null)
    try { await removeSkill(csrf, skillId); setConfirming(null); setAdded(null); refresh() }
    catch (caught) { setError(caught instanceof Error ? caught.message : t('無法移除這個樣板。', 'Could not remove this template.')) }
    finally { setBusy(false) }
  }

  return <section className="skill-library" aria-labelledby={`${id}-title`}>
    <div className="section-title-row">
      <div><h2 id={`${id}-title`}>{t('我的剪輯樣板', 'My templates')}</h2><p>{t('除了內建的節目樣板，也可以加入別人分享或自己做的樣板與剪輯 Skill。樣板決定一整支片的做法，一支片選一個；剪輯 Skill 是一種手法或風格，可以疊好幾個在任何樣板上。', 'Besides the built-in ones, add templates and editing Skills others shared or you made yourself. A template shapes a whole film, one per film; an editing Skill is a technique or look, and several can stack on any template.')}</p></div>
      <button type="button" className="button secondary" disabled={busy} onClick={() => void add()}>
        <StudioIcon name="plus" />{busy ? t('請選擇樣板資料夾…', 'Choose the template folder…') : t('加入樣板', 'Add template')}
      </button>
    </div>
    {error && <p className="inline-message error" role="alert">{error}</p>}
    {added && <p className="inline-message success" role="status">{t(`已加入「${added}」，製作影片時就能選用。`, `Added “${added}”. Choose it when you make a film.`)}</p>}
    {!loading && library.length > 0 && <div className="skill-grid">{library.map((template) => template.state === 'ready'
      ? <article className="skill-card" key={template.skill_id}>
        <h3>{template.name}</h3>
        <p><span className="skill-kind">{template.binding.kind === 'editing' ? t('剪輯 Skill', 'Editing Skill') : t('樣板', 'Template')}</span>{template.description}</p>
        {confirming === template.skill_id
          ? <div className="skill-confirm" role="alert"><p>{t(`移除「${template.name}」？已經用它做的影片不受影響。`, `Remove “${template.name}”? Films already made with it are not affected.`)}</p>
            <button type="button" className="button secondary" disabled={busy} onClick={() => setConfirming(null)}>{t('取消', 'Cancel')}</button>
            <button type="button" className="button danger" disabled={busy} onClick={() => void remove(template.skill_id)}>{t('移除', 'Remove')}</button></div>
          : <div className="skill-actions"><button type="button" className="button ghost" disabled={busy} onClick={() => setConfirming(template.skill_id)}>{t('移除', 'Remove')}</button></div>}
      </article>
      : <article className="skill-card is-invalid" key={template.skill_id}>
        <h3>{t('無法使用的樣板', 'Templates that cannot be used')}</h3>
        <p>{template.error}</p>
        <div className="skill-actions"><button type="button" className="button ghost" disabled={busy} onClick={() => void remove(template.skill_id)}>{t('移除', 'Remove')}</button></div>
      </article>)}</div>}
  </section>
}
