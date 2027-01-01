// Before anything is drawn: light or dark, as the person picked it (src/look.ts) or as the computer is. A file of its own, for the page
// lets no script stand in it, and one that waits for the rest would show the other look for a moment.
(() => {
  let picked = null
  try { picked = localStorage.getItem('clipen:look') } catch { /* The computer's look, then. */ }
  const light = picked === 'light' || (picked !== 'dark' && matchMedia('(prefers-color-scheme: light)').matches)
  document.documentElement.dataset.look = light ? 'light' : 'dark'
})()
