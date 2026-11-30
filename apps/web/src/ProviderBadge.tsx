import { english, intl, t } from './i18n'
import { useEffect, useState } from 'react'
import { getProviderAccount } from './api'
import type { ProviderAccount, QuotaWindow } from './api'

type Props = { label: string; ready: boolean; providerReady: boolean; providerName: string }

const EFFORTS: Record<string, string> = english
  ? { minimal: 'minimal', low: 'low', medium: 'medium', high: 'high', xhigh: 'very high', max: 'max', ultra: 'ultra' }
  : { minimal: '最低', low: '低', medium: '中', high: '高', xhigh: '很高', max: '最高', ultra: '極高' }
const WINDOWS: Record<string, string> = english
  ? { five_hour: '5-hour limit', weekly: 'Weekly limit', other: 'Usage' }
  : { five_hour: '5 小時額度', weekly: '每週額度', other: '額度' }

function resetLabel(seconds: number | null | undefined): string | null {
  if (!seconds) return null
  const date = new Date(seconds * 1000)
  const soon = date.getTime() - Date.now() < 24 * 3600 * 1000
  const text = soon ? date.toLocaleTimeString(intl, { hour12: false, hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString(intl, { month: 'numeric', day: 'numeric' })
  return t(`${text} 重置`, `resets ${text}`)
}

function remaining(window: QuotaWindow): number { return Math.max(0, 100 - window.used_percent) }

/** Which AI, which model and how much quota is left; nothing here calls a model. */
export function ProviderBadge({ label, ready, providerReady, providerName }: Props) {
  const [account, setAccount] = useState<ProviderAccount | null>(null)
  useEffect(() => {
    if (!providerReady) return
    let disposed = false
    const load = () => void getProviderAccount().then((value) => { if (!disposed) setAccount(value) }).catch(() => {})
    load()
    const timer = window.setInterval(load, 120000)
    window.addEventListener('focus', load)
    return () => { disposed = true; window.clearInterval(timer); window.removeEventListener('focus', load) }
  }, [providerReady])

  const model = account?.model
  const app = providerName === 'Claude' ? 'Claude Code' : providerName
  const quota = account?.quota
  const primary = quota?.windows[0]
  const low = quota?.limited || (primary !== undefined && remaining(primary) < 20)
  const summary = ready ? (providerReady ? [providerName, model?.name].filter(Boolean).join(' · ') : t(`${providerName} 需要處理`, `${providerName} needs attention`)) : label
  const pill = quota?.limited ? t('額度已用完', 'Limit reached') : primary ? t(`剩 ${remaining(primary)}%`, `${remaining(primary)}% left`) : null

  if (!ready || !providerReady) {
    return <div className="connection-badge" aria-live="polite"><span aria-hidden="true" />{summary}</div>
  }
  return <details className="provider-badge">
    <summary className={`connection-badge is-ready ${low ? 'is-low' : ''}`} aria-label={t(`目前使用 ${summary}${pill ? `，${pill}` : ''}，查看模型與額度`, `Using ${summary}${pill ? `, ${pill}` : ''}. See model and usage`)}>
      <span aria-hidden="true" />{summary}{pill && <em className="provider-quota-pill">{pill}</em>}
    </summary>
    <div className="provider-popover">
      <dl>
        <div><dt>AI</dt><dd>{providerName}{quota?.plan ? t(`（${quota.plan.charAt(0).toUpperCase()}${quota.plan.slice(1)} 方案）`, ` (${quota.plan.charAt(0).toUpperCase()}${quota.plan.slice(1)} plan)`) : ''}</dd></div>
        <div><dt>{t('模型', 'Model')}</dt><dd>{model ? <>{model.name}{model.effort ? t(`，推理強度${EFFORTS[model.effort] ?? model.effort}`, `, ${EFFORTS[model.effort] ?? model.effort} reasoning`) : ''}</> : t('第一次製作後顯示', 'Shown after the first film')}</dd></div>
        {quota?.source === 'live' && quota.windows.map((window) => <div key={window.kind}>
          <dt>{WINDOWS[window.kind]}</dt>
          <dd><meter min={0} max={100} low={20} high={50} optimum={100} value={remaining(window)} aria-label={t(`${WINDOWS[window.kind]}剩 ${remaining(window)}%`, `${WINDOWS[window.kind]}: ${remaining(window)}% left`)} />
            <span>{t(`剩 ${remaining(window)}%`, `${remaining(window)}% left`)}{resetLabel(window.resets_at) ? t(`，${resetLabel(window.resets_at)}`, `, ${resetLabel(window.resets_at)}`) : ''}</span></dd>
        </div>)}
        {quota?.source === 'last_run' && <div><dt>{t('額度', 'Usage')}</dt><dd>{quota.limited ? t('已達上限', 'Limit reached') : quota.warning ? t('快用完了', 'Almost used up') : t('可以使用', 'Available')}
          {resetLabel(quota.resets_at) ? t(`，${resetLabel(quota.resets_at)}`, `, ${resetLabel(quota.resets_at)}`) : ''}</dd></div>}
        {!quota && <div><dt>{t('額度', 'Usage')}</dt><dd>{providerName === 'Claude' ? t('第一次製作後顯示', 'Shown after the first film') : t('暫時讀不到', 'Not available right now')}</dd></div>}
      </dl>
      {quota?.source === 'last_run' && <p>{t('Claude Code 不提供剩餘百分比，這是最近一次製作時回報的狀態。', 'Claude Code does not report a percentage left; this is what it said during the last film.')}</p>}
      {model?.unavailable && <p>{t(`你在 ${app} 設定的模型 ${model.unavailable} 目前不能用在這個帳號，改用預設模型${model.source === 'codex_config' ? '；推理強度沿用你的設定' : ''}。`,
        `The model you set in ${app}, ${model.unavailable}, is not available on this account, so the default model is used${model.source === 'codex_config' ? ' with your reasoning setting' : ''}.`)}</p>}
      {model && !model.unavailable && (model.source === 'codex_config' || model.source === 'claude_config') && <p>{t(`沿用你在 ${app} 設定的模型與推理強度。`, `Uses the model and reasoning you set in ${app}.`)}</p>}
      {model && model.source === 'default' && !model.unavailable && <p>{t(`你沒有在 ${app} 設定模型，使用帳號的預設模型。`, `No model is set in ${app}, so your account's default is used.`)}</p>}
      {!model && providerName === 'Claude' && <p>{t('你沒有在 Claude Code 設定模型；第一次製作後會顯示實際使用的模型。', 'No model is set in Claude Code; the model actually used shows after the first film.')}</p>}
    </div>
  </details>
}
