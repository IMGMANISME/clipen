import { intl, t } from './i18n'
import { useUnreadable } from './unreadableProjects'

/** Over the projects: some cannot be read. They are where they were, and the others are not held up by them. */
export function Unreadable({ others }: { others: boolean }) {
  const those = useUnreadable()
  if (!those.length) return null
  const newer = those.every((one) => one.code === 'migration_required')
  const which = those.map((one) => one.changed_at ? `${one.project_id} · ${new Date(one.changed_at).toLocaleDateString(intl, { month: 'numeric', day: 'numeric' })}` : one.project_id).join('\n')
  return <div className="inline-message error" role="status" data-tip={which}>
    {newer ? t(`${those.length} 個作品由較新版本建立，更新 Clipen 後可開啟。`, those.length === 1 ? '1 project was made with a newer version. Update Clipen to open it.' : `${those.length} projects were made with a newer version. Update Clipen to open them.`)
      : t(`${those.length} 個作品無法讀取。檔案未更動${others ? '，其他作品可正常使用' : ''}。`, `${those.length} ${those.length === 1 ? 'project' : 'projects'} cannot be read. No files were changed${others ? ', and the others work as usual' : ''}.`)}
  </div>
}
