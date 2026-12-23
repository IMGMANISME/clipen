import { t } from './i18n'
import type { DesignField } from './api'

// Names a design commonly gives its words and colours, said plainly. A design that names a field itself
// (data-clipen-label, or --clipen-label-<key>) keeps its own name.
const WORDS: Record<string, [string, string]> = {
  title: ['標題', 'Title'], heading: ['標題', 'Title'], headline: ['標題', 'Title'], main: ['主要文字', 'Main text'],
  sub: ['副標', 'Subtitle'], subtitle: ['副標', 'Subtitle'], subhead: ['副標', 'Subtitle'], kicker: ['小標', 'Kicker'],
  label: ['標籤', 'Label'], tag: ['標籤', 'Tag'], caption: ['說明文字', 'Caption'], body: ['內文', 'Body text'],
  text: ['文字', 'Text'], name: ['名字', 'Name'], place: ['地點', 'Place'], location: ['地點', 'Place'],
  date: ['日期', 'Date'], time: ['時間', 'Time'], number: ['數字', 'Number'], price: ['價格', 'Price'],
  chapter: ['章節', 'Chapter'], quote: ['引言', 'Quote'], note: ['註記', 'Note'], cta: ['行動呼籲', 'Call to action'],
}
const COLOURS: Record<string, [string, string]> = {
  ink: ['文字色', 'Text colour'], text: ['文字色', 'Text colour'], fg: ['文字色', 'Text colour'], foreground: ['文字色', 'Text colour'],
  bg: ['背景色', 'Background'], background: ['背景色', 'Background'], paper: ['底色', 'Paper'], base: ['底色', 'Base'],
  accent: ['強調色', 'Accent'], highlight: ['強調色', 'Highlight'], primary: ['主色', 'Main colour'], secondary: ['輔助色', 'Second colour'],
  line: ['線條色', 'Lines'], stroke: ['外框色', 'Outline'], shadow: ['陰影色', 'Shadow'], border: ['邊框色', 'Border'],
  pink: ['粉紅', 'Pink'], red: ['紅', 'Red'], orange: ['橘', 'Orange'], yellow: ['黃', 'Yellow'], gold: ['金', 'Gold'],
  green: ['綠', 'Green'], mint: ['薄荷綠', 'Mint'], teal: ['藍綠', 'Teal'], blue: ['藍', 'Blue'], navy: ['深藍', 'Navy'],
  sky: ['天藍', 'Sky blue'], purple: ['紫', 'Purple'], violet: ['紫', 'Violet'], brown: ['棕', 'Brown'],
  cream: ['米白', 'Cream'], white: ['白', 'White'], black: ['黑', 'Black'], grey: ['灰', 'Grey'], gray: ['灰', 'Grey'],
}

/** What a field of the graphic editor is called: the design's own name, a plain name for a common key, or
 * "文字 2" / "顏色 3" in place of a code word nobody would recognise. */
export function fieldLabel(field: DesignField, kind: 'texts' | 'colors', index: number): string {
  if (field.label && field.label !== field.key) return field.label
  const words = (field.key ?? '').toLowerCase().split(/[-_\s]+/).filter(Boolean)
  const names = kind === 'texts' ? WORDS : COLOURS
  const known = words.map((word) => names[word.replace(/\d+$/, '')]).filter(Boolean)
  if (known.length) {
    const number = (field.key.match(/(\d+)$/) ?? [])[1]
    return t(known.map(([zh]) => zh).join(''), known.map(([, en]) => en).join(' ')) + (number ? ` ${number}` : '')
  }
  // A key already in the person's words (e.g. 地點) is a name, not a code word.
  if (/[\u0080-\uffff]/.test(field.key)) return field.key
  return kind === 'texts' ? t(`文字 ${index + 1}`, `Text ${index + 1}`) : t(`顏色 ${index + 1}`, `Colour ${index + 1}`)
}
