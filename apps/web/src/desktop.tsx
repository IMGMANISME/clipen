import { useEffect, useState } from 'react'
import { Seen } from './features'
import { bringImport, findImports, projectSizes, tidyBeside, tidyImport, tidyProject, type FoundImports, type ImportableProject, type ProjectSizes } from './api'
import { plural, t } from './i18n'

/** A newer app: `ready` when it is downloaded and Clipen can put it in place by itself. */
type AppUpdate = { version: string; ready?: boolean }

/** What the desktop app's window lets this page ask of it (desktop/app/preload.cjs); absent in a browser. */
interface DesktopWindow {
  /** Start Clipen again with an AI and a model of it (null: the AI's own setting); false when the person changed their mind. */
  changeAI(provider: string, model: string | null): Promise<boolean>
  /** Clipen itself changed to this AI: the app opens with it next time. */
  tookAI(provider: string): void
  /** Install, update or sign in to an AI on the app's own screens; this page comes back after. */
  getAI(step: 'install' | 'update' | 'sign-in', provider: string): void
  /** Ask where projects are kept, and move there; the window comes back to the home page, or to the import list. */
  changeFolder(then?: 'import'): void
  update(): Promise<AppUpdate | null>
  onUpdate(listener: (update: AppUpdate) => void): void
  getUpdate(): void
  /** Show what the app downloaded, on its own screens. */
  files(): void
  /** Prepare a report of a problem, for the person to send. */
  report(): void
}
export const desktop: DesktopWindow | null = (window as { clipenApp?: DesktopWindow }).clipenApp ?? null

const DISMISSED = 'clipen:app-update-dismissed'

/** Says a newer desktop app is out, once per version, and hands over to the window for getting it. */
export function AppUpdateBanner() {
  const [update, setUpdate] = useState<AppUpdate | null>(null)
  const [dismissed, setDismissed] = useState(() => { try { return localStorage.getItem(DISMISSED) } catch { return null } })
  useEffect(() => {
    if (!desktop) return
    let gone = false
    const show = (found: AppUpdate | null) => { if (!gone && found) setUpdate(found) }
    void desktop.update().then(show).catch(() => { /* Asked again later. */ })
    desktop.onUpdate(show)
    return () => { gone = true }
  }, [])
  if (!update || dismissed === update.version) return null
  const { version, ready } = update
  return <div className="update-banner" role="status">
    <strong>{ready ? t(`Clipen app ${version} 下載好了`, `Clipen app ${version} is ready`) : t(`Clipen app ${version} 推出了`, `Clipen app ${version} is out`)}</strong>
    <span>{t('作品都會留著。', 'Your projects stay.')}</span>
    <span className="update-banner-end">
      <button type="button" className="button secondary" onClick={() => desktop?.getUpdate()}>{ready ? t('重新打開並更新', 'Reopen and update') : t('更新', 'Update')}</button>
      <button type="button" className="rv-icon" data-tip={t('關閉', 'Dismiss')} aria-label={t('關閉', 'Dismiss')} onClick={() => {
        try { localStorage.setItem(DISMISSED, version) } catch { /* Shown again next time. */ }
        setDismissed(version)
      }}>×</button>
    </span>
  </div>
}

