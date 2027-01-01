import { intl, intlFor, localized, t, useLocale } from './i18n'
import { AIProvider, QuotaButton } from './AI'
import { Pop, listKeys } from './Pop'
import { Preferences, SpaceDialog } from './Preferences'
import { IconButton } from './Tip'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ProductionSection } from './ProductionSection'
import type { FormEvent, ReactNode } from 'react'
import {
  ApiError,
  connectLocalSession,
  createProject,
  deleteProject,
  cancelInventory,
  getInventory,
  getInventoryItems,
  getProject,
  getStatus,
  lookAtAI,
  listProjects,
  getWorkspaceLocation,
  removeDirectory,
  saveDirectory,
  closeDirectoryPicker,
  selectDirectory,
  startInventory,
  updateProjectDetails,
} from './api'
import type {
  WorkspaceLocation,
  DirectoryRole,
  InventoryItemsPage,
  InventoryRun,
  InventorySummary,
  Project,
  StatusPayload,
} from './api'
import { StudioIcon, type StudioIconName } from './StudioIcon'
import { usedFeature } from './features'
import { useLook } from './look'
import { UsageNotice, useUsageData } from './UsageData'
import { BrandMark } from './BrandMark'
import { UpdateBanner } from './WhatsNew'
import { AppUpdateBanner, desktop, ImportProjects } from './desktop'
import { useUpdates } from './useUpdates'
import { AddFootage } from './AddFootage'
import { Footage } from './Footage'
import './index.css'
import './home.css'
import './footage.css'
import './edit.css'
import './musicFinds.css'
import { ProviderContext } from './providerContext'
import { BuiltInTemplates } from './BuiltInTemplates'
import { keepTemplateChoice, storedTemplateChoice } from './templateChoice'
import type { TemplateChoice } from './templateChoice'
import { clock } from './reviewModel'
import { hasUnsaved, leaveSafely, useUnsaved } from './unsaved'
import { HoverFilm } from './HoverFilm'
import { footageIsBack } from './footageBack'
import { turnPage } from './motion'
import { Shortcuts } from './Shortcuts'
import { UnsavedDialog } from './UnsavedDialog'
import { type Told } from './Silence'
import { knownTrouble } from './Trouble'
import { Unreadable } from './Unreadable'

type ApplicationState =
  | { kind: 'connecting' }
  | { kind: 'failed'; message: string; serverUnavailable: boolean; told: Told | null }
  | { kind: 'ready'; status: StatusPayload; projects: Project[] }

type WorkspaceStage = 'materials' | 'production'

type ProductionView = 'edit' | 'new'
/** The project's tabs never change: footage, setup and review are there from the start; review opens once a film is begun. */
const stages: Array<{ id: WorkspaceStage | ProductionView; label: string; icon: StudioIconName; needsFilm?: boolean }> = localized(() => [
  { id: 'materials', label: t('素材', 'Media'), icon: 'folder' },
  { id: 'new', label: t('設定', 'Settings'), icon: 'sliders' },
  { id: 'edit', label: t('剪輯', 'Edit'), icon: 'film', needsFilm: true },
])

function projectFromUrl(): string | null {
  return new URLSearchParams(window.location.search).get('project')
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : t('沒有成功，請再試一次', 'That did not work; try again')
}

/** When something was: the hour while it was today, the day before that. */
function whenText(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return t('最近更新', 'Recently')
  const midnight = new Date().setHours(0, 0, 0, 0)
  if (date.getTime() >= midnight) return t('今天 ', 'Today ') + date.toLocaleTimeString(intl, { hour12: false, hour: '2-digit', minute: '2-digit' })
  if (date.getTime() >= midnight - 86_400_000) return t('昨天', 'Yesterday')
  return date.toLocaleDateString(intl, { ...(date.getFullYear() === new Date().getFullYear() ? {} : { year: 'numeric' }), month: 'short', day: 'numeric' })
}

function CreateProjectPanel({
  csrf,
  template,
  onCreated,
  onCancel,
}: {
  csrf: string
  template: string | null
  onCreated: (project: Project) => void
  onCancel: () => void
}) {
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Left empty, the project is named after its template and the day, so the button always works.
  const today = new Intl.DateTimeFormat(intl, { month: 'numeric', day: 'numeric' }).format(new Date())
  const fallbackName = `${template ?? t('新作品', 'New project')} ${today}`

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      onCreated(await createProject(csrf, name.trim() || fallbackName))
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="rv-dialog-body create-dialog-body" onSubmit={submit}>
      <h3 id="create-title">{template ?? t('建立作品', 'New project')}</h3>
      <label htmlFor="create-project-name">{t('作品名稱', 'Project name')}</label>
      <input
        id="create-project-name"
        type="text"
        autoFocus
        maxLength={120}
        placeholder={t(`預設：${fallbackName}`, `Default: ${fallbackName}`)}
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="rv-row rv-dialog-actions">
        <button type="button" className="button ghost" onClick={onCancel} disabled={busy}>{t('取消', 'Cancel')}</button>
        <button type="submit" className="button primary" disabled={busy}>
          {busy ? t('正在建立…', 'Creating…') : t('建立作品', 'New project')}
        </button>
      </div>
    </form>
  )
}

