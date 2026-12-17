import { intl, locale, plural, setLocale, t } from './i18n'
import { ProviderBadge } from './ProviderBadge'
import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { EvidenceSection } from './EvidenceSection'
import { TranscriptResults } from './TranscriptResults'
import { ProductionSection } from './ProductionSection'
import type { FormEvent, ReactNode } from 'react'
import {
  ApiError,
  connectLocalSession,
  createProject,
  deleteProject,
  cancelInventory,
  cancelAnalysis,
  getAnalysis,
  getFootageMusic,
  getInventory,
  getInventoryItems,
  getProject,
  getStatus,
  listProjects,
  getWorkspaceLocation,
  removeDirectory,
  removeASR,
  resumeAnalysis,
  saveDirectory,
  selectDirectory,
  startInventory,
  startAnalysis,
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
  AnalysisRun,
  AnalysisSummary,
  Project,
  ProviderState,
  StatusPayload,
} from './api'
import { StudioIcon } from './StudioIcon'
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

type ApplicationState =
  | { kind: 'connecting' }
  | { kind: 'failed'; message: string; serverUnavailable: boolean }
  | { kind: 'ready'; status: StatusPayload; projects: Project[] }

type WorkspaceStage = 'materials' | 'production' | 'analysis'

const stages: Array<{ id: WorkspaceStage; label: string }> = [
  { id: 'materials', label: t('素材', 'Footage') },
  { id: 'production', label: t('剪輯', 'Edit') },
]

const toolStages: Array<{ id: WorkspaceStage; label: string }> = [
  { id: 'analysis', label: t('逐字稿（進階）', 'Transcripts (advanced)') },
]

function providerHelp(state: Exclude<ProviderState, 'ready'>, name: string): string {
  return {
    login_required: t(`完成 ${name} 登入後再重啟 Clipen。你仍可先建立作品與整理素材位置。`, `Sign in to ${name}, then restart Clipen. You can already create projects and choose footage.`),
    unsupported: t(`更新 ${name} CLI 後再重啟 Clipen。本機作品資料不受影響。`, `Update the ${name} CLI, then restart Clipen. Your projects are not affected.`),
    confinement_failed: t('安全隔離未通過，因此 Clipen 不會把任何作品資料交給 AI。', 'The safety sandbox check failed, so Clipen will not give the AI any project data.'),
    unavailable: t(`目前找不到 ${name} CLI。你仍可先建立作品與整理素材位置。`, `The ${name} CLI was not found. You can already create projects and choose footage.`),
  }[state]
}

const availabilityCopy: Record<DirectoryAvailability, { label: string; help: string }> = {
  available: { label: t('可使用', 'Available'), help: t('Clipen 只保存這個位置，不會修改裡面的檔案。', 'Clipen only remembers this folder and never changes the files in it.') },
  offline: { label: t('磁碟未連接', 'Drive not connected'), help: t('重新連接外接磁碟後，Clipen 會再次確認這個位置。', 'Reconnect the external drive and Clipen checks the folder again.') },
  changed: { label: t('位置已改變', 'Folder changed'), help: t('這個路徑現在指向不同資料夾，請重新選擇。', 'This path now points to a different folder. Choose it again.') },
  permission_required: { label: t('需要權限', 'Needs permission'), help: t('請重新選擇資料夾，讓 macOS 確認存取。', 'Choose the folder again so macOS can confirm access.') },
}

const inventoryErrorCopy: Record<string, string> = {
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
}

const itemIssueCopy: Record<string, string> = {
  entry_unreadable: t('無法讀取這個項目', 'Cannot read this item'),
  probe_unsupported: t('不支援的媒體格式', 'Unsupported format'),
  probe_unreadable: t('無法讀取媒體資訊', 'Cannot read media details'),
  probe_timeout: t('讀取媒體資訊逾時', 'Reading media details timed out'),
  probe_changed: t('檢查時檔案有變動', 'The file changed during the check'),
  probe_entry_unreadable: t('無法讀取檔案', 'Cannot read the file'),
  probe_entry_not_regular: t('檔案位置已改變', 'The file moved'),
}

const analysisErrorCopy: Record<string, string> = {
  controller_restarted: t('Clipen 上次關閉時仍在分析。已保存的音訊與逐字稿切塊仍在，可以接續。', 'Clipen closed during the analysis. The saved audio and transcript chunks are still there, so it can continue.'),
  controller_stopped: t('Clipen 關閉時已安全停止分析，可以從停下的地方接續。', 'Clipen stopped the analysis safely when it closed; it can continue from the checkpoint.'),
  ffmpeg_unavailable: t('找不到 FFmpeg，無法準備語音辨識需要的音訊。', 'FFmpeg was not found, so the audio for speech recognition cannot be prepared.'),
  asr_runtime_unavailable: t('本機語音辨識執行環境目前無法使用。', 'Local speech recognition is not available right now.'),
  asr_model_changed: t('語音辨識模型內容已改變，為避免混用結果，這次分析已停止。', 'The speech model changed, so the analysis stopped rather than mix results.'),
  scope_changed: t('素材檢查結果已改變，請重新確認分析範圍。', 'The footage check changed. Confirm the analysis scope again.'),
  root_changed: t('外接磁碟上的素材位置已改變，這次沒有執行語音辨識。請重新檢查素材後再試。', 'The footage folder on the external drive changed, so no speech recognition ran. Check the footage again and retry.'),
  root_unavailable: t('目前無法讀取素材磁碟，這次沒有執行語音辨識。', 'The footage drive cannot be read, so no speech recognition ran.'),
  preparation_all_items_failed: t('所有可分析素材都在語音辨識前失敗，沒有產生可用逐字稿。', 'Every clip failed before speech recognition, so there are no usable transcripts.'),
}

const analysisBlockedCopy: Record<string, string> = {
  inventory_required: t('請先完成素材檢查。', 'Check the footage first.'),
  preparation_empty: t('目前沒有可進行口語分析的影音素材。', 'There is no footage with speech to analyse.'),
  root_unavailable: t('目前無法讀取素材磁碟，請確認外接硬碟已連接。', 'The footage drive cannot be read. Check the external drive is connected.'),
  root_changed: t('素材資料夾已改變，請先重新選擇並檢查素材。', 'The footage folder changed. Choose it again and check the footage.'),
}

