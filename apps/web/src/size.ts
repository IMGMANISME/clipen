/** How large the page is drawn: 1 in a small window and more in a larger one (index.css says how much). Every length of the stylesheets
 * goes along with it by itself (vite.config.ts), so only what is reckoned in the code asks for it here. */
export function unit(): number {
  if (typeof document === 'undefined' || typeof getComputedStyle === 'undefined') return 1
  return (Number.parseFloat(getComputedStyle(document.documentElement).fontSize) || 16) / 16
}
export const px = (length: number) => length * unit()
