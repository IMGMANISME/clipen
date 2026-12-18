import { t } from './i18n'
/** The dark stand-in while a picture is being made, or when it could not be. */
export function FrameWait({ failed = false }: { failed?: boolean }) {
  return <div className="rv-ai-stage rv-frame-wait" role="status">
    <p>{failed ? t('這個畫面暫時無法顯示', 'This picture can’t be shown right now') : t('畫面產生中', 'Making the picture')}</p>
  </div>
}
