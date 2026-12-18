import { useEffect, useRef, useState } from 'react'

type Stills = { key: string; stills: string[]; ratio: number; failed: boolean }

/**
 * Stills cut in the browser from a source file, so changing which part of a shot is used shows its footage
 * without asking the server. The last stills stay in place while the next ones are cut, so nothing flickers.
 */
export function useSourceStills(src: string | null, times: number[], height: number, wait = 0): Stills {
  const [state, setState] = useState<Stills>({ key: '', stills: [], ratio: 16 / 9, failed: false })
  const key = `${src ?? ''}|${height}|${times.map((time) => time.toFixed(3)).join(',')}`
  const video = useRef<HTMLVideoElement | null>(null)
  useEffect(() => () => { video.current?.removeAttribute('src'); video.current?.load(); video.current = null }, [])
  useEffect(() => {
    if (!src || !times.length) return
    let cancelled = false
    let element = video.current
    if (!element || element.dataset.src !== src) {
      element?.removeAttribute('src')
      element = document.createElement('video')
      element.muted = true; element.preload = 'auto'; element.playsInline = true
      element.dataset.src = src; element.src = src
      video.current = element
    }
    const clip = element
    const canvas = document.createElement('canvas')
    const pen = canvas.getContext('2d')
    const found: string[] = []
    let index = 0
    let ratio = 16 / 9
    function seekNext() {
      if (cancelled) return
      if (index >= times.length) { setState({ key, stills: [...found], ratio, failed: false }); return }
      const time = times[index]
      clip.currentTime = Math.max(0, Math.min(time, (clip.duration || time + 1) - .05))
    }
    function seeked() {
      if (cancelled || !pen) return
      try { pen.drawImage(clip, 0, 0, canvas.width, canvas.height); found[index] = canvas.toDataURL('image/jpeg', .7) } catch { found[index] = '' }
      index += 1
      // Publish in batches so a long strip fills in without a render for every still.
      if (index % 6 === 0 && index < times.length) setState({ key, stills: [...found, ...blanks(found.length, times.length)], ratio, failed: false })
      seekNext()
    }
    function begin() {
      if (cancelled) return
      ratio = clip.videoWidth && clip.videoHeight ? clip.videoWidth / clip.videoHeight : ratio
      canvas.height = height; canvas.width = Math.max(1, Math.round(height * ratio))
      seekNext()
    }
    function failed() { if (!cancelled) setState((last) => ({ ...last, key, failed: true })) }
    clip.addEventListener('seeked', seeked)
    clip.addEventListener('error', failed)
    const timer = window.setTimeout(() => {
      if (clip.readyState >= 2) begin()
      else clip.addEventListener('loadeddata', begin, { once: true })
    }, wait)
    return () => {
      cancelled = true; window.clearTimeout(timer)
      clip.removeEventListener('seeked', seeked); clip.removeEventListener('error', failed); clip.removeEventListener('loadeddata', begin)
    }
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  return state
}

/** Blank places for the stills not cut yet. */
function blanks(have: number, want: number) { return Array.from({ length: Math.max(0, want - have) }, () => '') }
