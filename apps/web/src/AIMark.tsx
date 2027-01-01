import antigravity from './brands/antigravity.svg'
import claude from './brands/claude.svg'

// As pictures, each its own document: the ids inside one never meet those of another on the page.
const MARKS: Record<string, string> = { antigravity, claude }

const sized = (size?: number) => size ? { width: `${size / 16}rem`, height: `${size / 16}rem` } : undefined

/** The mark of the AI a name stands for (brands/README.md). It is always beside that name, so it is not read out. */
export function AIMark({ id, size }: { id: string | null | undefined; size?: number }) {
  // OpenAI draws this one in the colour of the text beside it, which a picture file cannot take over.
  if (id === 'codex') return <svg className="ai-mark" style={sized(size)} aria-hidden="true" fill="none" viewBox="0 0 32 32"><path d="M22.356 19.797H17.17M9.662 12.29l1.979 3.576a.511.511 0 0 1-.005.504l-1.974 3.409M30.758 16c0 8.15-6.607 14.758-14.758 14.758-8.15 0-14.758-6.607-14.758-14.758C1.242 7.85 7.85 1.242 16 1.242c8.15 0 14.758 6.608 14.758 14.758Z" stroke="currentColor" strokeLinecap="round" strokeWidth="2.484" /></svg>
  return id && MARKS[id] ? <img className="ai-mark" style={sized(size)} src={MARKS[id]} alt="" aria-hidden="true" /> : null
}
