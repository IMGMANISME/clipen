import { t } from './i18n'

/** The way to what belongs to one account of the computer, which carries the name of that account. */
const HOME = /^(?:~|[A-Za-z]:[\\/]Users[\\/](?!Public(?:[\\/]|$))[^\\/]+|\/Users\/(?!Shared(?:\/|$))[^/]+|\/home\/[^/]+|(?:\/run)?\/media\/[^/]+)(?=[\\/]|$)/i

/** A folder or file as the page names it: its last few names, with the disk it is on where that is another one. The way there is left
 * out: it holds the name of the person's account, which is nobody's business in a recording or a screenshot, and it is opened with a
 * button, not by reading. The same is told of the app's own windows in desktop/app/places.cjs. */
export function placeName(path: string, names = 2, disk = true): string {
  const own = path.replace(HOME, ''), parts = own.split(/[\\/]/).filter(Boolean)
  const on = own.startsWith('/Volumes/') ? parts.splice(0, 1) && parts[0] : /^[A-Za-z]:/.test(own) ? parts[0] : ''
  if (!parts.length) return own === path ? path : t('主資料夾', 'Home folder')
  const last = parts.slice(-names).join(' / '), between = parts.length - names
  return disk && on && between > 0 ? [on, ...(between > 1 ? ['…'] : []), last].join(' / ') : last
}