const asrSetupErrorCopy: Record<string, string> = {
  asr_runtime_create_failed: t('無法建立隔離的執行環境，請確認磁碟空間後再試一次。', 'Could not create the isolated environment. Check disk space and try again.'),
  asr_runtime_install_failed: t('語音辨識工具下載或安裝失敗，請確認網路後再試一次。', 'Downloading or installing speech recognition failed. Check the network and try again.'),
  asr_disk_space_insufficient: t('磁碟空間不足，請至少保留約 3.5 GB 可用空間後再安裝。', 'Not enough disk space. Free about 3.5 GB, then install.'),
  asr_disk_space_unavailable: t('目前無法確認安裝磁碟的可用空間。', 'Could not check the free space on the install disk.'),
  asr_runtime_install_timeout: t('安裝時間超過安全上限，已停止這次設定。', 'Installing took too long and was stopped.'),
  asr_download_failed: t('模型下載失敗，請確認網路後再試一次。', 'The model download failed. Check the network and try again.'),
  asr_download_verification_failed: t('下載的模型未通過完整性驗證，Clipen 沒有啟用它。', 'The downloaded model failed its integrity check, so Clipen did not use it.'),
  asr_model_invalid: t('模型檔案不完整，Clipen 沒有啟用它。', 'The model files are incomplete, so Clipen did not use them.'),
  asr_receipt_invalid: t('安裝紀錄不完整，請清除後重新安裝。', 'The install record is incomplete. Clear it and install again.'),
  asr_setup_cleanup_failed: t('未完成的暫存內容無法清除，請重新啟動 Clipen 再試一次。', 'Leftover temporary files could not be cleared. Restart Clipen and try again.'),
}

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
    <section className="create-panel" aria-labelledby="create-title">
      <div className="create-panel-head">
        <h2 id="create-title">{t('先替這次剪輯取個名字', 'Name this project first')}</h2>
        <ol className="create-steps" aria-label={t('建立步驟', 'Steps')}>
          <li><span>1</span>{t('建立作品', 'Create project')}</li>
          <li><span>2</span>{t('選素材資料夾', 'Choose footage')}</li>
          <li><span>3</span>{t('設定並開始製作', 'Set up & start')}</li>
        </ol>
        {template && <p className="create-panel-template">{t('已選樣板：', 'Template: ')}<strong>{template}</strong></p>}
      </div>
      <form onSubmit={submit}>
        <label htmlFor="create-project-name">{t('作品名稱', 'Project name')}</label>
        <input
          id="create-project-name"
          type="text"
          autoFocus
          maxLength={120}
          placeholder={t('例如：手沖咖啡教學', 'For example: Tokyo trip 2026')}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        {!name.trim() && <p className="form-hint">{t(`沒填名稱就叫「${fallbackName}」，之後可以改。`, `Left empty, it is called “${fallbackName}”; you can rename it later.`)}</p>}
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="form-actions">
          <button type="button" className="button secondary" onClick={onCancel} disabled={busy}>{t('取消', 'Cancel')}</button>
          <button type="submit" className="button primary" disabled={busy}>
            {busy ? t('正在建立…', 'Creating…') : t('建立作品', 'New project')}
          </button>
        </div>
      </form>
    </section>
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
  const [creating, setCreating] = useState(false)
  const [template, setTemplate] = useState<(TemplateChoice & { name: string }) | null>(null)
  const [query, setQuery] = useState('')
  const [sortBy, setSortBy] = useState<'recent' | 'created' | 'name' | 'duration'>('recent')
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
    else if (sortBy === 'name') list.sort((a, b) => a.name.localeCompare(b.name, intl))
    else if (sortBy === 'duration') list.sort((a, b) => (b.standing?.duration_seconds ?? -1) - (a.standing?.duration_seconds ?? -1))
    else list.sort((a, b) => Date.parse(b.last_activity_at ?? b.updated_at) - Date.parse(a.last_activity_at ?? a.updated_at))
    return list
  }, [projects, query, sortBy])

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
    <main className="home-main">
      <section className="home-heading">
        <div>
          <h1>{t('你的作品', 'Your projects')}</h1>
          {location && <p className="home-location" title={location.path}>{t(`資料位置：${folderName(location.path)}`, `Data location: ${folderName(location.path)}`)}</p>}
        </div>
        {/* With no projects yet, the empty state below holds the one way to start. */}
        {!creating && projects.length > 0 && (
          <button className="button primary create-button" onClick={() => create(null)}>
            <span aria-hidden="true">＋</span> {t('建立作品', 'New project')}
          </button>
        )}
      </section>

      {creating && (
        <CreateProjectPanel
          csrf={csrf}
          template={template?.name ?? null}
          onCreated={created}
          onCancel={() => setCreating(false)}
        />
      )}

      {!creating && projects.length === 0 && location && location.others.length > 0 && (
        <section className="home-other-locations" role="status">
          <p>{t(`這裡（${location.path}）還沒有作品，但其他資料位置有：`, `No projects here (${location.path}), but other data locations have some:`)}</p>
          <ul>{location.others.slice(0, 3).map((other) => <li key={other.path}><strong>{other.path}</strong>{t(`：${other.project_count} 個作品`, `: ${other.project_count} ${other.project_count === 1 ? 'project' : 'projects'}`)}</li>)}</ul>
          <p>{t('Clipen 讀的是啟動時所在資料夾裡的作品。要看那些作品，請關掉 Clipen，在終端機切到那個資料夾（cd）後再啟動。資料都還在，沒有被移動或刪除。', 'Clipen shows the projects of the folder it was started from. To see those, quit Clipen, change to that folder in Terminal (cd) and start it again. Nothing was moved or deleted.')}</p>
        </section>
      )}
      {!creating && projects.length === 0 && (
        <section className="empty-projects" aria-labelledby="empty-title">
          <img className="empty-logo" src="/favicon.svg" alt="Clipen" width={40} height={40} />
          <h2 id="empty-title">{t('把素材丟進來，AI 幫你剪第一版', 'Drop your footage in, and AI cuts your first version')}</h2>
          <button className="button primary" onClick={() => create(null)}>{t('建立第一個作品', 'Create your first project')}</button>
          <ol className="empty-steps" aria-label={t('建立步驟', 'Steps')}>
            <li><span>1</span>{t('建立作品', 'Create project')}</li>
            <li><span>2</span>{t('選素材資料夾', 'Choose footage')}</li>
            <li><span>3</span>{t('設定並開始製作', 'Set up & start')}</li>
          </ol>
        </section>
      )}

      {!creating && projects.length > 0 && (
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
                placeholder={t('搜尋作品名稱或樣板…', 'Search projects or templates…')}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
              <select
                className="project-sort"
                aria-label={t('作品排序', 'Sort projects')}
                value={sortBy}
                onChange={(event) => setSortBy(event.target.value as 'recent' | 'created' | 'name' | 'duration')}
              >
                <option value="recent">{t('最近活動', 'Recent activity')}</option>
                <option value="created">{t('建立時間', 'Date created')}</option>
                <option value="name">{t('名稱 A–Z', 'Name A–Z')}</option>
                <option value="duration">{t('片長由長到短', 'Longest first')}</option>
              </select>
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
                        <div className="project-card-popover" role="menu">
                          <button type="button" role="menuitem" onClick={() => openRename(project)}>{t('改名', 'Rename')}</button>
                          <button type="button" role="menuitem" onClick={() => void duplicateProject(project)}>{t('複製', 'Duplicate')}</button>
                          <button type="button" role="menuitem" className="is-danger" onClick={() => openDelete(project)}>{t('刪除', 'Delete')}</button>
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
                  <span>{t('選素材資料夾，從頭剪一支新片', 'Pick a footage folder and start a new cut')}</span>
                </button>
              )}
            </div>
          )}
        </section>
      )}

      {toast && <p className="rv-toast" role="status">{toast}</p>}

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
              <li><strong>{t('會刪除：', 'Will delete: ')}</strong>{t('這個作品在 Clipen 內的剪輯草稿、時間線、預覽檔與逐字稿資料（刪除後無法復原）。', 'This project’s edit drafts, timeline, preview renders, and transcripts inside Clipen (cannot be undone).')}</li>
              <li><strong>{t('不會刪除：', 'Will NOT delete: ')}</strong>{t('你電腦或外接硬碟上的原始素材資料夾與任何原始影音檔案。', 'Your original footage folder or any source video and audio files on your computer or external drive.')}</li>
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
          <div>
            <h3>{t('素材資料夾', 'Footage folder')}</h3>
            <p>{t('剪輯會使用的原始影片與聲音', 'The original video and sound to edit')}</p>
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
              <button className="text-button" onClick={onChoose} disabled={busy}>
                {busy ? t('請在 macOS 視窗選擇…', 'Choose in the macOS window…') : t('重新選擇', 'Choose again')}
              </button>
              {busy && <button className="text-button" onClick={onCancel}>{t('取消', 'Cancel')}</button>}
              <button className="text-button danger" onClick={onRemove} disabled={busy}>{t('不用這個資料夾', 'Stop using this folder')}</button>
            </div>
            <p className="directory-consequence">{t('不用只會取消連結、不刪原始檔；未重選前無法新剪影片，已完成的影片會保留。', 'Stopping only unlinks the folder without deleting files; you cannot start a new film until another folder is chosen, while finished films stay.')}</p>
          </>
        ) : (
          <p className="directory-help">{t('還沒有選資料夾，用上方的「選擇素材資料夾」選。', 'No folder yet; use “Choose footage folder” above.')}</p>
        )}
      </div>
    </article>
  )
}

