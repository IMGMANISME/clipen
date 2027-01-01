import { t } from './i18n'
import { useState } from 'react'
import type { ComponentLook, FontChoice } from './api'
import { useUnsaved } from './unsaved'

type Change = { fonts: Record<string, string>; colors: Record<string, string> }
type Props = { looks: ComponentLook[]; fonts: FontChoice[]; disabled: boolean; onSave: (lookId: string, change: Change) => Promise<boolean> }

/** The looks graphics share: change a look's typefaces or colours and every graphic of that kind follows. */
export function ComponentLooks({ looks, fonts, disabled, onSave }: Props) {
  const [drafts, setDrafts] = useState<Record<string, Change>>({})
  const [saving, setSaving] = useState('')
  const changes = Object.entries(drafts).filter(([, draft]) => Object.keys(draft.fonts).length + Object.keys(draft.colors).length > 0)
  async function save(lookId: string, draft: Change): Promise<boolean> {
    setSaving(lookId)
    const ok = await onSave(lookId, draft)
    setSaving('')
    if (ok) setDrafts((all) => { const { [lookId]: _, ...rest } = all; return rest })
    return ok
  }
  const [first] = changes
  useUnsaved('looks', first ? {
    label: t('畫面效果的外觀', 'The look of the graphics'), pending: Boolean(saving),
    // One look here; the rest are asked for again until none is left.
    save: () => (disabled ? Promise.resolve(false) : save(...first)),
  } : null)
  if (!looks.length) return <p className="rv-looks-empty">{t('較早的作品沒有外觀，要請 AI 重做', 'Older films have no looks; ask the AI to redo them')}</p>
  return <div className="rv-looks">
    <p className="rv-looks-intro">{t('用同一套的會一起換', 'Everything with this look changes together')}</p>
    {looks.map((look) => {
      const draft = drafts[look.look_id] ?? { fonts: {}, colors: {} }
      const dirty = Object.keys(draft.fonts).length + Object.keys(draft.colors).length > 0
      const set = (next: Change) => setDrafts((all) => ({ ...all, [look.look_id]: next }))
      return <section key={look.look_id} className="rv-look" aria-label={t(`${look.name}外觀`, `${look.name} look`)}>
        <header><strong>{look.name}</strong>{look.used_by ? <span>{t(`${look.used_by} 個`, `${look.used_by}`)}</span> : null}</header>
        {look.fonts.map((font) => {
          const family = draft.fonts[font.key] ?? font.family
          return <label key={font.key} className="rv-look-font">{font.label}
            <select value={family} disabled={disabled} style={{ fontFamily: `"${family}", "PingFang TC", "Microsoft JhengHei", sans-serif` }}
              onChange={(e) => {
                const { [font.key]: _, ...rest } = draft.fonts
                set({ ...draft, fonts: e.target.value === font.family ? rest : { ...rest, [font.key]: e.target.value } })
              }}>
              {fonts.map((choice) => <option key={choice.family} value={choice.family}>{choice.label}</option>)}
            </select></label>
        })}
        {look.colors.length > 0 && <div className="rv-colors" role="group" aria-label={t(`${look.name}的顏色`, `${look.name} colours`)}>
          {look.colors.map((color) => {
            const value = draft.colors[color.key] ?? color.value
            return <label key={color.key} className="rv-swatch" data-tip={color.label}>
              <input type="color" value={value} disabled={disabled} aria-label={color.label}
                onChange={(e) => {
                  const { [color.key]: _, ...rest } = draft.colors
                  set({ ...draft, colors: e.target.value.toLowerCase() === color.value ? rest : { ...rest, [color.key]: e.target.value.toLowerCase() } })
                }} />
              <span style={{ background: value }} />{color.label}</label>
          })}
        </div>}
        {dirty && <div className="rv-row">
          <button type="button" className="button primary" disabled={disabled || Boolean(saving)} onClick={() => void save(look.look_id, draft)}>{saving === look.look_id ? t('套用中…', 'Applying…') : t('套用', 'Apply')}</button>
          <button type="button" className="button ghost" disabled={Boolean(saving)} onClick={() => set({ fonts: {}, colors: {} })}>{t('取消', 'Cancel')}</button>
        </div>}
      </section>
    })}
  </div>
}
