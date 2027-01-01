/** What the person reads first of an AI's summary: its first sentences, up to two; the whole of it waits in the details. */
export function reportLead(summary: string, longest = /[\u4e00-\u9fff]/.test(summary) ? 90 : 220): string {
  const text = summary.trim()
  if (text.length <= longest) return text
  // A full stop inside a number, .59 or 1.2, ends no sentence.
  const sentences = text.match(/(?:[^。！？!?.]|\.(?=\S))+(?:[。！？!?]+|\.|$)/g) ?? [text]
  let said = ''
  let taken = 0
  for (const one of sentences) {
    if (taken && (said + one).length > longest) break
    said += one
    taken += 1
    if (taken === 2) break
  }
  return said.trim()
}
