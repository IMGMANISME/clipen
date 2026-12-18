import { useState, type ReactNode } from 'react'
import { t } from './i18n'
import type { AspectRatio } from './api'

const SHAPES: Array<[AspectRatio, number, number, () => string, () => string]> = [
  ['16:9', 16, 9, () => t('橫式', 'Landscape'), () => t('橫式・YouTube', 'Landscape · YouTube')],
  ['9:16', 9, 16, () => t('直式', 'Vertical'), () => t('直式・Reels、Shorts、TikTok', 'Vertical · Reels, Shorts, TikTok')],
  ['1:1', 1, 1, () => t('方形', 'Square'), () => t('方形・貼文', 'Square · Posts')],
  ['4:5', 4, 5, () => t('直式貼文', 'Portrait'), () => t('直式貼文・Instagram', 'Portrait post · Instagram')],
]

/** The film's shape, chosen once with the film; footage of another shape is cropped to fill it. */
export function AspectPicker({ value, disabled, projectId, onChange, children }: { value: AspectRatio; disabled: boolean; projectId?: string; onChange: (value: AspectRatio) => void; children?: ReactNode }) {
  const [sourceRatio, setSourceRatio] = useState<number | null>(null)
  const [coverFailed, setCoverFailed] = useState(false)
  const coverUrl = projectId && !coverFailed ? `/api/projects/${encodeURIComponent(projectId)}/cover` : null
  const active = SHAPES.find(([ratio]) => ratio === value) ?? SHAPES[0]
  const targetRatio = active[1] / active[2]
  const basis = sourceRatio ?? 16 / 9
  const cropW = targetRatio < basis ? (targetRatio / basis) * 100 : 100
  const cropH = targetRatio < basis ? 100 : (basis / targetRatio) * 100

  return <div className={`aspect-layout${coverUrl ? '' : ' no-preview'}`}>
      <div className="aspect-controls">
        <span className="setup-sub-label" id="aspect-picker-label">{t('畫面比例', 'Shape')}</span>
        <div className="aspect-picker" role="radiogroup" aria-labelledby="aspect-picker-label">
          {SHAPES.map(([ratio, across, down, name, use]) => <button key={ratio} type="button" role="radio" aria-checked={value === ratio} data-tip={use()} aria-label={`${ratio} · ${use()}`} disabled={disabled} onClick={() => onChange(ratio)}>
            <span className="aspect-frame" aria-hidden="true"><span className="aspect-shape" style={{ aspectRatio: `${across} / ${down}`, [across >= down ? 'width' : 'height']: '16px' }} /></span>
            <strong>{ratio}</strong>
            <span className="aspect-name">{name()}</span>
          </button>)}
        </div>
        {children}
      </div>
      {coverUrl && <figure className="aspect-crop-demo" aria-label={t(`以素材縮圖示範 ${value} 裁切範圍`, `Crop preview for ${value} on your footage`)}>
        <div className="aspect-crop-frame">
          <div className="aspect-crop-stage" style={{ aspectRatio: `${basis}`, [basis >= 16 / 9 ? 'width' : 'height']: '100%' }}>
            <img
              src={coverUrl}
              alt=""
              onLoad={(event) => {
                const { naturalWidth, naturalHeight } = event.currentTarget
                if (naturalWidth > 0 && naturalHeight > 0) setSourceRatio(naturalWidth / naturalHeight)
              }}
              onError={() => setCoverFailed(true)}
            />
            <div className="aspect-crop-window" style={{ width: `${cropW}%`, height: `${cropH}%` }} aria-hidden="true">
              <img src={coverUrl} alt="" style={{ width: `${(100 / cropW) * 100}%`, height: `${(100 / cropH) * 100}%` }} />
            </div>
          </div>
        </div>
        <figcaption className="aspect-crop-caption">
          <span>{t('裁切示範', 'Crop guide')}</span>
          <strong>{value}</strong>
        </figcaption>
      </figure>}
    </div>
}