function ProjectHome({
  making,
  onMaking,
  projects,
  csrf,
  onProjects,
  onOpen,
}: {
  /** Come here from a film to make another: what names it is open at once, and then no more. */
  making: boolean
  onMaking: () => void
  projects: Project[]
  csrf: string
  onProjects: (projects: Project[]) => void
  onOpen: (project: Project) => void
}) {
  const lang = useLocale()
  const [creating, setCreating] = useState(making)
  useEffect(() => { if (making) onMaking() }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const [template, setTemplate] = useState<(TemplateChoice & { name: string }) | null>(null)
  const [query, setQuery] = useState('')
  const [sortBy, setSortBy] = useState<'recent' | 'created' | 'name' | 'duration'>('recent')
  const [searching, setSearching] = useState(false)
  const [renaming, setRenaming] = useState<Project | null>(null)
  const [renameText, setRenameText] = useState('')
  const [deleting, setDeleting] = useState<Project | null>(null)
  const [deleteConfirm, setDeleteConfirm] = useState('')
  const [actionBusy, setActionBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)
  const renameDialog = useRef<HTMLDialogElement>(null)
  const deleteDialog = useRef<HTMLDialogElement>(null)
  const createDialog = useRef<HTMLDialogElement>(null)
  const importDialog = useRef<HTMLDialogElement>(null)
  // The desktop app's own menu opens the home page asking for this.
  const [importing, setImporting] = useState(() => desktop !== null && new URLSearchParams(window.location.search).has('import'))
  useEffect(() => { if (new URLSearchParams(window.location.search).has('import')) window.history.replaceState(null, '', window.location.pathname) }, [])
  const [weighing, setWeighing] = useState(false)
  useEffect(() => {
    const dialog = importDialog.current
    if (!dialog) return
    if (importing && !dialog.open) dialog.showModal()
    if (!importing && dialog.open) dialog.close()
  }, [importing])
  // Projects belong to the folder Clipen was started from; say which, and where else projects are.
  const [location, setLocation] = useState<WorkspaceLocation | null>(null)
  useEffect(() => {
    let disposed = false
    void getWorkspaceLocation().then((value) => { if (!disposed) setLocation(value) }).catch(() => { /* The list still shows. */ })
    return () => { disposed = true }
  }, [])
  useEffect(() => {
    const dialog = renameDialog.current
    if (!dialog) return
    if (renaming && !dialog.open) dialog.showModal()
    if (!renaming && dialog.open) dialog.close()
  }, [renaming])
  useEffect(() => {
    const dialog = deleteDialog.current
    if (!dialog) return
    if (deleting && !dialog.open) dialog.showModal()
    if (!deleting && dialog.open) dialog.close()
  }, [deleting])
  useEffect(() => {
    const dialog = createDialog.current
    if (!dialog) return
    if (creating && !dialog.open) dialog.showModal()
    if (!creating && dialog.open) dialog.close()
  }, [creating])
  useEffect(() => {
    if (!toast) return
    const timer = window.setTimeout(() => setToast(null), 4000)
    return () => window.clearTimeout(timer)
  }, [toast])
  const folderName = (path: string) => path.split(/[\\/]/).filter(Boolean).pop() ?? path
  // The app always keeps projects in a folder called Clipen App, so the one above it says which.
  const placeName = (path: string) => (desktop ? path.split(/[\\/]/).filter(Boolean).slice(-2).join(' › ') : folderName(path))

  const visibleProjects = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase()
    const filtered = needle
      ? projects.filter((project) => [project.name, project.standing?.template_name ?? '', project.brief].join(' ').toLocaleLowerCase().includes(needle))
      : projects
    const list = [...filtered]
    if (sortBy === 'created') list.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
    else if (sortBy === 'name') list.sort((a, b) => a.name.localeCompare(b.name, intlFor(lang)))
    else if (sortBy === 'duration') list.sort((a, b) => (b.standing?.duration_seconds ?? -1) - (a.standing?.duration_seconds ?? -1))
    else list.sort((a, b) => Date.parse(b.last_activity_at ?? b.updated_at) - Date.parse(a.last_activity_at ?? a.updated_at))
    return list
  }, [projects, query, sortBy, lang])

  function create(choice: (TemplateChoice & { name: string }) | null) {
    setTemplate(choice)
    setCreating(true)
    window.scrollTo({ top: 0 })
  }

  function created(project: Project) {
    if (template) keepTemplateChoice(project.project_id, template)
    onProjects([project, ...projects.filter((item) => item.project_id !== project.project_id)])
    onOpen(project)
  }

  function openRename(project: Project) {
    setActionError(null)
    setRenameText(project.name)
    setRenaming(project)
  }

  function openDelete(project: Project) {
    setActionError(null)
    setDeleteConfirm('')
    setDeleting(project)
  }

  async function confirmRename(event: FormEvent) {
    event.preventDefault()
    if (!renaming || actionBusy) return
    const nextName = renameText.trim()
    if (!nextName || nextName === renaming.name) return
    setActionBusy(true)
    setActionError(null)
    try {
      const updated = await updateProjectDetails(csrf, renaming, nextName, renaming.brief)
      const merged: Project = { ...updated, standing: renaming.standing, last_activity_at: updated.last_activity_at ?? renaming.last_activity_at }
      onProjects(projects.map((item) => (item.project_id === merged.project_id ? merged : item)))
      setRenaming(null)
      setToast(t('已改名', 'Renamed'))
    } catch (caught) {
      setActionError(errorMessage(caught))
    } finally {
      setActionBusy(false)
    }
  }

  async function duplicateProject(project: Project) {
    if (actionBusy) return
    setActionBusy(true)
    try {
      const suffix = t('（副本）', ' (copy)')
      const copyName = `${project.name.slice(0, Math.max(1, 120 - suffix.length))}${suffix}`
      let copy = await createProject(csrf, copyName)
      if (project.brief.trim()) {
        copy = await updateProjectDetails(csrf, copy, copyName, project.brief)
      }
      const savedChoice = storedTemplateChoice(project.project_id)
      if (savedChoice) keepTemplateChoice(copy.project_id, savedChoice)
      try {
        onProjects(await listProjects())
      } catch {
        onProjects([copy, ...projects])
      }
      setToast(t('已複製，請重選素材資料夾', 'Duplicated; choose its footage folder'))
    } catch (caught) {
      setToast(errorMessage(caught))
    } finally {
      setActionBusy(false)
    }
  }

  function copyPath(path: string) {
    void navigator.clipboard?.writeText(path).then(() => setToast(t('已複製路徑。', 'Path copied.'))).catch(() => setToast(t('複製不了，請手動選取', 'Could not copy; select it by hand')))
  }

  async function confirmDelete(event: FormEvent) {
    event.preventDefault()
    if (!deleting || actionBusy || deleteConfirm !== deleting.name) return
    setActionBusy(true)
    setActionError(null)
    try {
      const removedId = await deleteProject(csrf, deleting, deleteConfirm)
      onProjects(projects.filter((item) => item.project_id !== removedId))
      setDeleting(null)
      setToast(t('已刪除', 'Deleted'))
    } catch (caught) {
      setActionError(errorMessage(caught))
    } finally {
      setActionBusy(false)
    }
  }

  return (
    <main className={projects.length === 0 ? 'works-main is-empty' : 'works-main'}>
      <Unreadable others={projects.length > 0} />
      {projects.length === 0 ? (
        <section className="works-empty" aria-labelledby="empty-title">
          <img src="/favicon.svg" alt="" width={48} height={48} />
          <h1 id="empty-title">{t('把素材丟進來，AI 幫你剪第一版', 'Drop your footage in, and AI cuts your first version')}</h1>
          <div>
            <button className="button primary" onClick={() => create(null)}>{t('建立第一個作品', 'Create your first project')}</button>
            {desktop && <button className="button secondary" onClick={() => setImporting(true)}>{t('匯入舊作品', 'Import projects')}</button>}
          </div>
        </section>
      ) : (
        <header className="works-bar">
          <h1>{t('作品', 'Projects')}</h1><span className="works-count">{projects.length}</span>
          <div className="works-tools">
            {searching || query ? <input type="search" className="works-search" autoFocus aria-label={t('搜尋', 'Search')} placeholder={t('搜尋', 'Search')} value={query}
              onChange={(event) => setQuery(event.target.value)} onBlur={() => setSearching(false)}
              onKeyDown={(event) => { if (event.key === 'Escape') { setQuery(''); setSearching(false) } }} />
              : <IconButton tone="ghost" icon="search" label={t('搜尋', 'Search')} onClick={() => setSearching(true)} />}
            <Pop end width={190} className="ai-chip is-icon" label={t('排序', 'Sort')} tip={t('排序', 'Sort')} face={<StudioIcon name="sort" size={16} />}>
              {(close) => <div className="ai-list" role="listbox" aria-label={t('排序', 'Sort')} onKeyDown={listKeys}>
                {([['recent', t('最近活動', 'Recent activity')], ['created', t('建立時間', 'Date created')], ['name', t('名稱 A–Z', 'Name A–Z')], ['duration', t('片長由長到短', 'Longest first')]] as const).map(([key, label]) =>
                  <button key={key} type="button" role="option" aria-selected={sortBy === key} onClick={() => { setSortBy(key); close() }}><span>{label}</span>{sortBy === key && <StudioIcon name="check" size={16} />}</button>)}
              </div>}
            </Pop>
            <Pop end width={250} className="ai-chip is-icon" label={t('更多', 'More')} tip={t('更多', 'More')} face={<StudioIcon name="more" size={16} />}>
              {(close) => <div className="pop-menu" role="menu" onKeyDown={(event) => listKeys(event, '[role="menuitem"]')}>
                {desktop && <button type="button" role="menuitem" onClick={() => { close(false); setImporting(true) }}>{t('匯入舊作品', 'Import projects')}</button>}
                <button type="button" role="menuitem" onClick={() => { close(false); setWeighing(true) }}>{t('占用空間', 'Space')}</button>
                {location && <button type="button" role="menuitem" data-tip={location.path} onClick={() => { close(false); if (desktop) desktop.changeFolder(); else copyPath(location.path) }}>
                  <span>{desktop ? t('換作品位置', 'Move projects') : t('複製作品位置', 'Copy location')}</span><small>{placeName(location.path)}</small></button>}
              </div>}
            </Pop>
            <button className="button primary" onClick={() => create(null)}><StudioIcon name="plus" size={14} />{t('建立作品', 'New project')}</button>
          </div>
        </header>
      )}
      {projects.length === 0 && location && location.others.length > 0 && (
        // Clipen opens the folder it was started in, so another location is reached by starting it there.
        <section className="works-elsewhere" role="status" aria-labelledby="other-locations-title">
          <h2 id="other-locations-title" data-tip={t('先關掉 Clipen，再到那個資料夾重新啟動', 'Quit Clipen and start it again in that folder')}>{t('其他資料位置還有作品', 'Projects in other locations')}</h2>
          <ul>{location.others.slice(0, 3).map((other) => (
            <li key={other.path}>
              <strong data-tip={other.path}>{folderName(other.path) || other.path}</strong>
              <span>{t(`${other.project_count}`, `${other.project_count}`)}</span>
              <button type="button" className="button secondary" onClick={() => copyPath(other.path)}>{t('複製路徑', 'Copy path')}</button>
            </li>
          ))}</ul>
        </section>
      )}

      {projects.length > 0 && (visibleProjects.length === 0 ? (
        <div className="works-none">
          <p>{t('沒有符合的作品', 'No matching projects')}</p>
          <button type="button" className="button secondary" onClick={() => setQuery('')}>{t('清除搜尋', 'Clear search')}</button>
        </div>
      ) : (
        <div className="works-grid">
          {visibleProjects.map((project) => (
            <article className="work" data-plays data-project={project.project_id} key={project.project_id}>
              <button type="button" className="work-open" onClick={() => onOpen(project)}>
                <ProjectCover
                  projectId={project.project_id}
                  version={project.last_activity_at ?? project.updated_at}
                  durationSeconds={project.standing?.duration_seconds}
                  film={project.standing?.film_url}
                />
                <strong>{project.name}</strong>
                <ProjectStanding project={project} />
              </button>
              <Pop end width={132} className="ai-chip is-icon work-more" disabled={actionBusy} label={t(`更多操作：${project.name}`, `More actions for ${project.name}`)} face={<StudioIcon name="more" size={16} />}>
                {(close) => <div className="pop-icons" role="menu">
                  <IconButton tone="ghost" icon="edit" role="menuitem" label={t('改名', 'Rename')} onClick={() => { close(false); openRename(project) }} />
                  <IconButton tone="ghost" icon="copy" role="menuitem" label={t('複製', 'Duplicate')} onClick={() => { close(false); void duplicateProject(project) }} />
                  <IconButton tone="ghost" icon="trash" role="menuitem" className="is-danger" label={t('刪除', 'Delete')} onClick={() => { close(false); openDelete(project) }} />
                </div>}
              </Pop>
            </article>
          ))}
        </div>
      ))}

      {toast && <p className="rv-toast" role="status">{toast}</p>}

      <dialog ref={createDialog} className="rv-dialog" aria-labelledby="create-title"
        onClose={() => setCreating(false)} onClick={(event) => { if (event.target === event.currentTarget) setCreating(false) }}>
        {creating && (
          <CreateProjectPanel
            csrf={csrf}
            template={template?.name ?? null}
            onCreated={created}
            onCancel={() => setCreating(false)}
          />
        )}
      </dialog>

      {desktop && <dialog ref={importDialog} className="rv-dialog" aria-labelledby="import-title" onClose={() => setImporting(false)}>
        {importing && <ImportProjects csrf={csrf} onClose={() => setImporting(false)} onImported={async () => { onProjects(await listProjects()) }} />}
      </dialog>}

      {weighing && <SpaceDialog csrf={csrf} onClose={() => setWeighing(false)} />}

      <dialog ref={renameDialog} className="rv-dialog" aria-label={t('修改作品名稱', 'Rename project')}
        onClose={() => setRenaming(null)} onClick={(event) => { if (event.target === event.currentTarget && !actionBusy) setRenaming(null) }}>
        {renaming && (
          <form className="rv-dialog-body" onSubmit={confirmRename}>
            <h3>{t('修改作品名稱', 'Rename project')}</h3>
            <label htmlFor="rename-project-input">{t('作品名稱', 'Project name')}</label>
            <input
              id="rename-project-input"
              autoFocus
              maxLength={120}
              value={renameText}
              disabled={actionBusy}
              onChange={(event) => setRenameText(event.target.value)}
            />
            {actionError && <p className="form-error" role="alert">{actionError}</p>}
            <div className="rv-row rv-dialog-actions">
              <button type="button" className="button ghost" disabled={actionBusy} onClick={() => setRenaming(null)}>{t('取消', 'Cancel')}</button>
              <button type="submit" className="button primary" disabled={actionBusy || !renameText.trim() || renameText.trim() === renaming.name}>
                {actionBusy ? t('儲存中…', 'Saving…') : t('儲存名稱', 'Save name')}
              </button>
            </div>
          </form>
        )}
      </dialog>

      <dialog ref={deleteDialog} className="rv-dialog" aria-label={t('刪除作品', 'Delete project')}
        onClose={() => setDeleting(null)} onClick={(event) => { if (event.target === event.currentTarget && !actionBusy) setDeleting(null) }}>
        {deleting && (
          <form className="rv-dialog-body" onSubmit={confirmDelete}>
            <h3>{t(`刪除作品「${deleting.name}」？`, `Delete “${deleting.name}”?`)}</h3>
            <p>{t('草稿、時間軸和預覽會刪掉，救不回來。毛片不會動到。', 'Its draft, timeline and previews go for good. Your footage is not touched.')}</p>
            <label htmlFor="home-delete-confirm">{t(`輸入「${deleting.name}」確認`, `Type “${deleting.name}” to confirm`)}</label>
            <input
              id="home-delete-confirm"
              autoFocus
              value={deleteConfirm}
              disabled={actionBusy}
              placeholder={deleting.name}
              onChange={(event) => setDeleteConfirm(event.target.value)}
            />
            {actionError && <p className="form-error" role="alert">{actionError}</p>}
            <div className="rv-row rv-dialog-actions">
              <button type="button" className="button ghost" disabled={actionBusy} onClick={() => setDeleting(null)}>{t('取消', 'Cancel')}</button>
              <button type="submit" className="button danger" disabled={actionBusy || deleteConfirm !== deleting.name}>
                {actionBusy ? t('正在刪除…', 'Deleting…') : t('永久刪除', 'Delete for good')}
              </button>
            </div>
          </form>
        )}
      </dialog>

      {!creating && <BuiltInTemplates key={projects.length === 0 ? 'empty' : 'list'} defaultOpen={projects.length === 0} onStart={create} />}
    </main>
  )
}

