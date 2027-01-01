/** What people are told of usage data, in as few words as are true. Tests hold these words, PRIVACY.md and relay/RECORDS.md, which names
 * every name a record can hold, together: `rows` are the rows there that a word stands for, `never` its words of what is never collected. */
import { t } from './i18n'
import type { UsageData } from './api'
import type { StudioIconName } from './StudioIcon'

export type Told = { icon: StudioIconName; name: string; said: string; rows?: string[]; never?: string[] }

/** Every row of RECORDS.md belongs to one of these, or to what 這類 and "etc." cover. */
export const KINDS = {
  times: ['Seconds'],
  errors: ['Errors', 'How it went', 'The tools'],
  features: ['Features', 'Your own changes', 'Exports'],
  like: ['Your computer', 'The AI', 'The film', 'What is in the film', 'Marks'],
}

const never = (): Told => ({ icon: 'lock', name: t('不收', 'Never'), said: t('影片、字幕、你打的字', 'Footage, captions, what you type'), never: ['footage', 'captions', 'what you ask for', 'your notes and answers'] })

/** The page before anything starts. */
export const told = (): Told[] => [
  { icon: 'chart', name: t('會收', 'Collected'), said: t('剪片時間、錯誤這類資料', 'Edit times, errors, etc.'), rows: Object.values(KINDS).flat() },
  never(),
  { icon: 'gear', name: t('關掉', 'Turn off'), said: t('設定裡隨時能關、能刪', 'Any time in Settings, or delete it'), rows: ['To turn it off', 'To have it deleted'] },
]

/** Where a yes has to come first, who asks and what for stand beside the question (EDPB Guidelines 05/2020, 64). */
export const who = () => t('Clipen 的開發者收，只用來改進 Clipen', "For Clipen's maker, only to improve Clipen")

/** The whole of it: a sentence and three lines. */
export const privacy = ({ name, where, keeps }: UsageData['destination']) => ({
  lead: t('Clipen 的開發者只用來改進 Clipen，隨時能關、能刪', "For Clipen's maker, to improve Clipen. Turn off or delete any time"),
  lines: [
    { icon: 'chart', name: t('會收', 'Collected'), said: t('剪片時間、錯誤、用過的功能這類資料', 'Edit times, errors, features used, etc.'), rows: Object.values(KINDS).flat() },
    never(),
    { icon: 'server', name: t('放在', 'Kept'), said: [where ? t(`${name}（${where.zh}）`, `${name} in ${where.en}`) : name, keeps && t(keeps.zh, keeps.en)].filter(Boolean).join(t('，', ', ')), rows: ['Kept at'] },
  ] as Told[],
})
