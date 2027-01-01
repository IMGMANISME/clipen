import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Seen } from './features'
import { BrandDialog, mine } from './Brand'
import { desktop, ProjectSpace } from './desktop'
import { locale, setLocale, t } from './i18n'
import { setLook, useLook } from './look'
import { Pop } from './Pop'
import { showShortcuts } from './Shortcuts'
import { SkillVersionButton } from './SkillVersion'
import { GitHubLink } from './StarAsk'
import { StudioIcon } from './StudioIcon'
import { modelInUse, modelsOf, programOf, useAI } from './useAI'
import { UsageDataButton } from './UsageData'
import type { useUsageData } from './UsageData'
import { unread, WhatsNewButton } from './WhatsNew'
import type { UpdateStatus } from './api'

function Choice<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: readonly (readonly [T, string])[]; onChange: (value: T) => void }) {
  return <Row label={label}><span className="prefs-choice" role="group" aria-label={label}>{options.map(([one, name]) =>
    <button key={one} type="button" aria-pressed={one === value} onClick={() => onChange(one)}>{name}</button>)}</span></Row>
}
const Row = ({ label, children }: { label: string; children: ReactNode }) => <div className="prefs-row"><span>{label}</span>{children}</div>

/** What has nothing to do with the page at hand: how Clipen looks, what it keeps, and what it is. On every page, at the right end. */
export function Preferences({ csrf, trial, updates, usage }: { csrf: string; trial: boolean; updates: UpdateStatus | null; usage: ReturnType<typeof useUsageData> }) {
  const [space, setSpace] = useState(false)
  const [brand, setBrand] = useState(false)
  return <>
    <Pop end width={360} className={`ai-chip is-icon${unread(updates) ? ' is-new' : ''}`} panelClass="prefs" label={t('偏好設定', 'Preferences')} tip={t('偏好設定', 'Preferences')} face={<StudioIcon name="gear" size={18} />}>
      {(close) => <Panel csrf={csrf} trial={trial} updates={updates} usage={usage} onSpace={() => { close(false); setSpace(true) }} onBrand={() => { close(false); setBrand(true) }} onShortcuts={() => { close(false); showShortcuts() }} />}
    </Pop>
    {space && <SpaceDialog csrf={csrf} onClose={() => setSpace(false)} />}
    {brand && <BrandDialog csrf={csrf} onClose={() => setBrand(false)} />}
  </>
}

function Panel({ csrf, trial, updates, usage, onSpace, onBrand, onShortcuts }: { csrf: string; trial: boolean; updates: UpdateStatus | null; usage: ReturnType<typeof useUsageData>; onSpace: () => void; onBrand: () => void; onShortcuts: () => void }) {
  const look = useLook(), view = t('查看', 'View')
  return <>
    <h3>{t('偏好設定', 'Preferences')}</h3>
    <Seen of="light_mode" />
    <Choice label={t('外觀', 'Look')} value={look} onChange={setLook} options={[['light', t('淺色', 'Light')], ['dark', t('深色', 'Dark')], ['system', t('跟系統', 'System')]] as const} />
    <Choice label={t('語言', 'Language')} value={locale} onChange={setLocale} options={[['zh-TW', '中文'], ['en', 'EN']] as const} />
    <OwnSettings />
    <Row label={t('快捷鍵', 'Shortcuts')}><button type="button" className="version-label" aria-label={t('快捷鍵', 'Shortcuts')} onClick={onShortcuts}><StudioIcon name="chevron" size={14} /></button></Row>
    <Row label={mine()}><button type="button" className="version-label" onClick={onBrand}>{view}<StudioIcon name="chevron" size={14} /></button></Row>
    <Row label={t('占用空間', 'Space')}><button type="button" className="version-label" onClick={onSpace}>{view}<StudioIcon name="chevron" size={14} /></button></Row>
    {usage.state && <Row label={t('使用資料', 'Usage data')}><UsageDataButton csrf={csrf} usage={usage} /></Row>}
    <Row label={t('版本', 'Version')}><WhatsNewButton status={updates} /></Row>
    {trial && <Row label={t('剪輯 Skill', 'Editing Skills')}><SkillVersionButton csrf={csrf} /></Row>}
    {desktop && <Row label={t('資料位置', 'Data location')}><button type="button" className="version-label" onClick={() => desktop?.changeFolder()}>{t('換位置', 'Change')}<StudioIcon name="chevron" size={14} /></button></Row>}
    <Row label="GitHub"><GitHubLink /></Row>
  </>
}

/** The model and the level the AI's own program is set to, in place of ones chosen here. */
function OwnSettings() {
  const ai = useAI()
  const { watch } = ai
  useEffect(() => watch(), [watch])
  if (!ai.ready || !ai.account) return null
  const own = !ai.account.selected_model && !ai.account.selected_effort
  const busy = ai.saving || ai.locked !== false
  const label = t(`沿用 ${programOf(ai.name)} 的設定`, `Use ${programOf(ai.name)}'s settings`)
  async function turn() {
    if (busy) return
    if (own) {
      const now = modelInUse(ai.account) ?? modelsOf(ai.account)[0]
      if (now) await ai.chooseModel(now.id)
      return
    }
    await ai.chooseModel(null)
    if (ai.account?.selected_effort) await ai.chooseEffort(null)
  }
  return <Row label={label}><button type="button" role="switch" className="prefs-switch" aria-checked={own} aria-label={label} aria-disabled={busy || undefined}
    data-tip={ai.locked ? t('剪完才能換', 'Change it when the AI finishes') : undefined} onClick={() => void turn()}><i aria-hidden="true" /></button></Row>
}

/** How much room everything takes, and the buttons that make some. */
export function SpaceDialog({ csrf, onClose }: { csrf: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { if (dialog.current && !dialog.current.open) dialog.current.showModal() }, [])
  return <dialog ref={dialog} className="rv-dialog" aria-labelledby="space-title" onClose={onClose}
    onClick={(event) => { if (event.target === event.currentTarget) onClose() }}><ProjectSpace csrf={csrf} onClose={onClose} /></dialog>
}