/** Whether the project has a film to watch, one being made, or none yet. */
function filmStanding(project: Project): 'none' | 'working' | 'ready' {
  const run = project.standing?.production
  if (run && ['queued', 'running'].includes(run.state)) return 'working'
  return project.standing?.has_finished_film || run?.state === 'succeeded' ? 'ready' : 'none'
}

/** Under a project's name: what it waits for or what is being done, and otherwise when it was last touched. */
function ProjectStanding({ project }: { project: Project }) {
  const run = project.standing?.production
  const hasSource = project.directories.some((directory) => directory.role === 'source')
  const [tone, text] = !hasSource ? ['', t('還沒選素材', 'No footage yet')]
    : !run && !project.standing?.footage_checked ? ['', t('還沒檢查', 'Not checked yet')]
      : !run ? ['', t('可以開始', 'Ready to cut')]
        : ['queued', 'running'].includes(run.state) ? ['is-active', t('AI 製作中', 'AI at work')]
          : run.state === 'succeeded' ? ['', whenText(project.last_activity_at ?? project.updated_at)]
            : run.error_code === 'waiting_sample' ? ['is-asking', t('樣片等你看', 'Sample to watch')]
              : run.error_code === 'waiting_question' ? ['is-asking', t('等你回答', 'Waiting for you')]
                : run.state === 'cancelled' ? ['', t('已停止', 'Stopped')]
                  : run.error_code === 'provider_usage_limit' ? ['is-asking', t('額度用完', 'Usage limit reached')]
                    : ['is-asking', ['delivery_blocked', 'provider_stopped_early'].includes(run.error_code ?? '') ? t('要確認', 'Needs a look') : t('沒做完', 'Not finished')]
  return <span className={`work-standing ${tone}`}>{text}</span>
}

