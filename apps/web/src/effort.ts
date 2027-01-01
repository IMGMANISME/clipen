import { english, localized, t } from './i18n'

export const EFFORTS: Record<string, string> = localized(() => english
  ? { minimal: 'Minimal', low: 'Low', medium: 'Medium', high: 'High', xhigh: 'Very high', max: 'Max', ultra: 'Ultra' }
  : { minimal: '最低', low: '低', medium: '中', high: '高', xhigh: '很高', max: '最高', ultra: '極高' })
export const effortName = (effort: string) => EFFORTS[effort] ?? effort

/** Said where the level is picked, and once more where a film is handed over with it. */
export const longText = () => t('慢很多，也用很多額度', 'Much slower, uses far more')
