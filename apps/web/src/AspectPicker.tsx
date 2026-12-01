import { t } from './i18n'
import type { AspectRatio } from './api'

const SHAPES: Array<[AspectRatio, number, number, () => string]> = [
  ['16:9', 16, 9, () => t('橫式・YouTube', 'Landscape · YouTube')],
  ['9:16', 9, 16, () => t('直式・Reels、Shorts、TikTok', 'Vertical · Reels, Shorts, TikTok')],
  ['1:1', 1, 1, () => t('方形・貼文', 'Square · Posts')],
  ['4:5', 4, 5, () => t('直式貼文・Instagram', 'Portrait post · Instagram')],
]

/** The film's shape, chosen once with the film; footage of another shape is cropped to fill it. */
export function AspectPicker({ value, disabled, onChange }: { value: AspectRatio; disabled: boolean; onChange: (value: AspectRatio) => void }) {
  return <>
    <div className="aspect-picker" role="radiogroup" aria-label={t('畫面比例', 'Shape')}>
      {SHAPES.map(([ratio, across, down, use]) => <button key={ratio} type="button" role="radio" aria-checked={value === ratio} disabled={disabled} onClick={() => onChange(ratio)}>
        <span className="aspect-frame" aria-hidden="true"><span className="aspect-shape" style={{ aspectRatio: `${across} / ${down}`, [across >= down ? 'width' : 'height']: '26px' }} /></span>
        <strong>{ratio}</strong><small>{use()}</small>
      </button>)}
    </div>
    <p className="production-hint">{t('之後的每次修改都沿用這個比例。比例不同的素材會裁切填滿，AI 依畫面內容決定保留哪一塊。', 'Every later revision keeps this shape. Footage of another shape is cropped to fill it; the AI chooses which part to keep.')}</p>
  </>
}
