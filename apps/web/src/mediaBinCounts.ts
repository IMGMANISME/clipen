import type { InventoryItem, InventoryItemsPage } from './api'

export type BinCounts = { media: number; video: number; audio: number; image: number; ignored: number; hidden: number }

const isSystemHidden = (item: Pick<InventoryItem, 'display_name'>) => item.display_name.startsWith('._') || item.display_name === '.DS_Store'

/** The media bin's totals: the whole folder's, from the page's counts, since the items load 100 at a time.
 *  Only an older Clipen's page has no counts; then the loaded items are all there is to count. */
export function binCounts(page: Pick<InventoryItemsPage, 'items' | 'counts'> | null): BinCounts {
  const counts = page?.counts
  if (counts) {
    return {
      media: counts.video + counts.audio + counts.image + counts.unknown,
      video: counts.video, audio: counts.audio, image: counts.image, ignored: counts.ignored, hidden: counts.hidden,
    }
  }
  const items = page?.items ?? []
  const media = items.filter((item) => item.status !== 'ignored')
  const ignored = items.filter((item) => item.status === 'ignored')
  return {
    media: media.length,
    video: media.filter((item) => item.kind === 'video').length,
    audio: media.filter((item) => item.kind === 'audio').length,
    image: media.filter((item) => item.kind === 'image').length,
    ignored: ignored.filter((item) => !isSystemHidden(item)).length,
    hidden: ignored.filter(isSystemHidden).length,
  }
}
