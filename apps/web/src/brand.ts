/** Clipen's mark: a C whose top is a clapperboard stick snapped open. The mark never changes; the tile
 * behind it is a theme, swapped for a season or an event the way one picks a new backdrop. */

export const MARK = {
  body: 'M11.52 15.63 A6.27 6.27 0 0 0 21.89 22.63',
  stroke: 4.44,
  stick: ['M10.52 9.48 L15.59 7.43 L15.67 11.52 L10.60 13.57Z', 'M17.15 6.80 L22.22 4.75 L22.30 8.84 L17.23 10.89Z'],
}

/** A tile and the colour the mark is drawn in, referencing Clipen's darkroom role tokens. */
export type BrandTheme = { name: string; tile: string; mark: string }

export const THEMES = {
  classic: { name: 'Classic gold', tile: 'var(--accent)', mark: 'var(--accent-ink)' },
} satisfies Record<string, BrandTheme>

/** The active brand theme. */
export const ACTIVE_THEME: BrandTheme = THEMES.classic

export function tileBackground(theme: BrandTheme): string {
  return theme.tile
}

function resolveToken(value: string): string {
  const match = value.match(/^var\((--[\w-]+)\)$/)
  if (!match || typeof document === 'undefined') return value
  const resolved = getComputedStyle(document.documentElement).getPropertyValue(match[1]).trim()
  return resolved || value
}

/** The mark on its tile as a standalone SVG, for the browser tab. */
export function markSvg(theme: BrandTheme): string {
  const fill = resolveToken(theme.tile)
  const stroke = resolveToken(theme.mark)
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="${fill}"/>`
    + `<path d="${MARK.body}" fill="none" stroke="${stroke}" stroke-width="${MARK.stroke}"/>`
    + MARK.stick.map((d) => `<path d="${d}" fill="${stroke}"/>`).join('') + '</svg>'
}

/** Point the tab icon at the active theme; the static favicon.svg is the classic one. */
export function applyFavicon(theme: BrandTheme = ACTIVE_THEME) {
  const link = document.querySelector<HTMLLinkElement>('link[rel="icon"]')
  if (!link) return
  const fill = resolveToken(theme.tile)
  if (fill.startsWith('var(')) return
  link.href = `data:image/svg+xml,${encodeURIComponent(markSvg(theme))}`
}
