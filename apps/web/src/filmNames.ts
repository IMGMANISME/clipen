import { t } from './i18n'

/** "東京散步 2026-12-16（預覽版）.mp4": the project's own name and the day, never media.mp4. */
export function previewFileName(projectName: string, date = new Date()): string {
  const day = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
  // Finder and Windows refuse a few characters in names; they become a plain dash.
  const name = (projectName.trim() || 'Clipen').replace(/[\\/:*?"<>|]+/g, '-').slice(0, 80)
  return `${name} ${day}${t('（預覽版）', ' (preview)')}.mp4`
}

/** 56.8 MB, 1.2 GB. */
export function fileSize(bytes: number): string {
  const megabytes = bytes / 1_000_000
  if (megabytes >= 1000) return `${(megabytes / 1000).toFixed(1)} GB`
  return `${megabytes >= 10 ? Math.round(megabytes) : megabytes.toFixed(1)} MB`
}

/** An estimate shown as the range it may land in: real files vary with how much the picture moves. */
export function sizeRange(bytes: number): string {
  return t(`約 ${fileSize(bytes * 0.7)}–${fileSize(bytes * 1.3)}`, `about ${fileSize(bytes * 0.7)}–${fileSize(bytes * 1.3)}`)
}