const nextSteps = [t('建立作品', 'Create project'), t('選素材資料夾', 'Choose footage'), t('設定並開始製作', 'Set up & start')]

/** Three steps to a first film; the card names the one to do now and holds its button. Once a film
 * exists the same card leads to it, and making another is the quieter choice. */
function NextStep({ step, usable, busy, checking, film, choosing, onCancelChoose, onChoose, onInspect, onStart, onWatch, onAnother }: {
  step: 1 | 2 | 3
  usable: number | null
  busy: boolean
  checking: boolean
  choosing: boolean
  onCancelChoose: () => void
  film: 'none' | 'working' | 'ready'
  onChoose: () => void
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
            <p>{film === 'working' ? t('可以去看進度，或先離開，做完會通知你。', 'Watch its progress, or leave it; you are told when it is done.') : t('看看成品、記下要改的地方，交給 AI 修改。', 'Watch it, note what to change and hand it to the AI.')}</p></div>
          <div className="next-step-actions">
            {film === 'ready' && <button type="button" className="button secondary" disabled={busy} onClick={onAnother}>{t('重新剪一支', 'Make another film')}</button>}
            <button type="button" className="button primary" disabled={busy} onClick={onWatch}>{film === 'working' ? t('看製作進度', 'See progress') : t('看完成的影片', 'Watch the finished film')}</button>
          </div>
        </div>
      </section>
    )
  }
  const [title, detail, button, act] = step === 1
    ? [t('選擇放素材的資料夾', 'Choose the folder with your footage'), t('例如旅行時手機、相機拍的那一整個資料夾；選好後會自動檢查可用素材。', 'For example, the whole folder from your phone or camera; Clipen checks usable files automatically once chosen.'), t('選擇素材資料夾', 'Choose footage folder'), onChoose]
    : step === 2
      ? [checking ? t('正在自動檢查素材…', 'Checking the footage…') : t('檢查素材', 'Check footage'), checking ? t('進度在下方，完成後會自動帶你去設定影片。', 'Progress is below; you will move on to film setup once it is done.') : t('大約幾十秒，看看哪些檔案能用。', 'Takes a few seconds to a minute and shows which files work.'), t('檢查素材', 'Check footage'), onInspect]
      : [t('素材準備好了', 'Footage ready'), usable !== null ? t(`已讀入 ${usable.toLocaleString()} 段可用影音，接著設定樣板與片長並開始製作。`, `${usable.toLocaleString()} usable clips ready. Next, choose your settings and start.`) : t('接著設定樣板與片長並開始製作。', 'Next, choose your settings and start.'), t('前往設定與製作', 'Set up & start'), onStart]
  const displayStep = step === 3 ? 3 : 2
  return (
    <section className={`next-step is-step-${step}`} aria-label={t('下一步', 'Next step')}>
      <ol className="next-step-track">
        {nextSteps.map((name, index) => (
          <li key={name} className={index + 1 < displayStep ? 'is-done' : index + 1 === displayStep ? 'is-now' : ''} aria-current={index + 1 === displayStep ? 'step' : undefined}>
            <span aria-hidden="true">{index + 1 < displayStep ? <StudioIcon name="check" size={12} /> : index + 1}</span>{name}
          </li>
        ))}
      </ol>
      <div className="next-step-body">
        <div><strong>{title}</strong><p>{detail}</p></div>
        {step === 1 && choosing ? <div className="next-step-actions">
          <span className="next-step-waiting" role="status">{t('請在 macOS 的視窗選資料夾；沒看到的話，它可能在瀏覽器後面。', 'Choose the folder in the macOS window; if you cannot see it, it may be behind the browser.')}</span>
          <button type="button" className="button secondary" onClick={onCancelChoose}>{t('取消', 'Cancel')}</button>
        </div> : !(step === 2 && checking) && <button type="button" className="button primary" disabled={busy} onClick={act}>{button}</button>}
      </div>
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
        <span className="media-tile-specs">{specs.join(' · ')}</span>
      </div>
    </article>
  )
}