/** A still from the project's own film or footage; the film icon stands in until one exists. */
function ProjectCover({ projectId, version, durationSeconds, film }: { projectId: string; version: string; durationSeconds?: number; film?: string }) {
  const [failed, setFailed] = useState<string | null>(null)
  const showStill = failed !== version
  return (
    <span className="work-cover" aria-hidden="true">
      {showStill
        ? <img src={`/api/projects/${projectId}/cover?v=${encodeURIComponent(version)}`} alt="" loading="lazy" onError={() => setFailed(version)} />
        : <StudioIcon name="film" size={32} />}
      {film && <HoverFilm src={film} />}
      {durationSeconds !== undefined && durationSeconds > 0 && (
        <span className="work-length">{clock(Math.round(durationSeconds))}</span>
      )}
    </span>
  )
}

function ProjectSettings({ name, actual, dirty, saving, error, deleting, confirmation, onName, onConfirmation, onDelete, onClose }: {
  name: string; actual: string; dirty: boolean; saving: boolean; error: string | null; deleting: boolean; confirmation: string
  onName: (name: string) => void; onConfirmation: (text: string) => void; onDelete: () => void; onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { if (!dialog.current?.open) dialog.current?.showModal() }, [])
  return <dialog ref={dialog} className="rv-dialog project-settings" aria-labelledby="project-settings-title" onCancel={(event) => { if (deleting) event.preventDefault() }} onClose={onClose}>
    <div className="rv-dialog-body">
      <div className="set-window-head"><h3 id="project-settings-title">{t('作品', 'Project')}</h3><button type="button" className="rv-icon" disabled={deleting} aria-label={t('關閉', 'Close')} onClick={onClose}>×</button></div>
      <label>{t('名稱', 'Name')}<input maxLength={120} value={name} onChange={(event) => onName(event.target.value)} /></label>
      {!name.trim() ? <p className="set-wrong" role="alert">{t('名稱不能空白', 'The name cannot be empty')}</p> : dirty && !saving && error === null && <span className="sr-only" role="status">{t('尚未保存', 'Not saved')}</span>}
      <details className="project-delete">
        <summary>{t('刪除作品', 'Delete project')}</summary>
        <p>{t('毛片不會刪掉', 'Your footage is not deleted')}</p>
        <label>{t(`輸入「${actual}」確認`, `Type “${actual}” to confirm`)}<input value={confirmation} disabled={deleting} onChange={(event) => onConfirmation(event.target.value)} /></label>
        {error && <p className="set-wrong" role="alert">{error}</p>}
        <button className="button danger-button" type="button" disabled={confirmation !== actual || deleting} onClick={onDelete}>{deleting ? t('正在刪除…', 'Deleting…') : t('永久刪除', 'Delete for good')}</button>
      </details>
    </div>
  </dialog>
}

