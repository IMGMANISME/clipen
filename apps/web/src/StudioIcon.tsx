import type { CSSProperties } from 'react'
const paths = {
  film: 'M4 3h16v18H4zM4 8h16M4 16h16M8 3v5m8-5v5M8 16v5m8-5v5',
  play: 'm9 5 11 7-11 7V5Z',
  pause: 'M9 6v12M15 6v12',
  edit: 'm14 5 5 5M4 20l4-1L20 7a2.1 2.1 0 0 0-3-3L5 16l-1 4Z',
  sparkle: 'm12 3 2.7 6.3L21 12l-6.3 2.7L12 21l-2.7-6.3L3 12l6.3-2.7L12 3Zm7-2v4m-2-2h4',
  folder: 'M3 7V5h6l2 2h10v13H3V7Z',
  plus: 'M12 5v14M5 12h14',
  arrow: 'M5 12h14m-6-6 6 6-6 6',
  audio: 'M4 9v6m4-10v14m4-16v18m4-16v14m4-10v6',
  text: 'M4 5h16M12 5v15m-4 0h8',
  layers: 'm12 3 10 5-10 5L2 8l10-5Zm-9 9 9 5 9-5M3 16l9 5 9-5',
  download: 'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
  check: 'm5 12 4 4L19 6',
  'arrow-left': 'M19 12H5m6-6-6 6 6 6',
  sidebar: 'M3 4h18v16H3zM15 4v16',
  help: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm-2.4-12a2.5 2.5 0 1 1 3.4 2.3c-.7.3-1 .8-1 1.7M12 16.8h.01',
  layout: 'M3 4h18v16H3zM3 10h18M9 10v10',
  palette: 'M12 3a9 9 0 0 0 0 18c1.4 0 2-.9 1.6-1.9-.4-1 .2-2.1 1.4-2.1h2.2a3.8 3.8 0 0 0 3.8-3.8C21 6.9 17 3 12 3ZM7.5 11h.01M10 7.5h.01M14.5 7.5h.01',
  music: 'M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0Zm11-2a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z',
  history: 'M3 12a9 9 0 1 0 3-6.7M3 4v5h5M12 7v5l3 2',
  more: 'M5 12h.01M12 12h.01M19 12h.01',
  refresh: 'M20 12a8 8 0 1 1-2.6-5.9M20 4v5h-5',
  keyboard: 'M3 6h18v12H3zM7 10h.01M11 10h.01M15 10h.01M7 14h10',
  warning: 'M12 3 2 20h20L12 3Zm0 7v5m0 3h.01',
  minus: 'M5 12h14',
  fit: 'M3 5v14M21 5v14M6 12h4M8 9l3 3-3 3M18 12h-4M16 9l-3 3 3 3',
  next: 'M5 5v14l10-7L5 5Zm14 0v14',
  stop: 'M6 6h12v12H6z',
  star: 'm12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3l-5.6 2.9 1.1-6.2L3 9.6l6.2-.9L12 3Z',
  copy: 'M9 9h10v10H9zM5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1',
  trash: 'M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3',
  sort: 'M4 7h12M4 12h9M4 17h6M18 7v10m0 0-3-3m3 3 3-3',
  lock: 'M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4',
  screen: 'M3 4h18v12H3zM8 20h8M12 16v4',
  slip: 'M4 5v14M20 5v14M8 12h8M10 9l-3 3 3 3M14 9l3 3-3 3',
  focus: 'M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7',
  'focus-exit': 'M13 5v6h6M13 11l7-7M11 19v-6H5M11 13l-7 7',
  sliders: 'M4 6h9m4 0h3M4 12h3m4 0h9M4 18h11m4 0h1M15 4v4M9 10v4M17 16v4',
}
export type StudioIconName = keyof typeof paths
export function StudioIcon({ name, size = 18, style }: { name: StudioIconName; size?: number; style?: CSSProperties }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={name === 'more' ? 3 : 1.5} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" style={style}>
    {/* Every line icon draws at 1.5px whatever its size; the card's … menu keeps its heavier dots. */}
    <path d={paths[name]} vectorEffect={name === 'more' ? undefined : 'non-scaling-stroke'} /></svg>
}