function FootageMusicBin({ projectId, inventoryId, sourceReady }: { projectId: string; inventoryId: string | null; sourceReady: boolean }) {
  const [tracks, setTracks] = useState<FootageMusic[]>([])
  const [loadedKey, setLoadedKey] = useState<string | null>(null)
  const key = sourceReady && inventoryId ? `${projectId}:${inventoryId}` : null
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
      <p className="materials-music-hint">{t('可以直接先試聽；到新片設定時能直接選用，不用再上傳。', 'Listen here first; you can pick any of these directly in New Film Setup without uploading again.')}</p>
      <ul className="materials-music-list">
        {tracks.map((track) => (
          <li key={track.version_id}>
            <div className="materials-music-name">
              <strong title={track.name}>{track.name}</strong>
              {track.duration_seconds != null && <span>{clock(Math.round(track.duration_seconds))}</span>}
            </div>
            <audio controls preload="metadata" src={track.media_url} aria-label={t(`試聽 ${track.name}`, `Listen to ${track.name}`)} />
          </li>
        ))}
      </ul>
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
        `共 ${mediaItems.length.toLocaleString()} 個可用素材${breakdown ? `（${breakdown}）` : ''}${realIgnored.length > 0 ? `，另略過 ${realIgnored.length.toLocaleString()} 個非影音檔` : ''}${sysIgnored.length > 0 ? `（已自動略過 ${sysIgnored.length.toLocaleString()} 個 macOS 系統隱藏檔 ._*）` : ''}。`,
        `${mediaItems.length.toLocaleString()} usable media files${breakdown ? ` (${breakdown})` : ''}${realIgnored.length > 0 ? `, ${realIgnored.length.toLocaleString()} non-media skipped` : ''}${sysIgnored.length > 0 ? ` (${sysIgnored.length.toLocaleString()} macOS ._* hidden files auto-skipped)` : ''}.`,
      )
    : (current ? footageSentence(current.counts) : '')

  return (
    <section className="inventory-section" aria-labelledby="inventory-title">
      <div className="inventory-heading">
        <div>
          <h2 id="inventory-title">{t('素材媒體庫', 'Media bin')}</h2>
          <p>{t('依類型整理所有可用影片、音訊與略過檔案；不改動任何原始檔。', 'Grouped by type with thumbnails and skipped files; your originals stay untouched.')}</p>
        </div>
        {!active && latest && (
          <button className="button secondary" onClick={onStart} disabled={!canStart}>
            {actionBusy ? t('正在準備…', 'Getting ready…') : t('重新檢查素材', 'Check again')}
          </button>
        )}
      </div>

      {!sourceReady && (
        <div className="inventory-empty muted-state">
          <span className="inventory-empty-icon" aria-hidden="true"><StudioIcon name="folder" size={28} /></span>
          <strong>{current ? t('重新確認素材資料夾', 'Confirm the footage folder again') : t('先選擇素材資料夾', 'Choose the footage folder first')}</strong>
          <p>{t('選好資料夾後會自動整理影片、音訊與照片縮圖，支援 MP4、MOV、WAV、MP3、JPG 等格式。', 'Once chosen, Clipen automatically organizes video, audio, and photo thumbnails (MP4, MOV, WAV, MP3, JPG, etc.).')}</p>
          <p className="inventory-empty-note">{t('只讀取素材資訊，不會移動、覆寫或刪除你的原始檔案。', 'Read-only scan — your original files are never moved, overwritten, or deleted.')}</p>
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
          <button
            className="button secondary"
            onClick={() => onCancel(latest)}
            disabled={actionBusy || latest.state === 'cancelling'}
          >
            {latest.state === 'cancelling' ? t('停止中…', 'Stopping…') : t('停止檢查', 'Stop')}
          </button>
        </div>
      )}

      {latest && failed && (
        <div className={`inventory-outcome ${latest.state === 'failed' ? 'has-error' : ''}`} role="status">
          <span className="outcome-symbol" aria-hidden="true">{latest.state === 'failed' ? '!' : '×'}</span>
          <div>
            <strong>{latest.state === 'failed' ? t('這次檢查沒有完成', 'The check did not finish') : latest.state === 'cancelled' ? t('檢查已取消', 'Check cancelled') : t('檢查已安全中斷', 'Check stopped safely')}</strong>
            <p>{latest.error_code ? inventoryErrorCopy[latest.error_code] ?? t('Clipen 無法完成這次素材檢查，請重新試一次。', 'Clipen could not finish the check. Try again.') : t('素材沒有被修改，你可以隨時重新檢查。', 'Your footage was not changed; check again any time.')}</p>
            {current && current.run_id !== latest.run_id && <small>{t('下方仍保留上次成功的檢查結果。', 'The last successful check is still shown below.')}</small>}
          </div>
        </div>
      )}

      {current && sourceReady && (
        <div className="inventory-results">
          <p className="inventory-sentence">{alignedSentence}</p>

          {page && page.total > 0 && (
            <div className="media-bin">
              <div className="media-bin-bar">
                <div className="media-bin-tabs" role="tablist" aria-label={t('依類型篩選素材', 'Filter media by type')}>
                  <button type="button" role="tab" aria-selected={group === 'all'} onClick={() => setGroup('all')}>{t(`全部媒體（${mediaItems.length}）`, `All media (${mediaItems.length})`)}</button>
                  {videoItems.length > 0 && <button type="button" role="tab" aria-selected={group === 'video'} onClick={() => setGroup('video')}>{t(`影片（${videoItems.length}）`, `Video (${videoItems.length})`)}</button>}
                  {audioItems.length > 0 && <button type="button" role="tab" aria-selected={group === 'audio'} onClick={() => setGroup('audio')}>{t(`音訊（${audioItems.length}）`, `Audio (${audioItems.length})`)}</button>}
                  {imageItems.length > 0 && <button type="button" role="tab" aria-selected={group === 'image'} onClick={() => setGroup('image')}>{t(`圖片（${imageItems.length}）`, `Photos (${imageItems.length})`)}</button>}
                  {realIgnored.length > 0 && <button type="button" role="tab" aria-selected={group === 'ignored'} onClick={() => setGroup('ignored')}>{t(`略過的檔案（${realIgnored.length}）`, `Skipped (${realIgnored.length})`)}</button>}
                </div>
                <span className="media-bin-count">
                  {t(`顯示 ${group === 'ignored' ? realIgnored.length.toLocaleString() : shownMedia.length.toLocaleString()} 項`, `Showing ${group === 'ignored' ? realIgnored.length.toLocaleString() : shownMedia.length.toLocaleString()}`)}
                  {page.next_offset !== null ? t(`（已載入 ${page.items.length.toLocaleString()} / ${page.total.toLocaleString()}）`, ` (${page.items.length.toLocaleString()} of ${page.total.toLocaleString()} loaded)`) : ''}
                </span>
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
                  {group === 'all' && (realIgnored.length > 0 || sysIgnored.length > 0) && (
                    <p className="skipped-summary-line">
                      {realIgnored.length > 0
                        ? t(`另有 ${realIgnored.length} 個非影音檔已略過`, `${realIgnored.length} non-media files skipped`)
                        : ''}
                      {realIgnored.length > 0 && sysIgnored.length > 0 ? ' · ' : ''}
                      {sysIgnored.length > 0
                        ? t(`已自動略過 ${sysIgnored.length} 個 macOS 系統隱藏檔（._*）`, `${sysIgnored.length} macOS hidden files (._*) auto-skipped`)
                        : ''}
                    </p>
                  )}
                </>
              )}

              {page.next_offset !== null && <button type="button" className="button secondary media-bin-more" disabled={loadingMore} onClick={onLoadMore}>{loadingMore ? t('正在載入…', 'Loading…') : t('載入更多素材', 'Load more')}</button>}
              {loadMoreError && <p role="alert" className="inline-message error">{loadMoreError}</p>}
            </div>
          )}
        </div>
      )}

      {addSlot && !(current && sourceReady && page && page.total > 0) && <div className="media-bin-grid is-slot-only">{addSlot}</div>}
    </section>
  )
}

function humanAudioDuration(seconds: number): string {
  const s = Math.max(1, Math.round(seconds))
  if (s < 60) return t(`約 ${s} 秒音訊`, `about ${s} s of audio`)
  const m = Math.max(1, Math.round(s / 60))
  return t(`約 ${m} 分鐘音訊`, `about ${m} min of audio`)
}

function estimatedAnalysisTime(seconds: number): string {
  const minSec = Math.max(10, Math.round(seconds / 10))
  const maxSec = Math.max(25, Math.round(seconds / 4))
  if (maxSec < 60) return t(`預計分析約 ${minSec}–${maxSec} 秒`, `about ${minSec}–${maxSec} s to analyse`)
  const minM = Math.max(1, Math.floor(minSec / 60))
  const maxM = Math.max(minM + 1, Math.ceil(maxSec / 60))
  return t(`預計分析約 ${minM}–${maxM} 分鐘`, `about ${minM}–${maxM} min to analyse`)
}