function MaterialsWorkspace({
  project,
  csrf,
  onProject,
  onBack,
  onNewProject,
  onDeleted,
  account,
}: {
  project: Project
  csrf: string
  onProject: (project: Project) => void
  onBack: () => void
  onNewProject: () => void
  onDeleted: (projectId: string) => void
  account?: ReactNode
}) {
  const lang = useLocale()
  const [name, setName] = useState(project.name)
  const [brief, setBrief] = useState(project.brief)
  const [deleting, setDeleting] = useState(false)
  const [deleteConfirmation, setDeleteConfirmation] = useState('')
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [projectSettingsOpen, setProjectSettingsOpen] = useState(false)

  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [busyRole, setBusyRole] = useState<DirectoryRole | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [inventory, setInventory] = useState<InventorySummary | null>(null)
  const [inventoryPage, setInventoryPage] = useState<InventoryItemsPage | null>(null)
  const [inventoryMoreLoading, setInventoryMoreLoading] = useState(false)
  const [inventoryMoreError, setInventoryMoreError] = useState<string | null>(null)
  const [inventoryLoading, setInventoryLoading] = useState(true)
  const [inventoryActionBusy, setInventoryActionBusy] = useState(false)
  const [selectedStage, setSelectedStage] = useState<WorkspaceStage | null>(null)
  // Which production view shows, and whether a film has been begun, as the production section reports them.
  const [shownView, setShownView] = useState<ProductionView>('edit')
  // The film was asked for while its footage is still looked into: it begins by itself after that, whichever page is open then.
  const [startsAfterCheck, setStartsAfterCheck] = useState(false)
  const [filmBegun, setFilmBegun] = useState<boolean | null>(null)
  // Where a view puts its own tools: the right end of the project bar, so the page below keeps its height.
  const [toolSlot, setToolSlot] = useState<HTMLDivElement | null>(null)

  function selectStage(stage: WorkspaceStage) {
    // A step that is not open yet says what opens it instead of silently doing nothing.
    if (!stageAvailable(stage)) {
      setSelectedStage('materials'); setError(null)
      setNotice(notYet)
      return
    }
    setSelectedStage(stage)
    window.scrollTo(0, 0)
  }

  const source = project.directories.find((directory) => directory.role === 'source')
  // Which production view to open, asked again each time a button here leads there.
  const notYet = source?.disk ? t(`素材磁碟「${source.disk}」未連接`, `The footage disk “${source.disk}” is not connected`)
    : source?.availability === 'available' ? t('先檢查素材', 'Check the footage first') : t('先選素材', 'Choose the footage first')
  const [productionView, setProductionView] = useState<{ view: ProductionView; nonce: number; seekSeconds?: number; seekVersionId?: string }>({ view: 'edit', nonce: 0 })
  function openProduction(view: ProductionView, seekSeconds?: number, seekVersionId?: string) {
    setProductionView((current) => ({ view, nonce: current.nonce + 1, seekSeconds, seekVersionId }))
    selectStage('production')
  }
  /** Along the steps in the order they stand: a later one comes in from the right, an earlier one from the left. */
  function turnTo(stage: string, change: () => void) {
    const from = stages.findIndex((item) => item.id === currentTab), to = stages.findIndex((item) => item.id === stage)
    if (from === to || from < 0 || to < 0) change()
    else turnPage(to > from ? 'next' : 'back', change)
  }
  // The footage page reads where the project stands from the same place as its card on the home page.
  const showingMaterials = (selectedStage ?? 'materials') === 'materials'
  useEffect(() => {
    if (!showingMaterials) return
    let mounted = true
    getProject(project.project_id).then((latest) => { if (mounted) onProject(latest) }).catch(() => { /* The card's last reading stays. */ })
    return () => { mounted = false }
  }, [showingMaterials, project.project_id, lang]) // eslint-disable-line react-hooks/exhaustive-deps

  // Answers can come back in another order than they were asked for. One that was asked before what the page shows now is old
  // news: taken in, it would show a check that is over, and the one that is going on would never be seen.
  const asked = useRef(0), shown = useRef(0)
  const readInventory = useCallback(async () => {
    const mine = ++asked.current
    const result = await getInventory(project.project_id)
    if (mine < shown.current) return
    shown.current = mine
    setInventory(result)
  }, [project.project_id])
  /** What the page itself has just had done to the check. */
  const toldInventory = useCallback((change: (before: InventorySummary | null) => InventorySummary) => {
    shown.current = ++asked.current
    setInventory(change)
  }, [])
  useEffect(() => {
    let mounted = true
    readInventory()
      .catch((caught) => { if (mounted) setError(errorMessage(caught)) })
      .finally(() => { if (mounted) setInventoryLoading(false) })
    return () => { mounted = false }
  }, [readInventory, project.revision, lang])

  // A disk is taken away or comes back while the page is open: it is noticed here, with nothing to choose again or reopen.
  const available = source?.availability
  useEffect(() => {
    if (!available) return
    let mounted = true
    const look = () => {
      if (document.hidden) return
      getProject(project.project_id).then((latest) => {
        if (!mounted || latest.directories.find((directory) => directory.role === 'source')?.availability === available) return
        onProject(latest)
        if (available !== 'available') footageIsBack()
        readInventory().catch(() => { /* The next look at the page tells. */ })
      }).catch(() => { /* The next look tells. */ })
    }
    const timer = window.setInterval(look, 3000)
    window.addEventListener('focus', look)
    return () => { mounted = false; window.clearInterval(timer); window.removeEventListener('focus', look) }
  }, [available, project.project_id, readInventory]) // eslint-disable-line react-hooks/exhaustive-deps
  // A check that a disconnected disk cut short goes on by itself.
  const cutShort = available === 'available' && inventory?.latest?.state === 'failed' && inventory.latest.error_code === 'root_unavailable' ? inventory.latest.run_id : null
  const goneOn = useRef<string | null>(null)
  useEffect(() => {
    if (!cutShort || goneOn.current === cutShort) return
    goneOn.current = cutShort
    void inspectMedia()
  }, [cutShort]) // eslint-disable-line react-hooks/exhaustive-deps

  const latestState = inventory?.latest?.state
  useEffect(() => {
    if (!latestState || !['queued', 'running', 'cancelling'].includes(latestState)) return
    const timer = window.setInterval(() => {
      readInventory().catch(() => { /* A later poll or the global reconnect state can recover. */ })
    }, 650)
    return () => window.clearInterval(timer)
  }, [latestState, readInventory])

  const currentInventoryId = source?.availability === 'available'
    ? inventory?.current?.run_id
    : undefined
  // Footage that is looked into for the first time is there to be seen as it comes; nothing waits for the last file.
  const goingOn = source?.availability === 'available' && inventory?.latest && ['queued', 'running'].includes(inventory.latest.state) ? inventory.latest : null
  // What was found before a disk was taken away is still known: only what reads the footage itself waits for it.
  const knownInventoryId = currentInventoryId ?? (source?.availability === 'offline' ? inventory?.current?.run_id : undefined)
  const shownInventoryId = currentInventoryId ?? (goingOn?.counts.discovered ? goingOn.run_id : undefined)
  // The first page of it is asked for again until it is full.
  const listed = currentInventoryId ? null : Math.min(100, goingOn?.counts.discovered ?? 0)
  useEffect(() => {
    if (!shownInventoryId) return
    let mounted = true
    getInventoryItems(project.project_id, shownInventoryId)
      .then((result) => { if (mounted) { setInventoryPage(result); setInventoryMoreError(null) } })
      .catch((caught) => { if (mounted) setError(errorMessage(caught)) })
    return () => { mounted = false }
  }, [shownInventoryId, listed, project.project_id])
  const visibleInventoryPage = inventoryPage?.inventory.run_id === shownInventoryId
    ? inventoryPage
    : null
  async function loadMoreInventory() {
    const offset = visibleInventoryPage?.next_offset
    if (!currentInventoryId || offset == null || inventoryMoreLoading) return
    const runId = currentInventoryId
    setInventoryMoreLoading(true); setInventoryMoreError(null)
    try {
      const next = await getInventoryItems(project.project_id, runId, offset)
      setInventoryPage((current) => current?.inventory.run_id === runId && current.next_offset === offset
        ? { ...next, offset: 0, items: [...current.items, ...next.items] } : current)
    } catch (caught) { setInventoryMoreError(errorMessage(caught)) }
    finally { setInventoryMoreLoading(false) }
  }

  const hasFilm = filmBegun ?? Boolean(project.standing?.production || project.standing?.has_finished_film)
  const recommendedStage: WorkspaceStage = currentInventoryId || hasFilm ? 'production' : 'materials'
  // A film that is there can be watched and worked on whatever became of the folder it was made of.
  function stageAvailable(stage: WorkspaceStage | ProductionView): boolean {
    return stage === 'materials' || Boolean(knownInventoryId) || Boolean(goingOn) || (stage !== 'new' && hasFilm)
  }

  // A project opened with its footage already checked starts on the edit tab, and so does one with a film. One whose footage is checked
  // while it is open stays here: the person reads what was found and moves on with the button themselves.
  if (selectedStage === null && !inventoryLoading && !currentInventoryId && !hasFilm) setSelectedStage('materials')
  const activeStage = selectedStage && stageAvailable(selectedStage)
    ? selectedStage
    : recommendedStage
  const currentTab: WorkspaceStage | ProductionView = activeStage === 'materials' ? 'materials' : hasFilm ? shownView : 'new'

  function waitsForCheck(waits: boolean, failed = false) {
    // Why it did not begin is said on the page it was asked for on.
    if (failed) setSelectedStage('production')
    setStartsAfterCheck(waits)
    if (!waits && !failed) getProject(project.project_id).then((latest) => { setFilmBegun(null); onProject(latest) }).catch(() => { /* The next look at the page tells. */ })
  }

  async function recoverConflict(caught: unknown) {
    if (caught instanceof ApiError && caught.code === 'revision_conflict') {
      try {
        const latest = await getProject(project.project_id)
        onProject(latest)
        setName(latest.name)
        setBrief(latest.brief)
        setDirty(false)
      } catch {
        // Keep the original conflict message when refreshing also fails.
      }
    }
    setError(errorMessage(caught))
  }

  // Name and brief save themselves a moment after typing stops; the badge beside the name says when.
  const edits = useRef(0)
  useEffect(() => { if (dirty) edits.current += 1 }, [dirty, name, brief])
  async function saveDetails(): Promise<boolean> {
    const edit = edits.current
    setSaving(true)
    setError(null)
    try {
      const updated = await updateProjectDetails(csrf, project, name, brief)
      // Typing during the save leaves the newer text to save next.
      setDirty(edits.current !== edit)
      onProject(updated)
      return true
    } catch (caught) {
      await recoverConflict(caught)
      return false
    } finally {
      setSaving(false)
    }
  }
  useUnsaved('details', dirty ? {
    label: t('作品名稱', "The project's name"), pending: saving, quiet: Boolean(name.trim()),
    save: () => (name.trim() ? saveDetails() : Promise.resolve(false)),
  } : null)

  useEffect(() => {
    if (!dirty || !name.trim() || saving) return
    const timer = window.setTimeout(() => void saveDetails(), 900)
    return () => window.clearTimeout(timer)
  }, [dirty, name, brief, saving]) // eslint-disable-line react-hooks/exhaustive-deps

  async function inspectMedia() {
    if (inventoryActionBusy || !source || source.availability !== 'available') return
    setInventoryActionBusy(true)
    setError(null)
    setNotice(null)
    try {
      let target = project
      if (dirty) {
        if (!name.trim()) return
        target = await updateProjectDetails(csrf, project, name, brief)
        setDirty(false)
        onProject(target)
      }
      const run = await startInventory(csrf, target)
      toldInventory((previous) => ({ latest: run, current: previous?.current ?? null }))
    } catch (caught) {
      await recoverConflict(caught)
      await readInventory().catch(() => { /* The error above says what matters. */ })
    } finally {
      setInventoryActionBusy(false)
    }
  }

  async function stopInventory(run: InventoryRun) {
    if (inventoryActionBusy) return
    setInventoryActionBusy(true)
    setError(null)
    setNotice(null)
    try {
      const updated = await cancelInventory(csrf, project.project_id, run.run_id)
      toldInventory((previous) => ({
        latest: updated,
        current: previous?.current ?? null,
      }))
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setInventoryActionBusy(false)
    }
  }

  async function removeProject() {
    if (deleting || deleteConfirmation !== project.name) return
    setDeleting(true)
    setDeleteError(null)
    try {
      const deletedProjectId = await deleteProject(csrf, project, deleteConfirmation)
      onDeleted(deletedProjectId)
    } catch (caught) {
      setDeleteError(errorMessage(caught))
      setDeleting(false)
    }
  }

  // Each wait for the system's picker; a cancelled or timed-out wait ignores whatever answers later.
  const pick = useRef(0)
  function cancelChoose() {
    pick.current += 1
    setBusyRole(null)
    void closeDirectoryPicker(csrf).catch(() => { /* It is not listened to any more all the same. */ })
  }

  async function choose(role: DirectoryRole) {
    if (busyRole) return
    const mine = ++pick.current
    setBusyRole(role)
    setError(null)
    setNotice(null)
    // The picker gives up by itself after five minutes; the page comes back a little after that regardless. The app's own window stays
    // until the person has answered it.
    const timer = desktop ? 0 : window.setTimeout(() => {
      if (pick.current !== mine) return
      pick.current += 1
      setBusyRole(null)
      setNotice(t('沒有選到，請再選一次。', 'No folder was chosen. Try again.'))
    }, 5 * 60 * 1000 + 15_000)
    try {
      const selection = await selectDirectory(csrf, role)
      if (pick.current !== mine) return
      if (!selection) return
      const updated = await saveDirectory(
        csrf,
        project,
        role,
        selection.selection_token,
      )
      // Nothing of the folder before belongs to this one.
      toldInventory(() => ({ latest: null, current: null }))
      setInventoryLoading(true)
      onProject(updated)
      if (role === 'source') {
        try {
          const run = await startInventory(csrf, updated)
          toldInventory(() => ({ latest: run, current: null }))
        } catch (caught) {
          // The page then offers the check itself.
          if (pick.current === mine) setError(errorMessage(caught))
          await readInventory().catch(() => { /* It is asked again with the next thing done here. */ })
        } finally { setInventoryLoading(false) }
      }
    } catch (caught) {
      if (pick.current === mine) await recoverConflict(caught)
    } finally {
      window.clearTimeout(timer)
      if (pick.current === mine) setBusyRole(null)
    }
  }

  async function remove(role: DirectoryRole) {
    if (busyRole) return
    if (!window.confirm(t('不用這個資料夾？毛片不會刪掉。', 'Stop using this folder? Your footage is not deleted.'))) return
    setBusyRole(role)
    setError(null)
    setNotice(null)
    try {
      const updated = await removeDirectory(csrf, project, role)
      toldInventory(() => ({ latest: null, current: null }))
      onProject(updated)
    } catch (caught) {
      await recoverConflict(caught)
    } finally {
      setBusyRole(null)
    }
  }

  return (
    <main className="workspace-main">
      <nav className="workspace-bar" aria-label={t('作品階段', 'Project steps')}>
        <button type="button" className="workspace-back has-brand" onClick={onBack} data-tip={t('回到所有作品', 'Back to all projects')} aria-label={t('回到所有作品', 'Back to all projects')}><StudioIcon name="arrow-left" size={16} /><BrandMark size={24} /></button>
        <strong className="workspace-name">{project.name}</strong>
        <IconButton icon="more" tone="ghost" className="workspace-more" label={t('作品', 'Project')}
          aria-haspopup="dialog" aria-expanded={projectSettingsOpen} onClick={() => setProjectSettingsOpen(true)} />
        <ol className="workspace-steps">
          {stages.map((stage) => {
            const footage = stageAvailable(stage.id)
            const available = footage && (!stage.needsFilm || hasFilm)
            const current = stage.id === currentTab
            const why = !footage ? notYet
              : !available ? t('剪好才能用', 'Opens once a film is started') : undefined
            return <li key={stage.id}>
              <button type="button" data-stage={stage.id} aria-disabled={!available} data-tip={current ? undefined : why} className={current ? 'is-active' : ''} aria-current={current ? 'page' : undefined}
                onClick={() => { if (!available && footage) return; if (stage.id === 'materials') void leaveSafely(() => turnTo('materials', () => selectStage('materials'))); else turnTo(stage.id, () => openProduction(stage.id as ProductionView)) }}>
                <StudioIcon name={stage.icon} size={16} />{stage.label}{stage.id === 'materials' && currentInventoryId && <StudioIcon name="check" size={14} />}
              </button>
            </li>
          })}
        </ol>
        <div className="workspace-page-tools" ref={setToolSlot} />
        {account && <div className="workspace-account">{account}</div>}
      </nav>
      <div className="workspace-layout">
        <section className="materials-panel" aria-label={t('作品工作區', 'Project')}>
          {activeStage === 'materials' && <h1 id="materials-title" className="sr-only">{filmStanding(project) === 'none' ? t('準備這次剪輯', 'Get ready to edit') : t('這支作品的素材', 'Footage for this project')}</h1>}

          {(error || notice) && (
            <div className={error ? 'inline-message error' : 'inline-message success'} role={error ? 'alert' : 'status'}>
              {error ?? notice}
            </div>
          )}

          {activeStage === 'materials' && <Footage projectId={project.project_id} csrf={csrf} source={source} summary={inventory} page={visibleInventoryPage} inventoryId={shownInventoryId ?? null}
            loading={inventoryLoading} busy={inventoryActionBusy} choosing={busyRole === 'source'} film={filmStanding(project)}
            onCheck={() => void inspectMedia()} onStop={(run) => void stopInventory(run)} onChoose={() => void choose('source')} onCancelChoose={cancelChoose} onRemove={() => void remove('source')}
            loadingMore={inventoryMoreLoading} loadMoreError={inventoryMoreError} onLoadMore={() => void loadMoreInventory()}
            onStart={() => turnTo('new', () => openProduction('new'))} onWatch={() => turnTo('edit', () => openProduction('edit'))}
            onAnother={() => { if (window.confirm(t('再剪一支會用掉一次額度，這支會留著。繼續？', 'Another film uses quota again; this one stays. Go on?'))) openProduction('new') }}
            add={(checking) => <AddFootage csrf={csrf} projectId={project.project_id} disabled={inventoryActionBusy || checking} onAdded={() => void inspectMedia()} />} />}
          {(activeStage === 'production' || startsAfterCheck) && <div className="stage-kept" hidden={activeStage !== 'production'}><ProductionSection key={project.project_id} projectId={project.project_id} projectName={project.name} requestedView={productionView} csrf={csrf} brief={project.brief} sourceReady={source?.availability === 'available'} sourceDisk={source?.disk ?? null} sourceIs={source?.availability} sourceFolderName={source?.display_name ?? null} onShown={(view, begun) => { setShownView(view); setFilmBegun(begun) }} toolSlot={toolSlot}
            onAddFootage={() => void leaveSafely(() => { setSelectedStage('materials'); window.setTimeout(() => document.querySelector('.add-footage')?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 60) })} onNewProject={onNewProject}
            checked={knownInventoryId ?? null} checkedWell={inventory?.latest?.state === 'succeeded'} checking={goingOn && { done: goingOn.counts.discovered, of: goingOn.found ?? null }} onWaitsForCheck={waitsForCheck} away={activeStage !== 'production'} /></div>}
        </section>
      </div>
      {projectSettingsOpen && <ProjectSettings name={name} dirty={dirty} saving={saving} error={deleteError} deleting={deleting} confirmation={deleteConfirmation}
        onName={(next) => { setName(next); setDirty(true); setNotice(null) }} onConfirmation={setDeleteConfirmation} onDelete={() => void removeProject()} actual={project.name}
        onClose={() => { if (!deleting) setProjectSettingsOpen(false) }} />}
    </main>
  )
}

