/** Clipen's mark: a C whose top is a clapperboard stick snapped open. The mark never changes; the tile
 * behind it is a theme, swapped for a season or an event the way one picks a new backdrop. */

export const MARK = {
  body: 'M11.52 15.63 A6.27 6.27 0 0 0 21.89 22.63',
  stroke: 4.44,
  stick: ['M10.52 9.48 L15.59 7.43 L15.67 11.52 L10.60 13.57Z', 'M17.15 6.80 L22.22 4.75 L22.30 8.84 L17.23 10.89Z'],
}

/** A tile: one colour, or several run corner to corner; and the colour the mark is drawn in. */
export type BrandTheme = { name: string; tile: string[]; mark: string }

export const THEMES = {
  classic: { name: 'Classic gold', tile: ['#e9b44c'], mark: '#1c1404' },
  black: { name: 'Black', tile: ['#0e0f13'], mark: '#e9b44c' },
  white: { name: 'White', tile: ['#f5f3ee'], mark: '#1c1404' },
  sunset: { name: 'Sunset', tile: ['#ff9a3c', '#e9445a', '#6b2fbf'], mark: '#ffffff' },
  neon: { name: 'Neon', tile: ['#24e0c8', '#0b5cff', '#13093a'], mark: '#ffffff' },
  christmas: { name: 'Christmas', tile: ['#c8202f', '#7d0f1c'], mark: '#fff7e0' },
} satisfies Record<string, BrandTheme>

/** The theme in use. Change this one line to dress Clipen for a season. */
export const ACTIVE_THEME: BrandTheme = THEMES.classic

export function tileBackground(theme: BrandTheme): string {
  return theme.tile.length > 1 ? `linear-gradient(135deg, ${theme.tile.join(', ')})` : theme.tile[0]
}

/** The mark on its tile as a standalone SVG, for the browser tab. */
export function markSvg(theme: BrandTheme): string {
  const fill = theme.tile.length > 1 ? 'url(#tile)' : theme.tile[0]
  const gradient = theme.tile.length > 1
    ? `<defs><linearGradient id="tile" x1="0" y1="0" x2="1" y2="1">${theme.tile.map((colour, i) => `<stop offset="${i / (theme.tile.length - 1)}" stop-color="${colour}"/>`).join('')}</linearGradient></defs>`
    : ''
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">${gradient}<rect width="32" height="32" rx="7" fill="${fill}"/>`
    + `<path d="${MARK.body}" fill="none" stroke="${theme.mark}" stroke-width="${MARK.stroke}"/>`
    + MARK.stick.map((d) => `<path d="${d}" fill="${theme.mark}"/>`).join('') + '</svg>'
}

/** Point the tab icon at the active theme; the static favicon.svg is the classic one. */
export function applyFavicon(theme: BrandTheme = ACTIVE_THEME) {
  const link = document.querySelector<HTMLLinkElement>('link[rel="icon"]')
  if (link) link.href = `data:image/svg+xml,${encodeURIComponent(markSvg(theme))}`
}
