import { ACTIVE_THEME, MARK, tileBackground } from './brand'
import type { BrandTheme } from './brand'

export function BrandMark({ size = 26, theme = ACTIVE_THEME }: { size?: number; theme?: BrandTheme }) {
  return (
    <span className="brand-mark" style={{ width: size, height: size, background: tileBackground(theme) }} aria-hidden="true">
      <svg viewBox="0 0 32 32" width={size} height={size}>
        <path d={MARK.body} fill="none" stroke={theme.mark} strokeWidth={MARK.stroke} />
        {MARK.stick.map((d) => <path key={d} d={d} fill={theme.mark} />)}
      </svg>
    </span>
  )
}
