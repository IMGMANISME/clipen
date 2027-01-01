import { ACTIVE_THEME, MARK, tileBackground } from './brandTheme'
import type { BrandTheme } from './brandTheme'

export function BrandMark({ size = 26, theme = ACTIVE_THEME }: { size?: number; theme?: BrandTheme }) {
  return (
    <span className="brand-mark" style={{ width: `${size / 16}rem`, height: `${size / 16}rem`, background: tileBackground(theme) }} aria-hidden="true">
      <svg viewBox="0 0 32 32" width="100%" height="100%">
        <path d={MARK.body} fill="none" stroke={theme.mark} strokeWidth={MARK.stroke} />
        {MARK.stick.map((d) => <path key={d} d={d} fill={theme.mark} />)}
      </svg>
    </span>
  )
}
