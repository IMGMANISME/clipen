/** Every length of a stylesheet follows the size of the page's own letters, so that one line of index.css makes a page larger as a whole.
 * Hairlines stay as they are, and so does what is inside a url(). */
const LENGTH = /url\((?:"[^"]*"|'[^']*'|[^)]*)\)|(?<![\w.])(\d*\.?\d+)px\b/g

export const rem = (value: string) => value.replace(LENGTH, (whole: string, length?: string) => length === undefined || Number(length) < 2 ? whole : `${Number((Number(length) / 16).toFixed(5))}rem`)

export const inRem = {
  postcssPlugin: 'in-rem',
  Declaration(one: { prop: string; value: string; parent?: unknown }) {
    // What the size itself hangs on.
    if (one.prop === 'font-size' && /^(:root|html)\S*$/.test((one.parent as { selector?: string } | undefined)?.selector ?? '')) return
    const value = rem(one.value)
    if (value !== one.value) one.value = value
  },
  /** How narrow a part has to be to lay itself out another way goes with the size of what stands in it. The page's own width (@media) is not such a part. */
  AtRule(one: { name: string; params: string }) {
    if (one.name !== 'container') return
    const params = rem(one.params)
    if (params !== one.params) one.params = params
  },
}