const errorMessage = (error: unknown) => (error instanceof Error ? error.message : String(error))
const folderName = (path: string) => path.split(/[\\/]/).filter(Boolean).pop() ?? path
const size = (bytes: number) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`)
const total = (projects: ImportableProject[], of: 'size_bytes' | 'reclaimable_bytes') => projects.reduce((sum, project) => sum + project[of], 0)
/** What stays free after an import, as projects/importing.py asks for it. */
const spare = (bytes: number) => (bytes > 200_000_000 ? 5_000_000_000 : 500_000_000)

/** Pick projects of the Clipen installed from npm and copy them into the app, one after another. */
export function ImportProjects({ csrf, onImported, onClose }: { csrf: string; onImported: () => Promise<void>; onClose: () => void }) {
  const [found, setFound] = useState<FoundImports | null>(null)
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [looking, setLooking] = useState(true)
  const [pointed, setPointed] = useState(false)
  const [copying, setCopying] = useState<string | null>(null)
  const [done, setDone] = useState<Set<string>>(new Set())
  const [error, setError] = useState<string | null>(null)
  const [tidying, setTidying] = useState(false)
  const [freed, setFreed] = useState<number | null>(null)
  const busy = looking || copying !== null || tidying

  async function look(choose: boolean) {
    setLooking(true)
    setError(null)
    try {
      const result = await findImports(csrf, choose)
      if (result === null) return // The person closed the folder dialog.
      setFound(result)
      setPointed(choose)
      const open = result.projects.filter((project) => project.problem === null)
      // Chosen for the person only when that costs nothing, or when there is just the one.
      setChosen(new Set(open.length === 1 || total(open, 'size_bytes') === 0 ? open.map((project) => project.token) : []))
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setLooking(false)
    }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void look(false) }, [])

  async function bring() {
    setError(null)
    let last: string | null = null
    for (const project of found?.projects ?? []) {
      if (!chosen.has(project.token) || done.has(project.token)) continue
      setCopying(project.token)
      try {
        await bringImport(csrf, project.token)
        last = project.token
        setDone((all) => new Set(all).add(project.token))
        setFound((before) => before && { ...before, free_bytes: before.free_bytes - project.size_bytes })
      } catch (caught) {
        setError(t(`「${project.name}」沒有匯入：${errorMessage(caught)}`, `“${project.name}” was not imported: ${errorMessage(caught)}`))
        break
      }
    }
    setCopying(null)
    if (last) await onImported()
  }

  async function tidy() {
    setTidying(true)
    setError(null)
    let bytes = 0
    for (const project of found?.projects ?? []) {
      if (!project.reclaimable_bytes) continue
      try {
        bytes += await tidyImport(csrf, project.token)
        setFound((before) => before && { ...before, projects: before.projects.map((one) => (one.token === project.token ? { ...one, reclaimable_bytes: 0 } : one)) })
      } catch (caught) {
        setError(t(`「${project.name}」：${errorMessage(caught)}`, `“${project.name}”: ${errorMessage(caught)}`))
      }
    }
    setFound((before) => before && { ...before, free_bytes: before.free_bytes + bytes })
    setFreed(bytes)
    setTidying(false)
  }

  const projects = found?.projects ?? []
  const open = projects.filter((project) => project.problem === null && !done.has(project.token))
  const waiting = open.filter((project) => chosen.has(project.token))
  const needed = total(waiting, 'size_bytes')
  const short = found !== null && waiting.length > 0 && found.free_bytes < needed + spare(needed)
  const reclaimable = total(projects, 'reclaimable_bytes')
  const state = (project: ImportableProject) => copying === project.token ? t('正在複製…', 'Copying…')
    : done.has(project.token) ? t('已匯入', 'Imported')
      : project.problem === 'imported' ? t('已在 app 裡', 'Already in the app')
        : project.problem === 'newer' ? t('需要更新的 Clipen', 'Needs a newer Clipen')
          : project.problem === 'damaged' ? t('讀不到', 'Cannot be read')
            : project.size_bytes === 0 ? t('不占空間', 'No extra space') : size(project.size_bytes)
  return <div className="rv-dialog-body import-projects">
    <h3 id="import-title">{t('匯入舊作品', 'Import projects')}</h3>
    <p>{t('複製一份進來，原本的不動。', 'Makes a copy; the originals stay.')}</p>
    {(reclaimable > 0 || freed !== null) && <div className="import-tidy" role="status">
      <p>{freed !== null && reclaimable === 0 ? t(`清出了 ${size(freed)}。`, `Freed ${size(freed)}.`)
        : tidying ? t('正在清出空間…', 'Freeing space…')
          : t(`可以清掉 ${size(reclaimable)}`, `${size(reclaimable)} can be cleared`)}</p>
      {reclaimable > 0 && <button type="button" className="button secondary" disabled={busy} onClick={() => void tidy()}>{t('清出空間', 'Free space')}</button>}
    </div>}
    {open.length > 1 && <label className="import-all">
      <input type="checkbox" checked={waiting.length === open.length} disabled={busy}
        onChange={(event) => setChosen(new Set(event.target.checked ? open.map((project) => project.token) : []))} />
      {t(`全選（${open.length} 個）`, `Select all (${open.length})`)}
    </label>}
    {projects.length > 0 && <ul className="import-list">{projects.map((project) => {
      const free = project.problem === null && !done.has(project.token)
      return <li key={project.token}><label>
        <input type="checkbox" checked={chosen.has(project.token) || done.has(project.token)} disabled={!free || busy}
          onChange={(event) => setChosen((all) => { const next = new Set(all); if (event.target.checked) next.add(project.token); else next.delete(project.token); return next })} />
        <span className="import-name"><strong>{project.name}</strong>
          <span data-tip={project.folder}>{project.problem === null && project.footage && !project.footage_here
            ? t(`找不到毛片資料夾：${project.footage}`, `Footage folder not found: ${project.footage}`)
            : t(`在 ${folderName(project.folder)}`, `In ${folderName(project.folder)}`)}</span></span>
        <span className="import-state">{state(project)}</span>
      </label></li>
    })}</ul>}
    {found && projects.length === 0 && <p role="status">{pointed
      ? t('這裡沒有作品，請選上一層。', 'No projects here. Choose the folder above.')
      : t('沒找到，請選以前放毛片的資料夾。', 'None found. Choose the folder your footage is in.')}</p>}
    {found && open.length > 0 && <div className={`import-place${short ? ' is-short' : ''}`} role="status">
      <p><span data-tip={found.place}>{t(`存到 ${found.place}`, `Saved in ${found.place}`)}</span>
        <span>{waiting.length > 0 && needed > 0 ? t(`會用掉 ${size(needed)}，這個磁碟還剩 ${size(found.free_bytes)}`, `Takes ${size(needed)}; ${size(found.free_bytes)} free on this disk`)
          : t(`這個磁碟還剩 ${size(found.free_bytes)}`, `${size(found.free_bytes)} free on this disk`)}{short && t('，放不下', '. Not enough room')}</span></p>
      <button type="button" className="button secondary" disabled={busy} onClick={() => desktop?.changeFolder('import')}>{t('換位置…', 'Change…')}</button>
    </div>}
    {looking && <p role="status">{t('正在找作品…', 'Looking for projects…')}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
    <div className="rv-row rv-dialog-actions">
      <button type="button" className="button ghost import-choose" disabled={busy} onClick={() => void look(true)}>{t('選其他資料夾…', 'Choose a folder…')}</button>
      <button type="button" className="button ghost" disabled={copying !== null || tidying} onClick={onClose}>{done.size > 0 ? t('完成', 'Done') : t('取消', 'Cancel')}</button>
      {(waiting.length > 0 || copying) && <button type="button" className="button primary" disabled={busy || short} onClick={() => void bring()}>
        {copying ? t('正在匯入…', 'Importing…') : t(`匯入 ${waiting.length} 個作品`, `Import ${waiting.length} ${plural(waiting.length, 'project', 'projects')}`)}</button>}
    </div>
  </div>
}

/** How much room each project takes, and what Clipen keeps for all of them; only what the person presses goes. */
export function ProjectSpace({ csrf, onClose }: { csrf: string; onClose: () => void }) {
  const [found, setFound] = useState<ProjectSizes | null>(null)
  const [tidying, setTidying] = useState<string | null>(null)
  const [freed, setFreed] = useState(0)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { projectSizes().then(setFound).catch((caught: unknown) => setError(errorMessage(caught))) }, [])

  /** Each by its id; what is kept beside the projects goes by no id of one. */
  async function tidy(ids: string[]) {
    setError(null)
    for (const id of ids) {
      setTidying(id)
      try {
        const bytes = await (id === BESIDE ? tidyBeside(csrf) : tidyProject(csrf, id))
        setFreed((sum) => sum + bytes)
      } catch (caught) {
        setError(errorMessage(caught))
        break
      }
    }
    // What is there now is measured again, not worked out.
    try { setFound(await projectSizes()) } catch (caught) { setError(errorMessage(caught)) }
    setTidying(null)
  }

  // What all of them share comes first: it is nobody's work, so it is where one looks for room.
  const rows = found ? [{ id: BESIDE, name: t('畫面快取', 'Picture cache'), taken: found.beside_bytes, can: found.beside_bytes },
    ...found.projects.map((one) => ({ id: one.project_id, name: one.name, taken: one.size_bytes, can: one.reclaimable_bytes })).sort((a, b) => b.taken - a.taken)] : []
  // Under a megabyte there is nothing worth pressing a button for.
  const loose = rows.filter((row) => row.can >= 1e6)
  const all = loose.reduce((sum, row) => sum + row.can, 0)
  return <div className="rv-dialog-body import-projects">
    <Seen of="clean_space" />
    <h3 id="space-title">{t('占用空間', 'Space')}</h3>
    <p>{t('毛片、作品和匯出的影片都會留著。舊版要看時會重做，要等。', 'Footage, projects and exported films stay. Older versions are made again when you watch them, which takes a while.')}</p>
    {!found && !error && <p role="status">{t('正在算大小…', 'Measuring…')}</p>}
    {found && <ul className="import-list">{rows.map((row) => <li key={row.id} className="space-row">
      <span className="import-name"><strong>{row.name}</strong>{row.id === BESIDE && <span>{t('所有作品共用', 'Shared by all projects')}</span>}</span>
      <span className="import-state">{size(row.taken)}</span>
      {loose.includes(row) ? <button type="button" className="button secondary" disabled={tidying !== null} aria-label={t(`清出「${row.name}」的 ${size(row.can)}`, `Free ${size(row.can)} in “${row.name}”`)}
        onClick={() => void tidy([row.id])}>{tidying === row.id ? t('清理中…', 'Freeing…') : t(`清出 ${size(row.can)}`, `Free ${size(row.can)}`)}</button> : <span className="space-none" />}
    </li>)}</ul>}
    {found && <p role="status">{freed > 0 && t(`清出了 ${size(freed)}。`, `Freed ${size(freed)}. `)}{t(`磁碟還剩 ${size(found.free_bytes)}。`, `${size(found.free_bytes)} free on this disk.`)}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
    <div className="rv-row rv-dialog-actions">
      <button type="button" className="button ghost" disabled={tidying !== null} onClick={onClose}>{t('關閉', 'Close')}</button>
      {loose.length > 1 && <button type="button" className="button primary" disabled={tidying !== null} onClick={() => void tidy(loose.map((row) => row.id))}>{t(`全部清出 ${size(all)}`, `Free all, ${size(all)}`)}</button>}
    </div>
  </div>
}
const BESIDE = 'beside'
