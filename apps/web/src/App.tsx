import { intl, intlFor, locale, localized, plural, setLocale, t, useLocale } from './i18n'
import { AnimatedNumber } from './AnimatedNumber'
import { HelpPopover } from './HelpPopover'
import { ProviderBadge } from './ProviderBadge'
import { IconButton } from './Tip'
import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ProductionSection } from './ProductionSection'
import type { FormEvent, ReactNode } from 'react'
import {
  ApiError,
  connectLocalSession,
  createProject,
  deleteProject,
  cancelInventory,
  getFootageMusic,
  getInventory,
  getInventoryItems,
  getProject,
  getStatus,
  listProjects,
  getWorkspaceLocation,
  removeDirectory,
  saveDirectory,
  selectDirectory,
  startInventory,
  updateProjectDetails,
} from './api'
import type {
  WorkspaceLocation,
  DirectoryAvailability,
  DirectoryReference,
  DirectoryRole,
  FootageMusic,
  InventoryItem,
  InventoryItemsPage,
  InventoryRun,
  InventorySummary,
  Project,
  ProviderState,
  StatusPayload,
} from './api'
import { StudioIcon, type StudioIconName } from './StudioIcon'
import { GitHubLink } from './StarAsk'
import { BrandMark } from './BrandMark'
import { UpdateBanner, WhatsNewButton } from './WhatsNew'
import { useUpdates } from './useUpdates'
import { AddFootage } from './AddFootage'
import './index.css'
import { ProviderContext } from './providerContext'
import { BuiltInTemplates } from './BuiltInTemplates'
import { keepTemplateChoice, storedTemplateChoice } from './templateChoice'
import type { TemplateChoice } from './templateChoice'
import { clock } from './reviewModel'
import { pickerOwner } from './system'

type ApplicationState =
  | { kind: 'connecting' }
  | { kind: 'failed'; message: string; serverUnavailable: boolean }
  | { kind: 'ready'; status: StatusPayload; projects: Project[] }

type WorkspaceStage = 'materials' | 'production'

type ProductionView = 'edit' | 'new'
/** The project's tabs never change: footage, setup and review are there from the start; review opens once a film is begun. */
const stages: Array<{ id: WorkspaceStage | ProductionView; label: string; icon: StudioIconName; needsFilm?: boolean }> = localized(() => [
  { id: 'materials', label: t('素材', 'Media'), icon: 'folder' },
  { id: 'new', label: t('設定', 'Settings'), icon: 'sliders' },
  { id: 'edit', label: t('剪輯', 'Edit'), icon: 'film', needsFilm: true },
])

function providerHelp(state: Exclude<ProviderState, 'ready'>, name: string): string {
  return {
    login_required: t(`完成 ${name} 登入後再重啟 Clipen。你仍可先建立作品與整理素材位置。`, `Sign in to ${name}, then restart Clipen. You can already create projects and choose footage.`),
    unsupported: t(`更新 ${name} CLI 後再重啟 Clipen。本機作品資料不受影響。`, `Update the ${name} CLI, then restart Clipen. Your projects are not affected.`),
    confinement_failed: t('安全隔離未通過，因此 Clipen 不會把任何作品資料交給 AI。', 'The safety sandbox check failed, so Clipen will not give the AI any project data.'),
    unavailable: t(`目前找不到 ${name} CLI。你仍可先建立作品與整理素材位置。`, `The ${name} CLI was not found. You can already create projects and choose footage.`),
  }[state]
}

const availabilityCopy: Record<DirectoryAvailability, { label: string; help: string }> = localized(() => ({
  available: { label: t('可使用', 'Available'), help: t('Clipen 只保存這個位置，不會修改裡面的檔案。', 'Clipen only remembers this folder and never changes the files in it.') },
  offline: { label: t('磁碟未連接', 'Drive not connected'), help: t('重新連接外接磁碟後，Clipen 會再次確認這個位置。', 'Reconnect the external drive and Clipen checks the folder again.') },
  changed: { label: t('位置已改變', 'Folder changed'), help: t('這個路徑現在指向不同資料夾，請重新選擇。', 'This path now points to a different folder. Choose it again.') },
  permission_required: { label: t('需要權限', 'Needs permission'), help: t(`請重新選擇資料夾，讓 ${pickerOwner()} 確認存取。`, `Choose the folder again so ${pickerOwner()} can confirm access.`) },
}))

const inventoryErrorCopy: Record<string, string> = localized(() => ({
  controller_restarted: t('Clipen 上次關閉時檢查尚未完成，請重新檢查。', 'The check was not finished when Clipen last closed. Check again.'),
  controller_stopped: t('Clipen 關閉時已安全停止檢查，請重新檢查。', 'Clipen stopped the check safely when it closed. Check again.'),
  probe_unavailable: t('找不到 FFprobe。請先安裝 FFmpeg，再重新檢查。', 'FFprobe was not found. Install FFmpeg, then check again.'),
  probe_unsupported: t('目前的 FFprobe 版本不支援這次檢查，請更新 FFmpeg。', 'This FFprobe version cannot run the check. Update FFmpeg.'),
  inventory_input_changed: t('檢查期間素材位置有變動，請重新檢查。', 'The footage folder changed during the check. Check again.'),
  root_unavailable: t('素材磁碟目前無法使用，請確認磁碟已連接。', 'The footage drive is not available. Check it is connected.'),
  root_changed: t('素材位置已改變，請重新選擇資料夾。', 'The footage folder changed. Choose it again.'),
  discovery_timeout: t('資料夾內容很多，這次檢查已安全停止。請整理後再試一次。', 'The folder holds so much that the check stopped safely. Tidy it up and try again.'),
  too_many_files: t('資料夾中的檔案超過安全檢查上限，請縮小素材範圍。', 'The folder has more files than the check allows. Choose a smaller folder.'),
  tree_too_deep: t('資料夾層級太深，請整理後再試一次。', 'The folder is nested too deeply. Tidy it up and try again.'),
}))

const itemIssueCopy: Record<string, string> = localized(() => ({
  entry_unreadable: t('無法讀取這個項目', 'Cannot read this item'),
  probe_unsupported: t('不支援的媒體格式', 'Unsupported format'),
  probe_unreadable: t('無法讀取媒體資訊', 'Cannot read media details'),
  probe_timeout: t('讀取媒體資訊逾時', 'Reading media details timed out'),
  probe_changed: t('檢查時檔案有變動', 'The file changed during the check'),
  probe_entry_unreadable: t('無法讀取檔案', 'Cannot read the file'),
  probe_entry_not_regular: t('檔案位置已改變', 'The file moved'),
}))