function App() {
  // Every string follows the language in place; nothing reloads when it changes.
  const lang = useLocale()
  const [application, setApplication] = useState<ApplicationState>({ kind: 'connecting' })
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(projectFromUrl())

  useEffect(() => {
    const controller = new AbortController()
    async function connect() {
      try {
        await connectLocalSession()
        const [status, projects] = await Promise.all([getStatus(), listProjects()])
        if (!controller.signal.aborted) setApplication({ kind: 'ready', status, projects })
      } catch (caught) {
        if (!controller.signal.aborted) {
          setApplication({
            kind: 'failed',
            message: errorMessage(caught),
            serverUnavailable: !(caught instanceof ApiError) || caught.status === 0,
            told: knownTrouble(caught),
          })
          // Clipen is opened again, or the drive is back: the page goes on by itself.
          window.setTimeout(() => { if (!controller.signal.aborted) void connect() }, 3000)
        }
      }
    }
    void connect()
    return () => controller.abort()
  }, [])

  // What the server words (status, project cards) is asked again in the new language, over what is on screen.
  const appReady = application.kind === 'ready'
  const firstLang = useRef(lang)
  useEffect(() => {
    if (!appReady || lang === firstLang.current) return
    firstLang.current = lang
    let disposed = false
    void Promise.all([getStatus(), listProjects()]).then(([status, projects]) => {
      if (!disposed) setApplication((current) => current.kind === 'ready' ? { ...current, status, projects } : current)
    }).catch(() => { /* The last reading stays. */ })
    return () => { disposed = true }
  }, [appReady, lang])

  useEffect(() => {
    const updateRoute = () => {
      const next = projectFromUrl()
      if (next === selectedProjectId || !hasUnsaved()) { setSelectedProjectId(next); return }
      // The browser has gone already: put this project's address back until the person has answered.
      window.history.pushState(null, '', `/?project=${encodeURIComponent(selectedProjectId ?? '')}`)
      void leaveSafely(() => goTo(next))
    }
    window.addEventListener('popstate', updateRoute)
    return () => window.removeEventListener('popstate', updateRoute)
  }, [selectedProjectId])

  useEffect(() => {
    if (selectedProjectId !== null || application.kind !== 'ready') return
    let disposed = false
    void listProjects().then((projects) => {
      if (!disposed) setApplication((current) => current.kind === 'ready' ? { ...current, projects } : current)
    }).catch(() => { /* Keep the last project list when temporarily disconnected. */ })
    return () => { disposed = true }
  }, [selectedProjectId, application.kind])

  const selectedProject = useMemo(
    () => application.kind === 'ready'
      ? application.projects.find((project) => project.project_id === selectedProjectId)
      : undefined,
    [application, selectedProjectId],
  )

  /** Another AI edits from now on: what the page says of it is read again, over what is on screen. */
  async function readStatus() {
    const status = await getStatus()
    setApplication((current) => current.kind === 'ready' ? { ...current, status } : current)
  }

  const csrf = application.kind === 'ready' ? application.status.session.csrf_token : ''
  const providerReady = application.kind === 'ready' && application.status.provider.state === 'ready'
  /** Whether the AI can be used is looked at again; the page follows by itself. */
  const lookAgain = useCallback(async (surely: boolean) => {
    try {
      const provider = await lookAtAI(csrf, surely)
      setApplication((current) => current.kind !== 'ready' || (current.status.provider.state === provider.state && current.status.provider.id === provider.id && current.status.provider.message === provider.message) ? current
        : { ...current, status: { ...current.status, provider } })
    } catch { /* The last reading stays. */ }
  }, [csrf])
  const lookSurely = useCallback(() => lookAgain(true), [lookAgain])
  // Someone installs an AI or signs in while the page is open: it is noticed here, with nothing to reopen.
  useEffect(() => {
    if (!csrf || providerReady) return
    const look = () => { if (!document.hidden) void lookAgain(false) }
    const first = window.setTimeout(look, 0)
    const timer = window.setInterval(look, 6000)
    window.addEventListener('focus', look)
    return () => { window.clearTimeout(first); window.clearInterval(timer); window.removeEventListener('focus', look) }
  }, [csrf, providerReady, lookAgain])

  function goTo(projectId: string | null) {
    window.history.pushState(null, '', projectId ? `/?project=${encodeURIComponent(projectId)}` : '/')
    setSelectedProjectId(projectId)
  }
  const [making, setMaking] = useState(false)
  const navigate = (project: Project | null) => goTo(project?.project_id ?? null)

  function replaceProject(project: Project) {
    setApplication((current) => {
      if (current.kind !== 'ready') return current
      // A command's answer carries no standing; the card keeps the last one read until the next.
      const known = current.projects.find((item) => item.project_id === project.project_id)
      const merged = project.standing ? project : { ...project, standing: known?.standing, last_activity_at: project.last_activity_at ?? known?.last_activity_at }
      const projects = [merged, ...current.projects.filter((item) => item.project_id !== project.project_id)]
      return { ...current, projects }
    })
  }

  function removeProject(projectId: string) {
    setApplication((current) => {
      if (current.kind !== 'ready') return current
      return { ...current, projects: current.projects.filter((project) => project.project_id !== projectId) }
    })
    navigate(null)
  }

  const ready = application.kind === 'ready'
  const updates = useUpdates(ready)
  const usage = useUsageData(ready, csrf)
  const look = useLook()
  useEffect(() => { if (look === 'light' && usage.state?.told && usage.state.on) usedFeature('light_mode') }, [look, usage.state])

  // Inside a project the page header folds into the project bar: the logo rides on the back button and the AI
  // badge sits at the bar's right end, so the edit gets the header's whole row back.
  const inProject = ready && Boolean(selectedProject)
  const account = ready
    ? <><QuotaButton /><Preferences csrf={csrf} trial={application.status.product.trial} updates={updates} usage={usage} /></>
    : application.kind === 'failed' && application.told ? null : <div className="connection-badge" aria-live="polite"><span aria-hidden="true" />{application.kind === 'connecting' ? t('正在連接', 'Connecting') : t('連線中斷', 'Disconnected')}</div>

  const page = (
    <div className={`app-shell${inProject ? ' is-in-project' : ''}`}>
      {!inProject && <header className="topbar">
        <button className="brand" onClick={() => navigate(null)} aria-label={t('Clipen 作品首頁', 'Clipen home')}><BrandMark />clipen</button>
        <div className="topbar-end">{account}</div>
      </header>}

      <div className="app-viewport">
        {application.kind === 'connecting' && (
          <main className="system-main"><section className="system-card is-connecting" aria-busy="true"><div className="system-card-body"><h1>{t('正在打開…', 'Opening…')}</h1><div className="ai-progress-track system-progress-track" aria-hidden="true"><span className="ai-progress-runner" /></div></div></section></main>
        )}

        {application.kind === 'failed' && (
          <main className="system-main"><section className="system-card warning" role="alert"><span className="notice-symbol">!</span><div><h1>{application.told ? application.told.title : application.serverUnavailable ? t('Clipen 沒有打開', 'Clipen isn\'t running') : t('連不上 Clipen', 'Cannot reach Clipen')}</h1><p>{application.told ? application.told.next : application.message}</p>{application.serverUnavailable && !desktop && <code>{t('clipen codex、clipen claude 或 clipen antigravity', 'clipen codex, clipen claude, or clipen antigravity')}</code>}</div></section></main>
        )}

        {ready && (
          <>
            <UpdateBanner status={updates} />
            {desktop && <AppUpdateBanner />}
            {selectedProjectId && !selectedProject ? (
              <main className="system-main"><section className="system-card warning"><span className="notice-symbol">!</span><div><h1>{t('找不到這個作品', 'This project was not found')}</h1><button className="button primary" onClick={() => navigate(null)}>{t('回首頁', 'Home')}</button></div></section></main>
            ) : selectedProject ? (
              <MaterialsWorkspace key={selectedProject.project_id} project={selectedProject} csrf={application.status.session.csrf_token} onProject={replaceProject} onBack={() => void leaveSafely(() => turnPage('close', () => navigate(null), selectedProject.project_id))} onNewProject={() => void leaveSafely(() => { setMaking(true); turnPage('close', () => navigate(null), selectedProject.project_id) })} onDeleted={removeProject} account={account} />
            ) : (
              <ProjectHome
                making={making}
                onMaking={() => setMaking(false)}
                projects={application.projects}
                csrf={application.status.session.csrf_token}
                onProjects={(projects) => setApplication({ ...application, projects })}
                onOpen={(project) => turnPage('open', () => navigate(project), project.project_id)}
              />
            )}
          </>
        )}
      </div>
      <UnsavedDialog />
      <Shortcuts />
      {ready && <UsageNotice csrf={application.status.session.csrf_token} state={usage.state} onState={usage.setState} />}
    </div>
  )
  if (!ready) return page
  const { provider } = application.status
  return (
    <ProviderContext.Provider value={{ name: provider.name, id: provider.id, ready: providerReady, look: lookSurely }}>
      <AIProvider id={provider.id} name={provider.name} next={provider.next} state={provider.state} why={provider.message} csrf={csrf} onSwitched={readStatus} onLook={lookSurely}>{page}</AIProvider>
    </ProviderContext.Provider>
  )
}

export default App