function AnalysisSection({
  csrf,
  projectId,
  inventoryId,
  summary,
  loading,
  actionBusy,
  sampleAssets,
  hasFilm,
  onStart,
  onCancel,
  onResume,
  onRemoveRuntime,
  onBackToEdit,
  onJumpToReview,
}: {
  csrf: string
  projectId: string
  inventoryId: string
  summary: AnalysisSummary | null
  loading: boolean
  actionBusy: boolean
  sampleAssets: InventoryItem[]
  hasFilm: boolean
  onStart: () => void
  onCancel: (run: AnalysisRun) => void
  onResume: (run: AnalysisRun) => void
  onRemoveRuntime: () => void
  onBackToEdit: () => void
  onJumpToReview?: (seconds: number, versionId: string) => void
}) {
  const latest = summary?.latest ?? null
  const current = summary?.current ?? null
  const scope = summary?.scope ?? null
  const active = latest !== null && ['queued', 'running', 'cancelling'].includes(latest.state)
  const interrupted = latest?.state === 'interrupted'
  const canStart = Boolean(
    summary?.runtime.state === 'ready' && scope && !active && !interrupted && !actionBusy,
  )
  const progress = latest && latest.counts.total > 0
    ? Math.round(
      ((latest.counts.transcribed
        + latest.counts.no_audio
        + latest.counts.no_speech
        + latest.counts.issues) / latest.counts.total) * 100,
    )
    : 0
  const processed = latest
    ? latest.counts.transcribed + latest.counts.no_audio + latest.counts.no_speech + latest.counts.issues
    : 0
  const runtime = summary?.runtime
  const scopeSeconds = scope ? Number(scope.duration_seconds) : 0
  const clipCount = scope ? scope.counts.audio_streams + scope.counts.no_audio : 0
  const showResults = Boolean(current || (latest && processed > 0 && (active || ['failed', 'cancelled', 'interrupted'].includes(latest.state))))

  return (
    <section className={`analysis-section transcript-workspace${showResults ? ' has-results' : ''}`} aria-labelledby="analysis-title">
      <div className="transcript-top-bar">
        <div>
          <h1 id="analysis-title">{t('逐字稿（進階）', 'Transcripts (advanced)')}</h1>
          <p>{t('在本機從原始收音辨識逐字稿，可搜尋、更正聽錯的字；AI 剪片需要時也會自動辨識。', 'Recognised locally from original audio so you can search and correct lines; the AI also transcribes on its own when needed.')}</p>
        </div>
        <button className="button secondary" type="button" onClick={onBackToEdit}>
          <StudioIcon name="arrow-left" size={14} />{t('回到剪輯', 'Back to Edit')}
        </button>
      </div>

      <div className="transcript-columns">
        <div className="transcript-left">
          <div className="transcript-control-card">
            <div className="transcript-control-head">
              <h2>{current ? t('逐字稿已就緒', 'Transcripts ready') : t('本機語音分析', 'Local speech analysis')}</h2>
              {current && <span className="result-ready">{t('已完成', 'Done')}</span>}
            </div>

            {loading && !summary && (
              <div className="analysis-card" role="status">
                <span className="small-spinner" aria-hidden="true" />
                <div><strong>{t('正在讀取分析狀態', 'Reading the analysis status')}</strong></div>
              </div>
            )}

            {summary?.blocked_reason && (
              <div className="analysis-outcome has-error" role="alert">
                <span className="outcome-symbol" aria-hidden="true">!</span>
                <div>
                  <strong>{t('目前不能開始逐字稿分析', 'Transcripts cannot start yet')}</strong>
                  <p>{analysisBlockedCopy[summary.blocked_reason] ?? t('請先確認素材狀態。', 'Check the footage first.')}</p>
                </div>
              </div>
            )}

            {runtime?.state === 'setup_required' && runtime.notice && (
              <div className="analysis-card setup-required runtime-setup">
                <span className="outcome-symbol" aria-hidden="true">↓</span>
                <div className="runtime-setup-content">
                  <strong>{t('Clipen 完整設定尚未完成', 'Clipen\'s setup is not complete')}</strong>
                  <p>{t('請關閉 Clipen，回到 Terminal 執行 ', 'Close Clipen and run ')}<code>clipen install</code>{t('。設定會取得同意後一次完成語音辨識環境與模型下載。', ' in Terminal. With your OK it sets up speech recognition and downloads the model in one go.')}</p>
                </div>
              </div>
            )}

            {runtime?.state === 'removing' && (
              <div className="analysis-card" role="status">
                <span className="small-spinner" aria-hidden="true" />
                <div><strong>{runtime.message}</strong></div>
              </div>
            )}

            {runtime?.state === 'failed' && (
              <div className="analysis-outcome has-error runtime-failed" role="alert">
                <span className="outcome-symbol" aria-hidden="true">!</span>
                <div><strong>{t('本機語音辨識設定沒有完成', 'Local speech recognition setup did not finish')}</strong><p>{runtime.error_code ? asrSetupErrorCopy[runtime.error_code] ?? runtime.message : runtime.message}</p></div>
                <button className="button secondary" onClick={onRemoveRuntime} disabled={actionBusy}>{t('清除未完成安裝', 'Clear the unfinished install')}</button>
              </div>
            )}

            {scope && (
              <div className="transcript-scope-facts">
                <p className="transcript-scope-main">
                  <strong>{humanAudioDuration(scopeSeconds)}</strong> · {estimatedAnalysisTime(scopeSeconds)}
                </p>
                <p className="transcript-scope-sub">
                  {t(
                    `共 ${clipCount.toLocaleString()} 段素材對應 ${scope.counts.audio_streams.toLocaleString()} 條音軌${scope.counts.no_audio > 0 ? `（其中 ${scope.counts.no_audio} 段沒有音軌會自動略過）` : ''}；暫存約 ${formatBytes(scope.estimated_audio_bytes)}。`,
                    `${clipCount.toLocaleString()} clips across ${scope.counts.audio_streams.toLocaleString()} audio tracks${scope.counts.no_audio > 0 ? ` (${scope.counts.no_audio} silent clips skipped automatically)` : ''}; uses about ${formatBytes(scope.estimated_audio_bytes)} temp space.`,
                  )}
                </p>
              </div>
            )}

            {current && (
              <p className="transcript-summary-stats">
                {[
                  t(`${current.counts.transcribed} 段有逐字稿`, `${current.counts.transcribed} transcribed`),
                  current.counts.no_speech ? t(`${current.counts.no_speech} 段沒有人聲`, `${current.counts.no_speech} without speech`) : null,
                  current.counts.no_audio ? t(`${current.counts.no_audio} 段沒有音軌`, `${current.counts.no_audio} without audio`) : null,
                  current.counts.issues ? t(`${current.counts.issues} 段需要注意`, `${current.counts.issues} need attention`) : null,
                ].filter(Boolean).join(' · ')}
              </p>
            )}

            {latest && active && (
              <div className="analysis-progress" role="status" aria-live="polite">
                <div className="progress-main">
                  <span className="small-spinner" aria-hidden="true" />
                  <div>
                    <strong>{latest.state === 'cancelling' ? t('正在保存進度並停止…', 'Saving a checkpoint and stopping…') : t('正在辨識人聲並產生逐字稿…', 'Recognising speech and making transcripts…')}</strong>
                    <p>{t(`完成 ${progress}% · 已處理 ${processed.toLocaleString()} / ${latest.counts.total.toLocaleString()} 段`, `${progress}% · ${processed.toLocaleString()} of ${latest.counts.total.toLocaleString()} done`)}</p>
                    <progress value={progress} max={100} aria-label={t('本機語音辨識進度', 'Speech recognition progress')} />
                  </div>
                </div>
                <button className="button secondary" onClick={() => onCancel(latest)} disabled={actionBusy || latest.state === 'cancelling'}>
                  {latest.state === 'cancelling' ? t('停止中…', 'Stopping…') : t('停止分析', 'Stop')}
                </button>
              </div>
            )}

            {latest && interrupted && (
              <div className="analysis-outcome interrupted">
                <span className="outcome-symbol" aria-hidden="true">↻</span>
                <div>
                  <strong>{t('上次分析安全中斷', 'The last analysis stopped safely')}</strong>
                  <p>{latest.error_code ? analysisErrorCopy[latest.error_code] ?? t('已完成的部分都保留著。', 'What was finished is kept.') : t('已完成的部分都保留著。', 'What was finished is kept.')}</p>
                </div>
                <button className="button primary" onClick={() => onResume(latest)} disabled={actionBusy}>
                  {actionBusy ? t('正在接續…', 'Continuing…') : t('接續分析', 'Continue analysis')}
                </button>
              </div>
            )}

            {latest && ['failed', 'cancelled'].includes(latest.state) && (
              <div className={`analysis-outcome ${latest.state === 'failed' ? 'has-error' : ''}`}>
                <span className="outcome-symbol" aria-hidden="true">{latest.state === 'failed' ? '!' : '×'}</span>
                <div>
                  <strong>{latest.state === 'failed' ? t('這次分析沒有完成', 'The analysis did not finish') : t('分析已取消', 'Analysis cancelled')}</strong>
                  <p>{latest.error_code ? analysisErrorCopy[latest.error_code] ?? t('請確認本機分析環境後再試一次。', 'Check local analysis is set up, then try again.') : t('素材沒有被修改，可以重新開始分析。', 'Your footage was not changed; start the analysis again any time.')}</p>
                </div>
              </div>
            )}

            {!active && !interrupted && (
              <div className="transcript-primary-action">
                <button
                  className={current ? 'button secondary' : 'button primary'}
                  onClick={onStart}
                  disabled={!canStart}
                  title={!canStart && !actionBusy ? (summary?.runtime.state !== 'ready' ? t('需先完成本機語音辨識設定', 'Finish local speech recognition setup first') : t('尚未檢查到可分析的素材', 'Check footage first')) : undefined}
                >
                  {actionBusy ? t('正在準備…', 'Getting ready…') : current ? t('重新分析逐字稿', 'Re-run transcript analysis') : t('開始本機語音分析', 'Start local speech analysis')}
                </button>
                {!canStart && !actionBusy && (
                  <p className="transcript-disabled-reason" role="status">
                    {summary?.runtime.state !== 'ready'
                      ? t('無法開始：需先完成本機語音辨識設定。', 'Unavailable: finish local speech recognition setup first.')
                      : t('無法開始：請先選擇素材資料夾並檢查素材。', 'Unavailable: choose a footage folder and check footage first.')}
                  </p>
                )}
                <p className="transcript-rerun-note">
                  {hasFilm
                    ? t('重新分析只會更新這份逐字稿，不會改動素材，也不會影響已經完成的影片。', 'Re-running only updates these transcripts; your footage and finished films are not affected.')
                    : t('只在本機執行、不花 AI 額度，也不會改動任何素材。', 'Runs locally with no AI usage and leaves your footage untouched.')}
                </p>
              </div>
            )}
          </div>

          <EvidenceSection key={`${projectId}:${inventoryId}`} projectId={projectId} csrf={csrf} inventoryId={inventoryId} />

          {runtime?.state === 'ready' && !active && (
            <details className="runtime-settings">
              <summary>{t('本機語音辨識設定', 'Local speech recognition')}</summary>
              <div>
                <p>{runtime.message}{t('。移除只會刪除 Clipen 管理的模型與執行環境，不會碰素材或逐字稿。', ". Removing it deletes only the model and runtime Clipen manages, never your footage or transcripts.")}</p>
                <button className="text-button danger" onClick={onRemoveRuntime} disabled={actionBusy}>{t('移除本機語音辨識', 'Remove local speech recognition')}</button>
              </div>
            </details>
          )}
        </div>

        <div className="transcript-right">
          {showResults ? (
            <TranscriptResults
              csrf={csrf}
              key={current ? current.run_id : latest!.run_id}
              projectId={projectId}
              run={current ?? latest!}
              refreshToken={current ? 0 : processed}
              onJumpToReview={hasFilm ? onJumpToReview : undefined}
            />
          ) : (
            <div className="transcript-preview-card">
              <h3>{t('分析完成後會看到什麼', 'What you will get here')}</h3>
              <p>{t('每支有說話的素材都會整理成可搜尋的時間戳逐字稿，聽不清楚的句子會特別標記，點時間碼就能直接跳到審片確認。', 'Every spoken clip becomes a searchable timestamped transcript with uncertain lines highlighted; click any timestamp to jump straight into Review.')}</p>
              <div className="transcript-preview-mock" aria-hidden="true">
                <div className="transcript-preview-line">
                  <span className="transcript-time-tag">0:04</span>
                  <span>{t('「這家店的雙層牛肉起司堡一咬下去肉汁超多…」', '“The double cheeseburger here is super juicy on the first bite…”')}</span>
                </div>
                <div className="transcript-preview-line is-unsure">
                  <span className="transcript-time-tag">0:19</span>
                  <span>{t('「我們點的是套餐，旁邊附波浪薯條跟…」', '“We ordered the combo with crinkle fries and…”')}</span>
                  <em className="transcript-unsure-tag">{t('可能聽錯', 'Unsure')}</em>
                </div>
                <div className="transcript-preview-line">
                  <span className="transcript-time-tag">0:34</span>
                  <span>{t('「醬料很香但不會膩，兩層剛剛好。」', '“The sauce is rich without being heavy — two patties is just right.”')}</span>
                </div>
              </div>
              {sampleAssets.length > 0 && (
                <div className="transcript-preview-thumbs">
                  <span className="transcript-preview-thumbs-label">{t(`待分析的素材縮圖（顯示前 ${sampleAssets.length} 支）`, `Footage ready to analyse (first ${sampleAssets.length} clips)`)}</span>
                  <div className="transcript-thumb-strip">
                    {sampleAssets.map((asset) => (
                      <div key={asset.asset_id} className="transcript-thumb-item">
                        <img src={`/api/projects/${encodeURIComponent(projectId)}/inventory/assets/${encodeURIComponent(asset.asset_id)}/thumb`} alt={asset.display_name} loading="lazy" />
                        <span>{asset.display_name}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </section>
  )
}

function MaterialsWorkspace({
  project,
  csrf,
  onProject,
  onBack,
  onDeleted,
}: {
  project: Project
  csrf: string
  onProject: (project: Project) => void
  onBack: () => void
  onDeleted: (projectId: string) => void
}) {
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
  const [analysis, setAnalysis] = useState<AnalysisSummary | null>(null)
  const [analysisActionBusy, setAnalysisActionBusy] = useState(false)
  const [selectedStage, setSelectedStage] = useState<WorkspaceStage | null>(null)
  // The production's own views sit in the project bar, so the film gets the room a second row of tabs took.
  const [viewSlot, setViewSlot] = useState<HTMLLIElement | null>(null)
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
  const [productionView, setProductionView] = useState<{ view: 'overview' | 'edit' | 'new'; nonce: number; seekSeconds?: number; seekVersionId?: string }>({ view: 'overview', nonce: 0 })
  function openProduction(view: 'overview' | 'edit' | 'new', seekSeconds?: number, seekVersionId?: string) {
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
  }, [showingMaterials, project.project_id]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    let mounted = true
    getInventory(project.project_id)
      .then((result) => { if (mounted) setInventory(result) })
      .catch((caught) => { if (mounted) setError(errorMessage(caught)) })
      .finally(() => { if (mounted) setInventoryLoading(false) })
    return () => { mounted = false }
  }, [project.project_id, project.revision])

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

  useEffect(() => {
    if (!currentInventoryId) return
    let mounted = true
    getAnalysis(project.project_id)
      .then((result) => { if (mounted) setAnalysis(result) })
      .catch((caught) => { if (mounted) setError(errorMessage(caught)) })
    return () => { mounted = false }
  }, [currentInventoryId, project.project_id])

  const visibleAnalysis = analysis && (
    analysis.scope?.inventory_run_id === currentInventoryId
    || analysis.latest?.inventory_run_id === currentInventoryId
    || analysis.current?.inventory_run_id === currentInventoryId
  ) ? analysis : null

  const recommendedStage: WorkspaceStage = !currentInventoryId
    ? 'materials'
    : 'production'

  function stageAvailable(stage: WorkspaceStage): boolean {
    if (stage === 'materials') return true
    if (stage === 'production') return Boolean(currentInventoryId)
    return Boolean(currentInventoryId)
  }

  const activeStage = selectedStage && stageAvailable(selectedStage)
    ? selectedStage
    : recommendedStage

  const latestAnalysisState = analysis?.latest?.state
  useEffect(() => {
    if (!latestAnalysisState || !['queued', 'running', 'cancelling'].includes(latestAnalysisState)) return
    let mounted = true
    let refreshing = false
    const refresh = () => {
      if (refreshing) return
      refreshing = true
      getAnalysis(project.project_id)
        .then((result) => { if (mounted) setAnalysis(result) })
        .catch(() => { /* A later poll can recover transient local UI errors. */ })
        .finally(() => { refreshing = false })
    }
    const runId = analysis?.latest?.run_id
    const stream = runId
      ? new EventSource(`/api/projects/${project.project_id}/analyses/${runId}/events`)
      : null
    if (stream) stream.onmessage = refresh
    const fallback = window.setInterval(refresh, 5_000)
    return () => {
      mounted = false
      stream?.close()
      window.clearInterval(fallback)
    }
  }, [analysis?.latest?.run_id, latestAnalysisState, project.project_id])

  const runtimeState = analysis?.runtime.state
  useEffect(() => {
    if (runtimeState !== 'removing') return
    let mounted = true
    let refreshing = false
    const timer = window.setInterval(() => {
      if (refreshing) return
      refreshing = true
      getAnalysis(project.project_id)
        .then((result) => { if (mounted) setAnalysis(result) })
        .catch(() => { /* A later poll can recover a transient local error. */ })
        .finally(() => { refreshing = false })
    }, 700)
    return () => { mounted = false; window.clearInterval(timer) }
  }, [project.project_id, runtimeState])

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

  async function analyzeMedia() {
    if (
      analysisActionBusy
      || !visibleAnalysis?.scope
      || visibleAnalysis.runtime.state !== 'ready'
    ) return
    setAnalysisActionBusy(true)
    setError(null)
    setNotice(null)
    try {
      const run = await startAnalysis(
        csrf,
        project,
        visibleAnalysis.scope.scope_id,
      )
      setAnalysis((previous) => previous && { ...previous, latest: run, current: null })
      setNotice(t('新的本機素材分析已開始，舊分析結果已移除；素材不會被修改', 'A new analysis has started and the old results were removed; your footage is not changed'))
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setAnalysisActionBusy(false)
    }
  }

  async function stopAnalysis(run: AnalysisRun) {
    if (analysisActionBusy) return
    setAnalysisActionBusy(true)
    setError(null)
    try {
      const updated = await cancelAnalysis(csrf, project.project_id, run.run_id)
      setAnalysis((previous) => previous && { ...previous, latest: updated })
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setAnalysisActionBusy(false)
    }
  }

  async function continueAnalysis(run: AnalysisRun) {
    if (analysisActionBusy) return
    setAnalysisActionBusy(true)
    setError(null)
    try {
      const updated = await resumeAnalysis(csrf, project.project_id, run.run_id)
      setAnalysis((previous) => previous && { ...previous, latest: updated })
      setNotice(t('已從上次停下的地方接續分析', 'Continued the analysis from the last checkpoint'))
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setAnalysisActionBusy(false)
    }
  }

  async function removeLocalASR() {
    if (analysisActionBusy) return
    const confirmed = window.confirm(
      t('移除 Clipen 管理的本機語音辨識？素材與已產生的逐字稿不會被刪除。', 'Remove the local speech recognition Clipen manages? Your footage and transcripts are not deleted.'),
    )
    if (!confirmed) return
    setAnalysisActionBusy(true)
    setError(null)
    setAnalysis((previous) => previous && {
      ...previous,
      runtime: {
        ...previous.runtime,
        state: 'removing',
        phase: 'removing',
        message: t('正在停止分析並移除本機語音辨識…', 'Stopping the analysis and removing local speech recognition…'),
      },
    })
    try {
      const runtime = await removeASR(csrf)
      setAnalysis((previous) => previous && { ...previous, runtime })
      setNotice(t('本機語音辨識已移除；素材與分析成果沒有變動，需要時請在 Terminal 執行 clipen install', 'Local speech recognition removed; footage and results are unchanged. Run clipen install in Terminal when you need it again'))
    } catch (caught) {
      setError(errorMessage(caught))
    } finally {
      setAnalysisActionBusy(false)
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
    setNotice(t('已取消。如果 macOS 的選擇視窗還開著，把它關掉就好。', 'Cancelled. If the macOS window is still open, just close it.'))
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
    if (!window.confirm(t('不再使用這個資料夾？Clipen 只會忘記它的位置，不會刪除或移動裡面的任何檔案；之後可以再選回來。', 'Stop using this folder? Clipen only forgets where it is; nothing in it is deleted or moved, and you can choose it again later.'))) return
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
        <button type="button" className="workspace-back" onClick={onBack} aria-label={t('回到所有作品', 'Back to all projects')}><StudioIcon name="arrow-left" size={16} /></button>
        <strong className="workspace-name">{project.name}</strong>
        <ol className="workspace-steps">
          {stages.map((stage) => {
            const available = stageAvailable(stage.id)
            return <li key={stage.id}>
              <button type="button" data-stage={stage.id} aria-disabled={!available} title={available ? undefined : t('先選擇素材資料夾並檢查素材', 'Choose the footage folder and check it first')} className={activeStage === stage.id ? 'is-active' : ''} aria-current={activeStage === stage.id ? 'step' : undefined} onClick={() => selectStage(stage.id)}>
                {stage.label}{stage.id === 'materials' && currentInventoryId && <StudioIcon name="check" size={14} />}
              </button>
            </li>
          })}
          <li className="workspace-views" ref={setViewSlot} />
        </ol>
        <div className="workspace-page-tools" ref={setToolSlot} />
        {toolStages.map((stage) => <button key={stage.id} type="button" className={`workspace-tool ${activeStage === stage.id ? 'is-active' : ''}`} aria-disabled={!stageAvailable(stage.id)} title={stageAvailable(stage.id) ? t('AI 剪片時聽到的每句話：可以查看、更正說錯或聽錯的地方，讓字幕和剪輯更準。', 'Every line the AI heard: check it and correct anything misheard, so captions and cuts come out right.') : t('先選擇素材資料夾並檢查素材', 'Choose the footage folder and check it first')} onClick={() => selectStage(stage.id)}>{stage.label}</button>)}
      </nav>
      <div className="workspace-layout">
        <section className="materials-panel" aria-label={t('作品工作區', 'Project')}>
          {activeStage === 'materials' && <div className="panel-heading">
            <div>
              <h1 id="materials-title">{filmStanding(project) === 'none' ? t('準備這次剪輯', 'Get ready to edit') : t('這支作品的素材', 'Footage for this project')}</h1>
            </div>
            <button
              type="button"
              className="button secondary project-settings-trigger"
              aria-haspopup="dialog"
              aria-expanded={projectSettingsOpen}
              onClick={() => setProjectSettingsOpen(true)}
            >
              {t('作品名稱與刪除', 'Name and delete')}
            </button>
          </div>}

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
            film={filmStanding(project)} choosing={busyRole === 'source'} onCancelChoose={cancelChoose}
            onChoose={() => void choose('source')} onInspect={() => void inspectMedia()} onStart={() => openProduction('new')}
            onWatch={() => openProduction('overview')}
            onAnother={() => { if (window.confirm(t('重新剪一支會從頭做另一支新影片，大約再用掉一次製作的 AI 額度；目前的影片會保留。要繼續設定嗎？', 'Making another film starts a new one from scratch and uses about as much AI quota again; the current film is kept. Go on to set it up?'))) openProduction('new') }} />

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

          <FootageMusicBin projectId={project.project_id} inventoryId={currentInventoryId ?? null} sourceReady={source?.availability === 'available'} />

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
                  <h2 id="project-settings-modal-title">{t('作品名稱與刪除', 'Name and delete')}</h2>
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
            loadingMore={inventoryMoreLoading}
            loadMoreError={inventoryMoreError}
            addSlot={source?.availability === 'available' ? <AddFootage csrf={csrf} projectId={project.project_id}
              hasFilm={filmStanding(project) !== 'none'}
              disabled={inventoryActionBusy || Boolean(inventory?.latest && ['queued', 'running', 'cancelling'].includes(inventory.latest.state))}
              onAdded={() => void inspectMedia()} /> : null}
          />
          </div>
          </div></div>}
          {activeStage === 'production' && currentInventoryId && <ProductionSection key={project.project_id} projectId={project.project_id} projectName={project.name} requestedView={productionView} csrf={csrf} brief={project.brief} sourceReady={source?.availability === 'available'} sourceFolderName={source?.display_name ?? null} usableClips={inventory?.current?.counts.usable ?? null} skippedClips={(inventory?.current?.counts.issues ?? 0) + (inventory?.current?.counts.ignored ?? 0)} viewSlot={viewSlot} toolSlot={toolSlot}
            onAddFootage={() => { setSelectedStage('materials'); window.setTimeout(() => document.querySelector('.add-footage')?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 60) }} />}
          {activeStage === 'analysis' && currentInventoryId && <div className="stage-view transcript-stage">
            <AnalysisSection
              csrf={csrf}
              projectId={project.project_id}
              inventoryId={currentInventoryId}
              summary={visibleAnalysis}
              loading={!visibleAnalysis}
              actionBusy={analysisActionBusy}
              sampleAssets={(visibleInventoryPage?.items ?? []).filter((item) => item.kind === 'video' && item.status === 'usable').slice(0, 6)}
              hasFilm={filmStanding(project) !== 'none'}
              onStart={() => void analyzeMedia()}
              onCancel={(run) => void stopAnalysis(run)}
              onResume={(run) => void continueAnalysis(run)}
              onRemoveRuntime={() => void removeLocalASR()}
              onBackToEdit={() => selectStage('production')}
              onJumpToReview={(seconds, versionId) => openProduction('edit', seconds, versionId)}
            />
          </div>}
        </section>
      </div>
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

  return (
    <div className="app-shell">
      <header className="topbar">
        <button className="brand" onClick={() => navigate(null)} aria-label={t('Clipen 作品首頁', 'Clipen home')}><BrandMark />clipen</button>
        <div className="topbar-end">
        <ProviderBadge ready={ready} providerReady={providerReady}
          csrf={ready ? application.status.session.csrf_token : ''}
          providerName={ready ? application.status.provider.name : ''}
          label={application.kind === 'connecting' ? t('正在連接', 'Connecting') : t('連線中斷', 'Disconnected')}
          footer={<div className="provider-popover-settings"><WhatsNewButton status={updates} /><GitHubLink /><LanguageSwitch /></div>} />
        </div>
      </header>

      <div className="app-viewport">
        {application.kind === 'connecting' && (
          <main className="system-main"><section className="system-card is-connecting" aria-busy="true"><div className="system-card-body"><p className="eyebrow">{t('正在準備', 'Starting')}</p><h1>{t('連接本機工作台…', 'Connecting to Clipen…')}</h1><p>{t('正在載入你的作品與 AI 狀態。', 'Loading your projects and AI status.')}</p><div className="ai-progress-track system-progress-track" aria-hidden="true"><span className="ai-progress-runner" /></div></div></section></main>
        )}

        {application.kind === 'failed' && (
          <main className="system-main"><section className="system-card warning" role="alert"><span className="notice-symbol">!</span><div><p className="eyebrow">{t('無法連線', 'Cannot connect')}</p><h1>{application.serverUnavailable ? t('Clipen 本機服務未啟動', 'Clipen isn\'t running') : t('本機工作台拒絕連線', 'Clipen refused the connection')}</h1><p>{application.message}</p>{application.serverUnavailable && <code>{t('clipen codex、clipen claude 或 clipen antigravity', 'clipen codex, clipen claude, or clipen antigravity')}</code>}</div></section></main>
        )}

        {ready && (
          <ProviderContext.Provider value={{ name: application.status.provider.name, id: application.status.provider.id }}>
            <ProviderNotice status={application.status} />
            <UpdateBanner status={updates} />
            {selectedProjectId && !selectedProject ? (
              <main className="system-main"><section className="system-card warning"><span className="notice-symbol">!</span><div><p className="eyebrow">{t('找不到作品', 'Project not found')}</p><h1>{t('這個作品不存在或無法讀取', 'This project does not exist or cannot be read')}</h1><button className="button primary" onClick={() => navigate(null)}>{t('回到作品首頁', 'Back to home')}</button></div></section></main>
            ) : selectedProject ? (
              <MaterialsWorkspace key={selectedProject.project_id} project={selectedProject} csrf={application.status.session.csrf_token} onProject={replaceProject} onBack={() => navigate(null)} onDeleted={removeProject} />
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