function formatBytes(value: number | null): string {
  if (value === null) return t('大小未知', 'size unknown')
  if (value < 1024) return `${value} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let size = value / 1024
  let unit = units[0]
  for (let index = 1; index < units.length && size >= 1024; index += 1) {
    size /= 1024
    unit = units[index]
  }
  return `${size >= 10 ? size.toFixed(0) : size.toFixed(1)} ${unit}`
}

function projectFromUrl(): string | null {
  return new URLSearchParams(window.location.search).get('project')
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : t('Clipen 無法完成這次操作。', 'Clipen could not finish that.')
}

function formatUpdatedAt(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return t('最近更新', 'Recently')
  return new Intl.DateTimeFormat(intl, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function ProviderNotice({ status }: { status: StatusPayload }) {
  if (status.provider.state === 'ready') return null
  return (
    <aside className="provider-notice" role="status">
      <span className="notice-symbol" aria-hidden="true">!</span>
      <div>
        <strong>{status.provider.message}</strong>
        <p>{providerHelp(status.provider.state, status.provider.name)}</p>
      </div>
    </aside>
  )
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
      <h3 id="create-title">{t('建立新作品', 'New project')}</h3>
      {template && <p className="create-panel-template">{t('已選樣板：', 'Template: ')}<strong>{template}</strong></p>}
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
  projects,
  csrf,
  onProjects,
  onOpen,
}: {
  projects: Project[]
  csrf: string
  onProjects: (projects: Project[]) => void
  onOpen: (project: Project) => void
}) {
  const lang = useLocale()
  const [creating, setCreating] = useState(false)
  const [template, setTemplate] = useState<(TemplateChoice & { name: string }) | null>(null)
  const [query, setQuery] = useState('')
  const [sortBy, setSortBy] = useState<'recent' | 'created' | 'name' | 'duration'>('recent')
  const [sortOpen, setSortOpen] = useState(false)
  const sortWrapRef = useRef<HTMLDivElement>(null)
  const [menuId, setMenuId] = useState<string | null>(null)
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
  // Projects belong to the folder Clipen was started from; say which, and where else projects are.
  const [location, setLocation] = useState<WorkspaceLocation | null>(null)
  useEffect(() => {
    let disposed = false
    void getWorkspaceLocation().then((value) => { if (!disposed) setLocation(value) }).catch(() => { /* The list still shows. */ })
    return () => { disposed = true }
  }, [])
  useEffect(() => {
    if (!menuId) return
    const onDown = (event: MouseEvent) => {
      if (!(event.target as HTMLElement | null)?.closest('.project-card-menu')) setMenuId(null)
    }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setMenuId(null) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [menuId])
  useEffect(() => {
    if (!sortOpen) return
    const onDown = (event: MouseEvent) => {
      if (sortWrapRef.current && !sortWrapRef.current.contains(event.target as Node)) setSortOpen(false)
    }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setSortOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [sortOpen])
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
  const folderName = (path: string) => path.split('/').filter(Boolean).pop() ?? path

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
    setMenuId(null)
    setActionError(null)
    setRenameText(project.name)
    setRenaming(project)
  }

  function openDelete(project: Project) {
    setMenuId(null)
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
      setToast(t(`已改名為「${nextName}」。`, `Renamed to “${nextName}”.`))
    } catch (caught) {
      setActionError(errorMessage(caught))
    } finally {
      setActionBusy(false)
    }
  }

  async function duplicateProject(project: Project) {
    if (actionBusy) return
    setMenuId(null)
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
      setToast(t(`已複製「${copyName}」（保留名稱與需求，進入後請重新選取素材資料夾）。`, `Duplicated as “${copyName}” (name and brief copied; open it to choose the footage folder).`))
    } catch (caught) {
      setToast(errorMessage(caught))
    } finally {
      setActionBusy(false)
    }
  }

  async function confirmDelete(event: FormEvent) {
    event.preventDefault()
    if (!deleting || actionBusy || deleteConfirm !== deleting.name) return
    setActionBusy(true)
    setActionError(null)
    try {
      const removedName = deleting.name
      const removedId = await deleteProject(csrf, deleting, deleteConfirm)
      onProjects(projects.filter((item) => item.project_id !== removedId))
      setDeleting(null)
      setToast(t(`已刪除「${removedName}」（原始素材未受影響）。`, `Deleted “${removedName}” (original footage untouched).`))
    } catch (caught) {
      setActionError(errorMessage(caught))
    } finally {
      setActionBusy(false)
    }
  }

  return (
    <main className={projects.length === 0 ? 'home-main is-empty' : 'home-main'}>
      <section className="home-heading">
        <div>
          <h1>{t('你的作品', 'Your projects')}</h1>
          {location && <p className="home-location" title={location.path}>{t(`資料位置：${folderName(location.path)}`, `Data location: ${folderName(location.path)}`)}</p>}
        </div>
        {/* With no projects yet, the empty state below holds the one way to start. */}
        {projects.length > 0 && (
          <button className="button primary create-button" onClick={() => create(null)}>
            <span aria-hidden="true">＋</span> {t('建立作品', 'New project')}
          </button>
        )}
      </section>

      {projects.length === 0 && (
        <section className="empty-projects" aria-labelledby="empty-title">
          <img className="empty-logo" src="/favicon.svg" alt="" width={40} height={40} />
          <div className="empty-projects-text">
            <h2 id="empty-title">{t('把素材丟進來，AI 幫你剪第一版', 'Drop your footage in, and AI cuts your first version')}</h2>
            <p>{t('建立作品後選一個素材資料夾，Clipen 會先檢查哪些檔案能剪。', 'Create a project and choose a footage folder; Clipen first checks which files can be cut.')}</p>
          </div>
          <button className="button primary" onClick={() => create(null)}>{t('建立第一個作品', 'Create your first project')}</button>
        </section>
      )}
      {projects.length === 0 && location && location.others.length > 0 && (
        // Clipen opens the folder it was started in, so another location is reached by starting it there.
        <section className="home-other-locations" role="status" aria-labelledby="other-locations-title">
          <h2 id="other-locations-title">{t('其他資料位置還有作品', 'Projects in other locations')}</h2>
          <ul>{location.others.slice(0, 3).map((other) => (
            <li key={other.path}>
              <span className="home-other-place">
                <strong>{folderName(other.path) || other.path}</strong>
                <span className="home-other-path" title={other.path}>{other.path}</span>
              </span>
              <span className="home-other-count">{t(`${other.project_count} 個作品`, `${other.project_count} ${plural(other.project_count, 'project', 'projects')}`)}</span>
              <button type="button" className="button secondary home-other-copy" onClick={() => {
                void navigator.clipboard?.writeText(other.path).then(() => setToast(t('已複製路徑。', 'Path copied.'))).catch(() => setToast(t('無法複製，請手動選取路徑。', 'Could not copy; select the path by hand.')))
              }}>{t('複製路徑', 'Copy path')}</button>
            </li>
          ))}</ul>
          <p>{t('要打開它們，先關掉 Clipen，再到那個資料夾重新啟動。', 'To open one, quit Clipen and start it again in that folder.')}</p>
        </section>
      )}

      {projects.length > 0 && (
        <section className="project-section" aria-labelledby="project-list-title">
          <div className="section-title-row project-list-bar">
            <div className="project-list-title-group">
              <h2 id="project-list-title">{t('最近作品', 'Recent')}</h2>
              <span className="project-count">
                {query.trim()
                  ? t(`顯示 ${visibleProjects.length} / ${projects.length} 個`, `${visibleProjects.length} of ${projects.length}`)
                  : t(`${projects.length} 個作品`, `${projects.length} ${plural(projects.length, 'project', 'projects')}`)}
              </span>
            </div>
            <div className="project-controls">
              <input
                type="search"
                className="project-search"
                aria-label={t('搜尋作品', 'Search projects')}
                placeholder={t('搜尋', 'Search')}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
              <div className="project-sort-wrap" ref={sortWrapRef}>
                <IconButton
                  icon="sort"
                  label={t('作品排序', 'Sort projects')}
                  aria-haspopup="menu"
                  aria-expanded={sortOpen}
                  onClick={() => setSortOpen((open) => !open)}
                />
                {sortOpen && (
                  <div className="project-sort-popover" role="menu" aria-label={t('作品排序', 'Sort projects')}>
                    {([
                      ['recent', t('最近活動', 'Recent activity')],
                      ['created', t('建立時間', 'Date created')],
                      ['name', t('名稱 A–Z', 'Name A–Z')],
                      ['duration', t('片長由長到短', 'Longest first')],
                    ] as const).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        role="menuitemradio"
                        aria-checked={sortBy === key}
                        className={sortBy === key ? 'is-selected' : ''}
                        onClick={() => { setSortBy(key); setSortOpen(false) }}
                      >
                        <span>{label}</span>
                        {sortBy === key && <span aria-hidden="true">✓</span>}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
          {visibleProjects.length === 0 ? (
            <div className="project-search-empty">
              <p>{t(`找不到符合「${query.trim()}」的作品。`, `No projects match “${query.trim()}”.`)}</p>
              <button type="button" className="button secondary" onClick={() => setQuery('')}>{t('清除搜尋', 'Clear search')}</button>
            </div>
          ) : (
            <div className="project-grid">
              {visibleProjects.map((project) => {
                const source = project.directories.find((directory) => directory.role === 'source')
                const rawTemplateTag = project.standing?.template_name
                const templateTag = rawTemplateTag === '不使用樣板' ? t('不使用樣板', 'No template') : rawTemplateTag
                const menuOpen = menuId === project.project_id
                return (
                  <article className={`project-card${menuOpen ? ' is-menu-open' : ''}`} key={project.project_id}>
                    <button type="button" className="project-card-main" onClick={() => onOpen(project)}>
                      <ProjectCover
                        projectId={project.project_id}
                        version={project.last_activity_at ?? project.updated_at}
                        durationSeconds={project.standing?.duration_seconds}
                      />
                      <span className="project-card-body">
                        <span className="project-card-head">
                          <strong>{project.name}</strong>
                          {templateTag && <span className="project-template-tag">{templateTag}</span>}
                        </span>
                        <span className="project-card-foot">
                          <ProjectStanding project={project} hasSource={Boolean(source)} />
                          <span className="project-time">{formatUpdatedAt(project.last_activity_at ?? project.updated_at)}</span>
                        </span>
                      </span>
                    </button>
                    <div className="project-card-menu">
                      <button
                        type="button"
                        className="project-card-more"
                        aria-label={t(`更多操作：${project.name}`, `More actions for ${project.name}`)}
                        aria-haspopup="menu"
                        aria-expanded={menuOpen}
                        disabled={actionBusy}
                        onClick={() => setMenuId(menuOpen ? null : project.project_id)}
                      >⋯</button>
                      {menuOpen && (
                        <div className="project-card-popover is-icon-row" role="menu">
                          <IconButton tone="ghost" icon="edit" role="menuitem" label={t('改名', 'Rename')} onClick={() => openRename(project)} />
                          <IconButton tone="ghost" icon="copy" role="menuitem" label={t('複製', 'Duplicate')} onClick={() => void duplicateProject(project)} />
                          <IconButton tone="ghost" icon="trash" role="menuitem" className="is-danger" label={t('刪除', 'Delete')} onClick={() => openDelete(project)} />
                        </div>
                      )}
                    </div>
                  </article>
                )
              })}
              {!query.trim() && (
                <button type="button" className="project-card-slot" onClick={() => create(null)}>
                  <span className="project-card-slot-plus" aria-hidden="true">＋</span>
                  <strong>{t('建立新作品', 'New project')}</strong>
                </button>
              )}
            </div>
          )}
        </section>
      )}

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
            <ul className="project-delete-facts">
              <li><strong>{t('會刪除：', 'Will delete: ')}</strong>{t('Clipen 內的草稿、時間線與預覽檔（無法復原）。', 'Drafts, timeline, and previews in Clipen (cannot be undone).')}</li>
              <li><strong>{t('不會刪除：', 'Will NOT delete: ')}</strong>{t('電腦或硬碟上的原始素材檔案。', 'Original footage files on your computer or drive.')}</li>
            </ul>
            <label htmlFor="home-delete-confirm">{t(`輸入作品名稱「${deleting.name}」以確認刪除`, `Type “${deleting.name}” to confirm deletion`)}</label>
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
                {actionBusy ? t('正在刪除…', 'Deleting…') : t('永久刪除作品', 'Delete for good')}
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

/** One line on a project card: what is happening, or what to do next. */
function ProjectStanding({ project, hasSource }: { project: Project; hasSource: boolean }) {
  const run = project.standing?.production
  const [tone, text] = !hasSource ? ['next', t('待選素材資料夾', 'Choose footage')]
    : !run && !project.standing?.footage_checked ? ['next', t('待檢查素材', 'Check footage')]
      : !run ? ['ready-start', t('可開始製作', 'Ready to cut')]
        : ['queued', 'running'].includes(run.state) ? ['active', t('AI 製作中', 'AI at work')]
          : run.state === 'succeeded' ? ['done', t('可審片', 'Ready to review')]
            : run.state === 'cancelled' ? ['idle', t('已停止 · 有草稿', 'Stopped · draft')]
              : run.error_code === 'provider_usage_limit' ? ['problem', t('額度不足 · 可續剪', 'Quota · resume')]
                : ['delivery_blocked', 'provider_stopped_early'].includes(run.error_code ?? '') ? ['problem', t('需確認細節', 'Needs a look')]
                  : ['problem', t('未完成 · 有草稿', 'Incomplete · draft')]
  return <span className={`project-next is-${tone}`}><i aria-hidden="true" />{text}</span>
}

/** A still from the project's own film or footage; the film icon stands in until one exists. */
function ProjectCover({ projectId, version, durationSeconds }: { projectId: string; version: string; durationSeconds?: number }) {
  const [failed, setFailed] = useState<string | null>(null)
  const showStill = failed !== version
  return (
    <span className={`project-cover ${showStill ? 'has-still' : ''}`} aria-hidden="true">
      {showStill
        ? <img src={`/api/projects/${projectId}/cover?v=${encodeURIComponent(version)}`} alt="" loading="lazy" onError={() => setFailed(version)} />
        : <StudioIcon name="film" size={32} />}
      {durationSeconds !== undefined && durationSeconds > 0 && (
        <span className="project-duration">{clock(Math.round(durationSeconds))}</span>
      )}
    </span>
  )
}

function DirectoryCard({
  reference,
  busy,
  onChoose,
  onRemove,
  onCancel,
}: {
  reference?: DirectoryReference
  busy: boolean
  onChoose: () => void
  onRemove: () => void
  onCancel: () => void
}) {
  const copy = reference ? availabilityCopy[reference.availability] : null
  return (
    <article className={`directory-card ${reference ? 'has-directory' : ''}`}>
      <div className="directory-icon" aria-hidden="true"><span /></div>
      <div className="directory-content">
        <div className="directory-title-row">
          <div className="inline-title-help">
            <h3>{t('素材資料夾', 'Footage folder')}</h3>
            {reference && (
              <HelpPopover label={t('資料夾說明', 'About this folder')}>
                <p>{t('只取消連結、不刪原始檔；未重選前無法新剪影片，已完成的影片會保留。', 'Unlinking never deletes original files. You cannot start a new film until another folder is chosen; finished films stay.')}</p>
              </HelpPopover>
            )}
          </div>
          {reference && <span className={`availability ${reference.availability}`}>{copy?.label}</span>}
        </div>
        {reference ? (
          <>
            <div className="selected-path">
              <strong title={reference.display_path}>{reference.display_name}</strong>
            </div>
            {reference.availability !== 'available' && <p className="directory-help">{copy?.help}</p>}
            <div className="directory-actions">
              <button type="button" className="button secondary directory-choose" aria-busy={busy} onClick={() => { if (!busy) onChoose() }}>
                {busy ? <><span className="button-spinner" aria-hidden="true" />{t('等待選擇資料夾…', 'Waiting for a folder…')}</> : t('重新選擇資料夾', 'Choose another folder')}
              </button>
              {busy
                ? <button type="button" className="link-button directory-quiet" onClick={onCancel}>{t('取消選擇', 'Cancel')}</button>
                : <button type="button" className="link-button directory-quiet" onClick={onRemove}>{t('不用這個資料夾', 'Stop using this folder')}</button>}
            </div>
          </>
        ) : (
          <p className="directory-help">{t('尚未選擇資料夾', 'No folder chosen yet')}</p>
        )}
      </div>
    </article>
  )
}

const nextSteps = localized(() => [t('建立作品', 'Create project'), t('選素材資料夾', 'Choose footage'), t('設定並開始製作', 'Set up & start')])

/** Three steps to a first film; the card names the one to do now and holds its button. Once a film
 * exists the same card leads to it, and making another is the quieter choice. */
function NextStep({ step, usable, busy, checking, film, choosing, onInspect, onStart, onWatch, onAnother }: {
  step: 1 | 2 | 3
  usable: number | null
  busy: boolean
  checking: boolean
  choosing: boolean
  film: 'none' | 'working' | 'ready'
  onInspect: () => void
  onStart: () => void
  onWatch: () => void
  onAnother: () => void
}) {
  if (step === 3 && film !== 'none') {
    return (
      <section className="next-step is-step-3 has-film" aria-label={t('下一步', 'Next step')}>
        <div className="next-step-body">
          <div><strong>{film === 'working' ? t('AI 正在剪這支片', 'The AI is cutting the film') : t('影片做好了', 'Your film is ready')}</strong>
            <p>{film === 'working' ? t('可以去看進度，或先離開，做完會通知你。', 'Watch its progress, or leave it; you are told when it is done.') : t('看看影片、記下要改的地方，交給 AI 修改。', 'Watch it, note what to change and hand it to the AI.')}</p></div>
          <div className="next-step-actions">
            {film === 'ready' && <button type="button" className="button secondary" disabled={busy} onClick={onAnother}>{t('重新剪一支', 'Make another film')}</button>}
            <button type="button" className="button primary" disabled={busy} onClick={onWatch}>{film === 'working' ? t('看製作進度', 'See progress') : t('看影片', 'Watch the film')}</button>
          </div>
        </div>
      </section>
    )
  }
  // The three steps read down the card; the one to do now says what it needs and, past the first, holds its button.
  // Choosing the folder happens on the right, in the media bin, so it is said here and not repeated.
  const [title, detail, action] = step === 1
    ? [nextSteps[1], choosing ? t(`${pickerOwner()} 的選擇視窗開著，選好資料夾就會自動檢查素材。`, `The ${pickerOwner()} window is open; footage is checked once you pick a folder.`) : t('在右邊選擇素材資料夾，選好後自動檢查可用素材。', 'Choose the footage folder on the right; usable files are checked automatically.'), null]
    : step === 2
      ? [checking ? t('正在檢查素材…', 'Checking footage…') : t('檢查素材', 'Check footage'), checking ? t('完成後就能設定影片。', 'You can set up the film once it is done.') : t('確認哪些影音檔可用。', 'See which files can be edited.'), checking ? null : <button key="inspect" type="button" className="button primary" disabled={busy} onClick={onInspect}>{t('檢查素材', 'Check footage')}</button>]
      : [nextSteps[2], usable !== null ? t(`${usable.toLocaleString()} 個素材可用，可以開始設定影片。`, `${usable.toLocaleString()} usable media files ready.`) : t('可以開始設定影片。', 'Ready to set up your film.'), <button key="start" type="button" className="button primary" disabled={busy} onClick={onStart}>{t('前往設定與製作', 'Set up & start')}</button>]
  const now = step === 3 ? 3 : 2
  return (
    <section className={`next-step is-step-${step}`} aria-label={t('步驟', 'Steps')}>
      <ol className="next-step-track">
        {nextSteps.map((name, index) => {
          const number = index + 1
          const state = number < now ? 'is-done' : number === now ? 'is-now' : ''
          return (
            <li key={number} className={state} aria-current={number === now ? 'step' : undefined}>
              <span className="next-step-mark" aria-hidden="true">{number < now ? <StudioIcon name="check" size={14} /> : number}</span>
              <div className="next-step-text">
                <strong>{number === now ? title : name}</strong>
                {number === now && <p>{detail}</p>}
                {number === now && action}
              </div>
            </li>
          )
        })}
      </ol>
    </section>
  )
}

/** The footage check in one sentence: how many clips can be cut, and why the rest are not counted. */
function footageSentence(counts: { usable: number; issues: number; ignored: number }): string {
  const total = counts.usable + counts.issues + counts.ignored
  const zh = [`檢查了 ${total.toLocaleString()} 個檔案：${counts.usable.toLocaleString()} 段影片或聲音可以剪`,
    counts.issues ? `${counts.issues.toLocaleString()} 個讀不太到，打開下方清單看原因` : '',
    counts.ignored ? `另外 ${counts.ignored.toLocaleString()} 個不是影音檔（例如照片、文件），先略過` : ''].filter(Boolean).join('，') + '。'
  const en = [`Checked ${total.toLocaleString()} files: ${counts.usable.toLocaleString()} video or sound clips can be edited`,
    counts.issues ? `${counts.issues.toLocaleString()} could not be read well (see why in the list below)` : '',
    counts.ignored ? `and ${counts.ignored.toLocaleString()} are not video or sound (such as photos or documents), so they are skipped` : ''].filter(Boolean).join('; ') + '.'
  return t(zh, en)
}

function resolutionLabel(item: InventoryItem): string | null {
  const video = item.streams.find((stream) => stream.kind === 'video')
  const width = Number(video?.details?.width)
  const height = Number(video?.details?.height)
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return null
  const shortSide = Math.min(width, height)
  const tier = shortSide >= 2160 ? '4K' : shortSide >= 1080 ? '1080p' : shortSide >= 720 ? '720p' : `${Math.round(width)}×${Math.round(height)}`
  const shape = height > width ? t('直式', 'Vertical') : width > height ? t('橫式', 'Landscape') : t('方形', 'Square')
  return `${tier} · ${shape}`
}

function subfolderOf(relativePath: string, displayName: string): string | null {
  if (!relativePath || relativePath === displayName) return null
  const slash = relativePath.lastIndexOf('/')
  return slash > 0 ? relativePath.slice(0, slash) : null
}

function AssetCard({ projectId, item }: { projectId: string; item: InventoryItem }) {
  const [thumbFailed, setThumbFailed] = useState(false)
  const durationRaw = item.probe?.duration_seconds
  const duration = typeof durationRaw === 'string' || typeof durationRaw === 'number' ? Number(durationRaw) : NaN
  const hasDuration = Number.isFinite(duration) && duration > 0
  const hasAudio = item.streams.some((stream) => stream.kind === 'audio')
  const res = resolutionLabel(item)
  const folder = subfolderOf(item.relative_path, item.display_name)
  const canThumb = (item.kind === 'video' || item.kind === 'image') && item.status === 'usable' && !thumbFailed
  const specs = item.status === 'needs_attention'
    ? [item.issue_code ? itemIssueCopy[item.issue_code] ?? t('需要確認', 'Needs checking') : t('需要確認', 'Needs checking')]
    : [
        res,
        item.kind === 'video' ? (hasAudio ? t('有聲', 'Audio') : t('無聲', 'Silent')) : null,
        item.kind === 'audio' && hasDuration ? clock(Math.round(duration)) : null,
        formatBytes(item.size_bytes),
      ].filter(Boolean) as string[]

  return (
    <article className={`media-tile is-${item.kind} is-${item.status}`}>
      <div className="media-tile-thumb">
        {canThumb ? (
          <img
            src={`/api/projects/${encodeURIComponent(projectId)}/inventory/assets/${encodeURIComponent(item.asset_id)}/thumb`}
            alt={item.display_name}
            loading="lazy"
            onError={() => setThumbFailed(true)}
          />
        ) : (
          <span className="media-tile-placeholder" aria-hidden="true">
            {item.kind === 'video' ? <StudioIcon name="film" size={26} /> : item.kind === 'audio' ? <StudioIcon name="play" size={22} /> : <StudioIcon name="folder" size={24} />}
          </span>
        )}
        {hasDuration && item.kind === 'video' && <span className="media-tile-duration">{clock(Math.round(duration))}</span>}
        {item.status === 'needs_attention' && <span className="media-tile-flag">{t('需確認', 'Check')}</span>}
      </div>
      <div className="media-tile-body">
        <strong title={item.relative_path}>{item.display_name}</strong>
        {folder && <span className="media-tile-folder" title={item.relative_path}>{folder}</span>}
        <span className="media-tile-specs">{specs.map((spec) => <span key={spec}>{spec}</span>)}</span>
      </div>
    </article>
  )
}

function FootageMusicBin({ projectId, inventoryId, sourceReady }: { projectId: string; inventoryId: string | null; sourceReady: boolean }) {
  const [tracks, setTracks] = useState<FootageMusic[]>([])
  const [loadedKey, setLoadedKey] = useState<string | null>(null)
  const key = sourceReady && inventoryId ? `${projectId}:${inventoryId}` : null
  const player = useRef<HTMLAudioElement>(null)
  const [playing, setPlaying] = useState<string | null>(null)
  function listen(track: FootageMusic) {
    const element = player.current
    if (!element) return
    if (playing === track.version_id) { element.pause(); setPlaying(null); return }
    element.src = track.media_url
    setPlaying(track.version_id)
    void element.play().catch(() => setPlaying(null))
  }
  useEffect(() => {
    if (!key) return
    let active = true
    void getFootageMusic(projectId)
      .then((files) => { if (active) { setTracks(files); setLoadedKey(key) } })
      .catch(() => { if (active) { setTracks([]); setLoadedKey(key) } })
    return () => { active = false }
  }, [key, projectId])
  if (!key || loadedKey !== key || tracks.length === 0) return null
  return (
    <section className="materials-music" aria-labelledby="materials-music-title">
      <div className="materials-music-head">
        <h2 id="materials-music-title">{t('素材資料夾裡的音樂', 'Music in the footage folder')}</h2>
        <span className="materials-music-count">{t(`${tracks.length} 首`, `${tracks.length} ${plural(tracks.length, 'track', 'tracks')}`)}</span>
      </div>
      <ul className="materials-music-list">
        {tracks.map((track) => {
          const on = playing === track.version_id
          return (
            <li key={track.version_id}>
              <button type="button" className="materials-music-play" aria-pressed={on} aria-label={on ? t(`停止試聽 ${track.name}`, `Stop ${track.name}`) : t(`試聽 ${track.name}`, `Listen to ${track.name}`)} onClick={() => listen(track)}>
                <StudioIcon name={on ? 'pause' : 'play'} size={16} />
              </button>
              <strong title={track.name}>{track.name}</strong>
              {track.duration_seconds != null && <span className="materials-music-time">{clock(Math.round(track.duration_seconds))}</span>}
            </li>
          )
        })}
      </ul>
      <audio ref={player} preload="none" onEnded={() => setPlaying(null)} />
    </section>
  )
}

function InventorySection({
  projectId,
  summary,
  page,
  loading,
  sourceReady,
  actionBusy,
  onStart,
  onCancel,
  onLoadMore,
  loadingMore,
  loadMoreError,
  addSlot,
  choosing,
  onChoose,
  onCancelChoose,
}: {
  projectId: string
  summary: InventorySummary | null
  page: InventoryItemsPage | null
  loading: boolean
  sourceReady: boolean
  actionBusy: boolean
  onStart: () => void
  onCancel: (run: InventoryRun) => void
  onLoadMore: () => void
  loadingMore: boolean
  loadMoreError: string | null
  /** The macOS folder picker is open for the footage folder. */
  choosing: boolean
  onChoose: () => void
  onCancelChoose: () => void
  /** The drop-in tile for adding more footage; sits at the end of the bin like a free slot. */
  addSlot?: ReactNode
}) {
  const [group, setGroup] = useState<'all' | 'video' | 'audio' | 'image' | 'ignored'>('all')
  const latest = summary?.latest ?? null
  const current = summary?.current ?? null
  const active = latest !== null && ['queued', 'running', 'cancelling'].includes(latest.state)
  const failed = latest !== null && ['failed', 'cancelled', 'interrupted'].includes(latest.state)
  const allItems: InventoryItem[] = page?.items ?? []
  const mediaItems = allItems.filter((item) => item.status !== 'ignored')
  const videoItems = mediaItems.filter((item) => item.kind === 'video')
  const audioItems = mediaItems.filter((item) => item.kind === 'audio')
  const imageItems = mediaItems.filter((item) => item.kind === 'image')
  const ignoredItems = allItems.filter((item) => item.status === 'ignored')
  const isSystemHidden = (item: InventoryItem) => item.display_name.startsWith('._') || item.display_name === '.DS_Store'
  const realIgnored = ignoredItems.filter((item) => !isSystemHidden(item))
  const sysIgnored = ignoredItems.filter(isSystemHidden)
  const shownMedia = group === 'video' ? videoItems : group === 'audio' ? audioItems : group === 'image' ? imageItems : mediaItems
  const canStart = sourceReady && !actionBusy && !active
  const breakdown = [
    videoItems.length > 0 ? t(`${videoItems.length} 影片`, `${videoItems.length} video`) : null,
    audioItems.length > 0 ? t(`${audioItems.length} 音訊`, `${audioItems.length} audio`) : null,
    imageItems.length > 0 ? t(`${imageItems.length} 圖片`, `${imageItems.length} ${plural(imageItems.length, 'photo', 'photos')}`) : null,
  ].filter(Boolean).join('、')
  const alignedSentence = page && page.items.length > 0
    ? t(
        `共 ${mediaItems.length.toLocaleString()} 個可用素材${breakdown ? `（${breakdown}）` : ''}。`,
        `${mediaItems.length.toLocaleString()} usable media files${breakdown ? ` (${breakdown})` : ''}.`,
      )
    : (current ? footageSentence(current.counts) : '')

  return (
    <section className="inventory-section" aria-labelledby="inventory-title">
      <div className="inventory-heading">
        <div className="inline-title-help">
          <h2 id="inventory-title">{t('素材媒體庫', 'Media bin')}</h2>
          <HelpPopover label={t('素材媒體庫說明', 'About media bin')}>
            <p>{t('依類型整理所有可用影片、音訊與略過檔案；不改動任何原始檔。', 'Grouped by type with thumbnails and skipped files; your originals stay untouched.')}</p>
          </HelpPopover>
        </div>
        {!active && latest && (
          <IconButton
            icon="refresh"
            label={actionBusy ? t('正在準備…', 'Getting ready…') : t('重新檢查素材', 'Check footage again')}
            onClick={onStart}
            disabled={!canStart}
          />
        )}
      </div>

      {!sourceReady && (
        // The whole area picks the folder; while macOS's window is open it says so in the same place.
        <div className="inventory-empty inventory-choose-area">
          <button type="button" className="inventory-choose" aria-busy={choosing} aria-describedby="inventory-choose-note"
            onClick={() => { if (!choosing) onChoose() }}>
            <span className="inventory-empty-icon" aria-hidden="true"><StudioIcon name="folder" size={28} /></span>
            <strong>{current ? t('重新確認素材資料夾', 'Confirm the footage folder again') : t('選擇素材資料夾', 'Choose the footage folder')}</strong>
            <span id="inventory-choose-note" className="inventory-choose-note">{choosing
              ? t(`請在 ${pickerOwner()} 的視窗選資料夾。沒看到的話，它可能在瀏覽器後面。`, `Pick the folder in the ${pickerOwner()} window. If you cannot see it, it may be behind the browser.`)
              : t('支援 MP4、MOV、WAV、MP3、JPG 等常見格式。Clipen 只讀取素材資訊，不會移動或改動原始檔。', 'MP4, MOV, WAV, MP3, JPG and other common formats. Clipen only reads them; your originals are never moved or changed.')}</span>
            <span className="button primary inventory-choose-button">{choosing
              ? <><span className="button-spinner" aria-hidden="true" />{t('等待選擇資料夾…', 'Waiting for a folder…')}</>
              : current ? t('重新選擇資料夾', 'Choose the folder again') : t('選擇資料夾', 'Choose folder')}</span>
          </button>
          {choosing && <button type="button" className="link-button inventory-choose-cancel" onClick={onCancelChoose}>{t('取消選擇', 'Cancel')}</button>}
        </div>
      )}

      {sourceReady && loading && !summary && (
        <div className="inventory-empty" role="status">
          <span className="small-spinner" aria-hidden="true" />
          <div><strong>{t('正在讀取上次檢查狀態', 'Reading the last check')}</strong></div>
        </div>
      )}

      {sourceReady && !loading && !latest && (
        <div className="inventory-empty">
          <span className="inventory-mark" aria-hidden="true" />
          <div><strong>{t('尚未檢查素材', 'Not checked yet')}</strong></div>
        </div>
      )}

      {latest && active && (
        <div className="inventory-progress" role="status" aria-live="polite">
          <div className="progress-main">
            <span className="small-spinner" aria-hidden="true" />
            <div>
              <strong>{latest.state === 'cancelling' ? t('正在安全停止…', 'Stopping safely…') : t('正在檢查素材…', 'Checking the footage…')}</strong>
              <p>{t(`已找到 ${latest.counts.discovered.toLocaleString()} 個檔案，已讀取 ${latest.counts.probed.toLocaleString()} 個媒體資訊。`, `Found ${latest.counts.discovered.toLocaleString()} files, read ${latest.counts.probed.toLocaleString()} of them.`)}</p>
            </div>
          </div>
          <IconButton
            icon="stop"
            label={latest.state === 'cancelling' ? t('停止中…', 'Stopping…') : t('停止檢查', 'Stop check')}
            onClick={() => onCancel(latest)}
            disabled={actionBusy || latest.state === 'cancelling'}
          />
        </div>
      )}

      {latest && failed && (
        <div className={`inventory-outcome ${latest.state === 'failed' ? 'has-error' : ''}`} role="status">
          <span className="outcome-symbol" aria-hidden="true">{latest.state === 'failed' ? '!' : '×'}</span>
          <div>
            <div className="inline-title-help">
              <strong>{latest.state === 'failed' ? t('這次檢查沒有完成', 'The check did not finish') : latest.state === 'cancelled' ? t('檢查已取消', 'Check cancelled') : t('檢查已安全中斷', 'Check stopped safely')}</strong>
              <HelpPopover label={t('檢查失敗說明', 'About failed check')}>
                <p>{t('素材沒有被修改，你可以隨時重新檢查。', 'Your footage was not changed; check again any time.')}</p>
                {current && current.run_id !== latest.run_id && <p>{t('下方仍保留上次成功的檢查結果。', 'The last successful check is still shown below.')}</p>}
              </HelpPopover>
            </div>
            <p>{latest.error_code ? inventoryErrorCopy[latest.error_code] ?? t('請重新試一次。', 'Try checking again.') : t('可隨時重新檢查。', 'Check again any time.')}</p>
          </div>
        </div>
      )}

      {current && sourceReady && (
        <div className="inventory-results">
          {/* What was skipped is said once, here; the skipped list opens from this line, not from the type filters. */}
          <p className="inventory-sentence">
            {alignedSentence}
            {page && page.items.length > 0 && realIgnored.length > 0 && <> <button type="button" className="link-button" onClick={() => setGroup(group === 'ignored' ? 'all' : 'ignored')}>
              {group === 'ignored' ? t('回到全部媒體', 'Back to all media') : t(`另略過 ${realIgnored.length.toLocaleString()} 個非影音檔`, `${realIgnored.length.toLocaleString()} non-media ${plural(realIgnored.length, 'file', 'files')} skipped`)}
            </button></>}
            {page && page.items.length > 0 && sysIgnored.length > 0 && <> {t(`另有 ${sysIgnored.length.toLocaleString()} 個 macOS 隱藏檔（._*）已自動略過。`, `${sysIgnored.length.toLocaleString()} macOS hidden ${plural(sysIgnored.length, 'file', 'files')} (._*) skipped automatically.`)}</>}
          </p>

          {page && page.total > 0 && (
            <div className="media-bin">
              <div className="media-bin-bar">
                <div className="media-bin-tabs" role="tablist" aria-label={t('依類型篩選素材', 'Filter media by type')}>
                  <button type="button" role="tab" aria-selected={group === 'all'} onClick={() => setGroup('all')}>{t(`全部媒體（${mediaItems.length}）`, `All media (${mediaItems.length})`)}</button>
                  {videoItems.length > 0 && <button type="button" role="tab" aria-selected={group === 'video'} onClick={() => setGroup('video')}>{t(`影片（${videoItems.length}）`, `Video (${videoItems.length})`)}</button>}
                  {audioItems.length > 0 && <button type="button" role="tab" aria-selected={group === 'audio'} onClick={() => setGroup('audio')}>{t(`音訊（${audioItems.length}）`, `Audio (${audioItems.length})`)}</button>}
                  {imageItems.length > 0 && <button type="button" role="tab" aria-selected={group === 'image'} onClick={() => setGroup('image')}>{t(`圖片（${imageItems.length}）`, `Photos (${imageItems.length})`)}</button>}
                </div>
                {page.next_offset !== null && <span className="media-bin-count">
                  {t('已載入 ', 'Loaded ')}<AnimatedNumber value={page.items.length} /> / <AnimatedNumber value={page.total} />
                </span>}
              </div>

              {group === 'ignored' ? (
                <ul className="skipped-files-list">
                  {realIgnored.map((item) => {
                    const folder = subfolderOf(item.relative_path, item.display_name)
                    return (
                      <li key={item.asset_id}>
                        <strong title={item.relative_path}>{item.display_name}</strong>
                        {folder && <span className="skipped-folder">{folder}</span>}
                        <span className="skipped-reason">{t('非影音檔，已略過', 'Not video or audio; skipped')}</span>
                        <span className="skipped-size">{formatBytes(item.size_bytes)}</span>
                      </li>
                    )
                  })}
                  {sysIgnored.length > 0 && (
                    <li className="skipped-system-row">
                      <span>{t(`另自動略過 ${sysIgnored.length} 個 macOS 系統隱藏檔（._*）`, `${sysIgnored.length} macOS hidden files (._*) auto-skipped`)}</span>
                    </li>
                  )}
                </ul>
              ) : (
                <>
                  <div className="media-bin-grid">
                    {shownMedia.map((item) => <AssetCard key={item.asset_id} projectId={projectId} item={item} />)}
                    {addSlot}
                  </div>
                </>
              )}

              {page.next_offset !== null && (
                <button
                  type="button"
                  className="button secondary media-bin-more"
                  data-tip={t('載入更多素材', 'Load more media')}
                  aria-label={t(`載入更多素材（尚餘 ${Math.max(0, page.total - page.items.length)} 項）`, `Load more media (${Math.max(0, page.total - page.items.length)} remaining)`)}
                  disabled={loadingMore}
                  onClick={onLoadMore}
                >
                  <StudioIcon name="plus" size={16} />
                  <span>{loadingMore ? t('載入中…', 'Loading…') : Math.max(0, page.total - page.items.length)}</span>
                </button>
              )}
              {loadMoreError && <p role="alert" className="inline-message error">{loadMoreError}</p>}
            </div>
          )}
        </div>
      )}

      {addSlot && !(current && sourceReady && page && page.total > 0) && <div className="media-bin-grid is-slot-only">{addSlot}</div>}
    </section>
  )
}

function MaterialsWorkspace({
  project,
  csrf,
  onProject,
  onBack,
  onDeleted,
  account,
}: {
  project: Project
  csrf: string
  onProject: (project: Project) => void
  onBack: () => void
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

  useEffect(() => {
    if (!projectSettingsOpen) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !deleting) setProjectSettingsOpen(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [projectSettingsOpen, deleting])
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
  const [filmBegun, setFilmBegun] = useState<boolean | null>(null)
  // Where a view puts its own tools: the right end of the project bar, so the page below keeps its height.
  const [toolSlot, setToolSlot] = useState<HTMLDivElement | null>(null)

  function selectStage(stage: WorkspaceStage) {
    // A step that is not open yet says what opens it instead of silently doing nothing.
    if (!stageAvailable(stage)) {
      setSelectedStage('materials'); setError(null)
      setNotice(source?.availability === 'available' ? t('先按下方的「檢查素材」，完成後就能使用這一步。', 'Press “Check footage” below first; this step opens once it is done.') : t('先選擇素材資料夾並按「檢查素材」，完成後就能使用這一步。', 'Choose the footage folder and press “Check footage” first; this step opens once it is done.'))
      document.getElementById('inventory-title')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      return
    }
    setSelectedStage(stage)
    window.scrollTo(0, 0)
  }

  const source = project.directories.find((directory) => directory.role === 'source')
  // Which production view to open, asked again each time a button here leads there.
  const [productionView, setProductionView] = useState<{ view: ProductionView; nonce: number; seekSeconds?: number; seekVersionId?: string }>({ view: 'edit', nonce: 0 })
  function openProduction(view: ProductionView, seekSeconds?: number, seekVersionId?: string) {
    setProductionView((current) => ({ view, nonce: current.nonce + 1, seekSeconds, seekVersionId }))
    selectStage('production')
  }
  // The footage page reads where the project stands from the same place as its card on the home page.
  const showingMaterials = (selectedStage ?? 'materials') === 'materials'
  useEffect(() => {
    if (!showingMaterials) return
    let mounted = true
    getProject(project.project_id).then((latest) => { if (mounted) onProject(latest) }).catch(() => { /* The card's last reading stays. */ })
    return () => { mounted = false }
  }, [showingMaterials, project.project_id, lang]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    let mounted = true
    getInventory(project.project_id)
      .then((result) => { if (mounted) setInventory(result) })
      .catch((caught) => { if (mounted) setError(errorMessage(caught)) })
      .finally(() => { if (mounted) setInventoryLoading(false) })
    return () => { mounted = false }
  }, [project.project_id, project.revision, lang])

  const latestState = inventory?.latest?.state
  // "The check has started" is only true while it runs; once it ends the outcome speaks for itself.
  const checkStartedNotice = useRef<string | null>(null)
  useEffect(() => {
    if (!latestState || ['queued', 'running', 'cancelling'].includes(latestState)) return
    const started = checkStartedNotice.current
    checkStartedNotice.current = null
    if (started) setNotice((current) => (current === started ? null : current))
  }, [latestState])
  useEffect(() => {
    if (!latestState || !['queued', 'running', 'cancelling'].includes(latestState)) return
    let mounted = true
    const timer = window.setInterval(() => {
      getInventory(project.project_id)
        .then((result) => { if (mounted) setInventory(result) })
        .catch(() => { /* A later poll or the global reconnect state can recover. */ })
    }, 650)
    return () => { mounted = false; window.clearInterval(timer) }
  }, [latestState, project.project_id])

  const currentInventoryId = source?.availability === 'available'
    ? inventory?.current?.run_id
    : undefined
  useEffect(() => {
    if (!currentInventoryId) return
    let mounted = true
    getInventoryItems(project.project_id, currentInventoryId)
      .then((result) => { if (mounted) { setInventoryPage(result); setInventoryMoreError(null) } })
      .catch((caught) => { if (mounted) setError(errorMessage(caught)) })
    return () => { mounted = false }
  }, [currentInventoryId, project.project_id])
  const visibleInventoryPage = inventoryPage?.inventory.run_id === currentInventoryId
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

  const recommendedStage: WorkspaceStage = !currentInventoryId
    ? 'materials'
    : 'production'

  function stageAvailable(stage: WorkspaceStage): boolean {
    if (stage === 'materials') return true
    return Boolean(currentInventoryId)
  }

  // A project opened with its footage already checked starts on the edit tab. One whose footage is checked
  // while it is open stays here: the person reads what was found and moves on with the button themselves.
  if (selectedStage === null && !inventoryLoading && !currentInventoryId) setSelectedStage('materials')
  const activeStage = selectedStage && stageAvailable(selectedStage)
    ? selectedStage
    : recommendedStage
  const hasFilm = filmBegun ?? Boolean(project.standing?.production || project.standing?.has_finished_film)
  const currentTab: WorkspaceStage | ProductionView = activeStage === 'materials' ? 'materials' : hasFilm ? shownView : 'new'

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
  async function saveDetails() {
    const edit = edits.current
    setSaving(true)
    setError(null)
    try {
      const updated = await updateProjectDetails(csrf, project, name, brief)
      // Typing during the save leaves the newer text to save next.
      setDirty(edits.current !== edit)
      onProject(updated)
    } catch (caught) {
      await recoverConflict(caught)
    } finally {
      setSaving(false)
    }
  }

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
      setInventory((previous) => ({ latest: run, current: previous?.current ?? null }))
      const started = t('素材檢查已開始，你可以留在這裡查看進度', 'The footage check has started; progress shows here')
      checkStartedNotice.current = started
      setNotice(started)
    } catch (caught) {
      await recoverConflict(caught)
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
      setInventory((previous) => ({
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

  // Each wait for the macOS picker; a cancelled or timed-out wait ignores whatever answers later.
  const pick = useRef(0)
  function cancelChoose() {
    pick.current += 1
    setBusyRole(null)
    setNotice(t(`已取消。如果 ${pickerOwner()} 的選擇視窗還開著，把它關掉就好。`, `Cancelled. If the ${pickerOwner()} window is still open, just close it.`))
  }

  async function choose(role: DirectoryRole) {
    if (busyRole) return
    const mine = ++pick.current
    setBusyRole(role)
    setError(null)
    setNotice(null)
    // The picker gives up by itself after five minutes; the page comes back a little after that regardless.
    const timer = window.setTimeout(() => {
      if (pick.current !== mine) return
      pick.current += 1
      setBusyRole(null)
      setNotice(t('沒有收到選擇，可以再按一次「選擇素材資料夾」。', 'No folder was chosen; press “Choose footage folder” again.'))
    }, 5 * 60 * 1000 + 15_000)
    try {
      const selection = await selectDirectory(csrf, role)
      if (pick.current !== mine) return
      if (!selection) { setNotice(t('沒有選資料夾。準備好再按一次就好。', 'No folder chosen. Press it again when ready.')); return }
      const updated = await saveDirectory(
        csrf,
        project,
        role,
        selection.selection_token,
      )
      onProject(updated)
      if (role === 'source') {
        try {
          const run = await startInventory(csrf, updated)
          setInventory((previous) => ({ latest: run, current: previous?.current ?? null }))
          const started = t('素材資料夾已選好，正在自動檢查可用素材…', 'Footage folder saved; checking usable files automatically…')
          checkStartedNotice.current = started
          setNotice(started)
        } catch {
          setNotice(t('素材資料夾已保存，請按「檢查素材」繼續。', 'Footage folder saved. Press “Check footage” to continue.'))
        }
      } else {
        setNotice(t('資料夾位置已保存', 'Folder saved'))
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
    if (!window.confirm(t('不再使用這個資料夾？只取消連結，不刪除檔案。', 'Stop using this folder? This only unlinks it; no files are deleted.'))) return
    setBusyRole(role)
    setError(null)
    setNotice(null)
    try {
      onProject(await removeDirectory(csrf, project, role))
      setNotice(t('已不再使用這個資料夾，裡面的檔案都沒有變動', 'No longer using this folder; the files in it are untouched'))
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
        <IconButton icon="more" tone="ghost" className="workspace-more" label={t('作品設定：名稱與刪除', 'Project settings: name and delete')}
          aria-haspopup="dialog" aria-expanded={projectSettingsOpen} onClick={() => setProjectSettingsOpen(true)} />
        <ol className="workspace-steps">
          {stages.map((stage) => {
            const footage = stageAvailable(stage.id === 'materials' ? 'materials' : 'production')
            const available = footage && (!stage.needsFilm || hasFilm)
            const current = stage.id === currentTab
            const why = !footage ? t('先選擇素材資料夾並檢查素材', 'Choose the footage folder and check it first')
              : !available ? t('開始製作後就能使用', 'Opens once a film is started')
                : stage.id === 'new' && hasFilm ? t('用同一批素材另剪一支，目前的影片會保留。', 'Cut another film from the same footage; the current one stays.') : undefined
            return <li key={stage.id}>
              <button type="button" data-stage={stage.id} aria-disabled={!available} data-tip={why} className={current ? 'is-active' : ''} aria-current={current ? 'page' : undefined}
                onClick={() => { if (!available && footage) return; if (stage.id === 'materials') selectStage('materials'); else openProduction(stage.id as ProductionView) }}>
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

          {activeStage === 'materials' && <div className="stage-view materials-stage">

          <div className="materials-columns materials-desk">
          <div className="materials-left">
          <NextStep step={!source || source.availability !== 'available' ? 1 : currentInventoryId ? 3 : 2}
            usable={inventory?.current?.counts.usable ?? null} busy={Boolean(busyRole) || inventoryActionBusy}
            checking={Boolean(inventory?.latest && ['queued', 'running', 'cancelling'].includes(inventory.latest.state))}
            film={filmStanding(project)} choosing={busyRole === 'source'}
            onInspect={() => void inspectMedia()} onStart={() => openProduction('new')}
            onWatch={() => openProduction('edit')}
            onAnother={() => { if (window.confirm(t('另做一支新影片，會再用一次製作的額度；目前這支保留。繼續？', 'Make another film from scratch? It uses about as much quota again; the current one stays.'))) openProduction('new') }} />

          {source && (
            <div className="directory-section">
              <div className="section-title-row">
                <div><h2>{t('素材位置', 'Footage')}</h2></div>
              </div>
              <DirectoryCard
                reference={source}
                busy={busyRole === 'source'}
                onChoose={() => void choose('source')}
                onRemove={() => void remove('source')}
                onCancel={cancelChoose}
              />
            </div>
          )}

          <FootageMusicBin projectId={project.project_id} inventoryId={currentInventoryId ?? null} sourceReady={source?.availability === 'available'} />

          </div>
          <div className="materials-right">
          <InventorySection
            projectId={project.project_id}
            summary={inventory}
            page={visibleInventoryPage}
            loading={inventoryLoading}
            sourceReady={source?.availability === 'available'}
            actionBusy={inventoryActionBusy}
            onStart={() => void inspectMedia()}
            onCancel={(run) => void stopInventory(run)}
            onLoadMore={() => void loadMoreInventory()}
            choosing={busyRole === 'source'}
            onChoose={() => void choose('source')}
            onCancelChoose={cancelChoose}
            loadingMore={inventoryMoreLoading}
            loadMoreError={inventoryMoreError}
            addSlot={source?.availability === 'available' ? <AddFootage csrf={csrf} projectId={project.project_id}
              hasFilm={filmStanding(project) !== 'none'}
              disabled={inventoryActionBusy || Boolean(inventory?.latest && ['queued', 'running', 'cancelling'].includes(inventory.latest.state))}
              onAdded={() => void inspectMedia()} /> : null}
          />
          </div>
          </div></div>}
          {activeStage === 'production' && currentInventoryId && <ProductionSection key={project.project_id} projectId={project.project_id} projectName={project.name} requestedView={productionView} csrf={csrf} brief={project.brief} sourceReady={source?.availability === 'available'} sourceFolderName={source?.display_name ?? null} usableClips={inventory?.current?.counts.usable ?? null} onShown={(view, begun) => { setShownView(view); setFilmBegun(begun) }} toolSlot={toolSlot}
            onAddFootage={() => { setSelectedStage('materials'); window.setTimeout(() => document.querySelector('.add-footage')?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 60) }} />}
        </section>
      </div>
          {projectSettingsOpen && createPortal(
            <div
              className="project-settings-modal-backdrop"
              role="presentation"
              onClick={(event) => {
                if (event.target === event.currentTarget && !deleting) setProjectSettingsOpen(false)
              }}
            >
              <div className="project-settings-modal" role="dialog" aria-modal="true" aria-labelledby="project-settings-modal-title">
                <div className="project-settings-modal-head">
                  <h2 id="project-settings-modal-title">{t('作品設定', 'Project settings')}</h2>
                  <button
                    type="button"
                    className="button secondary"
                    disabled={deleting}
                    onClick={() => setProjectSettingsOpen(false)}
                  >
                    {t('關閉', 'Close')}
                  </button>
                </div>
                <div className="project-settings-modal-body">
                  <form className="project-form" aria-labelledby="project-details-title" onSubmit={(event) => event.preventDefault()}>
                    <h3 id="project-details-title">{t('作品資料', 'Project details')}</h3>
                    <label htmlFor="workspace-name">{t('作品名稱', 'Project name')}</label>
                    <input
                      id="workspace-name"
                      maxLength={120}
                      value={name}
                      onChange={(event) => { setName(event.target.value); setDirty(true); setNotice(null) }}
                    />
                    <div className="form-footer">
                      <span>{!name.trim() ? t('作品名稱不能空白', 'The name cannot be empty') : t('修改會自動保存', 'Changes save automatically')}</span>
                      <span className={`save-state ${dirty ? 'unsaved' : ''}`} aria-live="polite"><span aria-hidden="true" />{saving ? t('保存中', 'Saving') : dirty ? t('尚未保存', 'Not saved') : t('已保存', 'Saved')}</span>
                    </div>
                  </form>

                  <section className="danger-zone" aria-labelledby="delete-project-title">
                    <div>
                      <h3 id="delete-project-title">{t('刪除作品', 'Delete project')}</h3>
                      <p>{t('只刪 Clipen 的作品資料，素材不會被刪除。', 'Deletes only Clipen\'s project data; your footage is not deleted.')}</p>
                    </div>
                    <label htmlFor="delete-project-confirmation">
                      {t(`輸入作品名稱「${project.name}」以確認`, `Type the project name “${project.name}” to confirm`)}
                    </label>
                    {deleteError && <p className="form-error" role="alert">{deleteError}</p>}
                    <div className="danger-actions">
                      <input
                        id="delete-project-confirmation"
                        value={deleteConfirmation}
                        onChange={(event) => setDeleteConfirmation(event.target.value)}
                        disabled={deleting}
                      />
                      <button
                        className="button danger-button"
                        type="button"
                        disabled={deleteConfirmation !== project.name || deleting}
                        onClick={() => void removeProject()}
                      >
                        {deleting ? t('正在刪除…', 'Deleting…') : t('永久刪除作品', 'Delete for good')}
                      </button>
                    </div>
                  </section>
                </div>
              </div>
            </div>,
            document.body,
          )}
    </main>
  )
}

/** The interface language, detected from the browser and changeable here at any time. */
function LanguageSwitch() {
  return (
    <div className="language-switch" role="group" aria-label={t('介面語言', 'Language')}>
      {([['zh-TW', '中文'], ['en', 'EN']] as const).map(([value, label]) => (
        <button key={value} type="button" lang={value} aria-pressed={locale === value} onClick={() => setLocale(value)}>{label}</button>
      ))}
    </div>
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
            serverUnavailable: !(caught instanceof ApiError),
          })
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
    const updateRoute = () => setSelectedProjectId(projectFromUrl())
    window.addEventListener('popstate', updateRoute)
    return () => window.removeEventListener('popstate', updateRoute)
  }, [])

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

  function navigate(project: Project | null) {
    const url = project ? `/?project=${encodeURIComponent(project.project_id)}` : '/'
    window.history.pushState(null, '', url)
    setSelectedProjectId(project?.project_id ?? null)
  }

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
  const providerReady = ready && application.status.provider.state === 'ready'

  // Inside a project the page header folds into the project bar: the logo rides on the back button and the AI
  // badge sits at the bar's right end, so the edit gets the header's whole row back.
  const inProject = ready && Boolean(selectedProject)
  const account = (
    <ProviderBadge ready={ready} providerReady={providerReady}
      csrf={ready ? application.status.session.csrf_token : ''}
      providerName={ready ? application.status.provider.name : ''}
      label={application.kind === 'connecting' ? t('正在連接', 'Connecting') : t('連線中斷', 'Disconnected')}
      footer={<div className="provider-popover-settings"><WhatsNewButton status={updates} /><GitHubLink /><LanguageSwitch /></div>} />
  )

  return (
    <div className={`app-shell${inProject ? ' is-in-project' : ''}`}>
      {!inProject && <header className="topbar">
        <button className="brand" onClick={() => navigate(null)} aria-label={t('Clipen 作品首頁', 'Clipen home')}><BrandMark />clipen</button>
        <div className="topbar-end">{account}</div>
      </header>}

      <div className="app-viewport">
        {application.kind === 'connecting' && (
          <main className="system-main"><section className="system-card is-connecting" aria-busy="true"><div className="system-card-body"><h1>{t('連接本機工作台…', 'Connecting to Clipen…')}</h1><p>{t('正在載入你的作品與 AI 狀態。', 'Loading your projects and AI status.')}</p><div className="ai-progress-track system-progress-track" aria-hidden="true"><span className="ai-progress-runner" /></div></div></section></main>
        )}

        {application.kind === 'failed' && (
          <main className="system-main"><section className="system-card warning" role="alert"><span className="notice-symbol">!</span><div><h1>{application.serverUnavailable ? t('Clipen 本機服務未啟動', 'Clipen isn\'t running') : t('本機工作台拒絕連線', 'Clipen refused the connection')}</h1><p>{application.message}</p>{application.serverUnavailable && <code>{t('clipen codex、clipen claude 或 clipen antigravity', 'clipen codex, clipen claude, or clipen antigravity')}</code>}</div></section></main>
        )}

        {ready && (
          <ProviderContext.Provider value={{ name: application.status.provider.name, id: application.status.provider.id }}>
            <ProviderNotice status={application.status} />
            <UpdateBanner status={updates} />
            {selectedProjectId && !selectedProject ? (
              <main className="system-main"><section className="system-card warning"><span className="notice-symbol">!</span><div><h1>{t('這個作品不存在或無法讀取', 'This project does not exist or cannot be read')}</h1><button className="button primary" onClick={() => navigate(null)}>{t('回到作品首頁', 'Back to home')}</button></div></section></main>
            ) : selectedProject ? (
              <MaterialsWorkspace key={selectedProject.project_id} project={selectedProject} csrf={application.status.session.csrf_token} onProject={replaceProject} onBack={() => navigate(null)} onDeleted={removeProject} account={account} />
            ) : (
              <ProjectHome
                projects={application.projects}
                csrf={application.status.session.csrf_token}
                onProjects={(projects) => setApplication({ ...application, projects })}
                onOpen={(project) => navigate(project)}
              />
            )}
          </ProviderContext.Provider>
        )}
      </div>
      <footer className="app-foot" aria-label={t('版本與語言', 'Version and language')}>
        <WhatsNewButton status={updates} />
        <GitHubLink />
        <LanguageSwitch />
      </footer>
    </div>
  )
}

export default App
