// The app's own screens, menus and questions in Traditional Chinese or English, written side by side where they are
// used, as the workbench writes its own (apps/web/src/i18n.ts). The computer's language decides, until the person
// picks one in the workbench.
let language = 'zh-TW'

/** The first language in the computer's list that Clipen speaks; English when it speaks none of them. */
function languageOf(tags) {
  for (const tag of tags ?? []) {
    const lower = String(tag).toLowerCase()
    if (lower.startsWith('zh')) return 'zh-TW'
    if (lower.startsWith('en')) return 'en'
  }
  return 'en'
}
const setLanguage = (next) => { language = next === 'en' ? 'en' : 'zh-TW' }
const spoken = () => language
const t = (zh, en) => (language === 'en' ? en : zh)

module.exports = { t, setLanguage, languageOf, spoken }
