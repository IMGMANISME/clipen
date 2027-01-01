import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

// Exercise the real hooks and event handlers without a DOM or paid backend.
function harness(t, { values = new Map(), api = {} } = {}) {
  const previousStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  } })
  t.after(() => { if (previousStorage) Object.defineProperty(globalThis, 'localStorage', previousStorage); else delete globalThis.localStorage })
  // The review marks the page while it is shown, so it can fill the window.
  const pageClasses = new Set()
  const previousDocument = Object.getOwnPropertyDescriptor(globalThis, 'document')
  Object.defineProperty(globalThis, 'document', { configurable: true, value: { addEventListener() {}, removeEventListener() {}, documentElement: { classList: {
    toggle: (name, on) => (on ? pageClasses.add(name) : pageClasses.delete(name)),
    remove: (name) => pageClasses.delete(name),
  } } } })
  t.after(() => { if (previousDocument) Object.defineProperty(globalThis, 'document', previousDocument); else delete globalThis.document })
  const slots = []
  let cursor = 0, effects = [], cleanups = []
  const react = {
    useState(initial) {
      const index = cursor++
      if (!slots[index]) slots[index] = { value: typeof initial === 'function' ? initial() : initial }
      return [slots[index].value, (value) => { slots[index].value = typeof value === 'function' ? value(slots[index].value) : value }]
    },
    useCallback(fn) { cursor++; return fn },
    useRef(initial) { const index = cursor++; return slots[index] ??= { current: initial } },
    useMemo(make) { return make() },
    useEffect(effect, deps) {
      const index = cursor++
      const prev = slots[index]
      const changed = !prev || !deps || !prev.deps || deps.length !== prev.deps.length || deps.some((value, i) => !Object.is(value, prev.deps[i]))
      if (changed) {
        slots[index] = { deps }
        effects.push(effect)
      }
    },
    useLayoutEffect(effect, deps) { react.useEffect(effect, deps) },
    useId() { cursor++; return 'review' },
    useSyncExternalStore(_subscribe, read) { return read() },
    createContext(value) { return { value } },
    useContext(context) { return context.value },
  }
  const load = createSourceLoader({ react, './api': { async getFilmExport() { return { job: null } }, ...api }, './providerContext': {
    useProvider: () => ({ id: 'codex', name: 'Codex' }), providerName: (id) => id,
  } })
  return {
    load, values,
    render(render) { cursor = 0; effects = []; return render() },
    async flushEffects() { cleanups = effects.map((effect) => effect()); await new Promise(setImmediate) },
    cleanup() { cleanups.forEach((cleanup) => cleanup?.()) },
  }
}

function find(tree, predicate) {
  const nodes = []
  function walk(node) {
    if (Array.isArray(node)) { node.forEach(walk); return }
    if (!node || typeof node !== 'object') return
    if (predicate(node)) nodes.push(node)
    walk(node.props?.children)
  }
  walk(tree)
  assert.equal(nodes.length, 1)
  return nodes[0]
}
const legacyKey = 'clipen:prompt-draft:project:refinement'
const currentKey = 'clipen:prompt-draft:v2:project:refinement:run'
const savedPrompts = Array.from({ length: 30 }, (_, i) => ({ kind: 'refinement', source: 'saved', text: `收藏 ${i}` }))

test('migration checks later history pages before treating a legacy request as unsent', async (t) => {
  const calls = []
  const h = harness(t, { values: new Map([[legacyKey, '已送出的刪除要求']]), api: {
    async getProductionPrompts(project, offset) {
      calls.push([project, offset])
      return { total: 31, prompts: offset === 0 ? savedPrompts : [{ kind: 'refinement', source: 'submitted', text: '已送出的刪除要求' }] }
    },
  } })
  const { usePromptDraft } = h.load('usePromptDraft')
  h.render(() => usePromptDraft('project', 'refinement', '', 'run'))
  await h.flushEffects()
  assert.deepEqual(calls, [['project', 0], ['project', 30]])
  assert.equal(h.render(() => usePromptDraft('project', 'refinement', '', 'run'))[0], '')
  assert.equal(h.values.get(currentKey), '')
  assert.equal(h.values.has(legacyKey), false)
})

test('migration preserves a genuinely unsent draft after checking every history page', async (t) => {
  const h = harness(t, { values: new Map([[legacyKey, '尚未送出的修改']]), api: {
    async getProductionPrompts(project, offset) { return { total: 31, prompts: offset === 0 ? savedPrompts : [{ kind: 'refinement', source: 'submitted', text: '另一份要求' }] } },
  } })
  h.render(() => h.load('usePromptDraft').usePromptDraft('project', 'refinement', '', 'run'))
  await h.flushEffects()
  assert.equal(h.values.get(currentKey), '尚未送出的修改')
})

test('failed or incomplete later pages do not discard or migrate the legacy draft', async (t) => {
  for (const failure of ['network', 'incomplete']) {
    const h = harness(t, { values: new Map([[legacyKey, '原草稿']]), api: {
      async getProductionPrompts(project, offset) {
        if (offset === 0) return { total: 31, prompts: savedPrompts }
        if (failure === 'network') throw new Error('offline')
        return { total: 31, prompts: [] }
      },
    } })
    h.render(() => h.load('usePromptDraft').usePromptDraft('project', 'refinement', '', 'run'))
    await h.flushEffects()
    assert.equal(h.values.get(legacyKey), '原草稿')
    assert.equal(h.values.has(currentKey), false)
  }
})

test('typing or leaving while later history is loading cannot overwrite new text', async (t) => {
  for (const action of ['type', 'leave']) {
    let finish
    const h = harness(t, { values: new Map([[legacyKey, '舊草稿']]), api: {
      async getProductionPrompts(project, offset) {
        return offset === 0 ? { total: 31, prompts: savedPrompts } : new Promise((resolve) => { finish = resolve })
      },
    } })
    const [, update] = h.render(() => h.load('usePromptDraft').usePromptDraft('project', 'refinement', '', 'run'))
    await h.flushEffects()
    if (action === 'type') update('剛輸入的新內容')
    else h.cleanup()
    finish({ total: 31, prompts: [{ kind: 'refinement', source: 'submitted', text: '舊草稿' }] })
    await new Promise(setImmediate)
    assert.equal(h.values.get(legacyKey), '舊草稿')
    assert.equal(h.values.get(currentKey), action === 'type' ? '剛輸入的新內容' : undefined)
  }
})

const timeline = { frame_rate: { num: 30, den: 1 }, duration_frames: 90, tracks: [{ kind: 'video', items: [{ item_id: 'shot', start_frame: 0, duration_frames: 90, effects: [] }] }] }
const note = { reference_id: 'saved', kind: 'location', note: '已儲存的地點', current_range: { item_id: 'shot', start_frame: 0, at_frame: 1, duration_frames: 90 } }
const data = { revision: { revision_id: 'new', timeline }, audio_assets: [], references: { version: 1, items: [note] }, history: [{ revision_id: 'old', number: 1, created_at: '2026-10-29T00:00:00Z', preview_url: '/preview/one' }] }
const draftKey = 'clipen:review-note-draft:project:run'
const oldDraft = { revisionId: 'old', form: { referenceId: '', at: 1, end: '', kind: 'change', target: '', note: '尚未記下的珍貴草稿', gain: -12, fill: true, layer: '' } }

test('editing another note cannot replace an outdated draft; remarking retains its text', (t) => {
  const h = harness(t, { values: new Map([[draftKey, JSON.stringify(oldDraft)]]) })
  const props = { visible: true, projectId: 'project', runId: 'run', csrf: 'token', video: null, disabled: false, onChanged() {}, onDirty() {}, data }
  const render = () => h.render(() => h.load('ReviewNotes').ReviewNotes(props))
  const tree = render()
  const edit = find(tree, (node) => node.props?.label === '修改')
  assert.equal(edit.props.disabled, true)
  edit.props.onClick() // Also check the handler guard, independent of disabled styling.
  assert.deepEqual(JSON.parse(h.values.get(draftKey)), oldDraft)
  // Notes are added from the timeline's own button, beside the moment they mark.
  find(tree, (node) => typeof node.props?.onMark === 'function').props.onMark()
  const relocated = JSON.parse(h.values.get(draftKey))
  assert.equal(relocated.revisionId, 'new')
  assert.equal(relocated.form.note, oldDraft.form.note)
})

test('explicitly discarding an outdated draft allows editing saved notes again', (t) => {
  const h = harness(t, { values: new Map([[draftKey, JSON.stringify(oldDraft)]]) })
  const props = { visible: true, projectId: 'project', runId: 'run', csrf: 'token', video: null, disabled: false, onChanged() {}, onDirty() {}, data }
  const render = () => h.render(() => h.load('ReviewNotes').ReviewNotes(props))
  find(render(), (node) => node.type === 'button' && node.props.children === '不要了').props.onClick()
  assert.equal(h.values.has(draftKey), false)
  const edit = find(render(), (node) => node.props?.label === '修改')
  assert.equal(edit.props.disabled, false)
  edit.props.onClick()
  assert.equal(JSON.parse(h.values.get(draftKey)).form.referenceId, note.reference_id)
})

test('looking at an older version never restores it; going back asks first', async (t) => {
  // The live quota is read on a timer; no timer runs here.
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { location: { search: '' }, setInterval: () => 0, clearInterval() {}, setTimeout: () => 0, clearTimeout() {}, addEventListener() {}, removeEventListener() {} } })
  t.after(() => { if (previousWindow) Object.defineProperty(globalThis, 'window', previousWindow); else delete globalThis.window })
  const previousNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { language: 'zh-TW', languages: ['zh-TW'] } })
  t.after(() => { if (previousNavigator) Object.defineProperty(globalThis, 'navigator', previousNavigator); else delete globalThis.navigator })
  const restored = []
  const h = harness(t, { api: { async getProductionWorkbench() { return data }, async restoreProduction(...args) { restored.push(args) }, async getProviderAccount() { return { quota: null } } } })
  const props = { visible: true, projectId: 'project', runId: 'run', revisionId: 'new', csrf: 'token', active: false, musicId: '', previews: [], onChanged() {}, onMusicChange() {} }
  const render = () => h.render(() => h.load('ProductionWorkbench').ProductionWorkbench(props))
  render()
  await h.flushEffects()
  const menu = find(render(), (node) => node.props?.label === '修改紀錄')
  let closed = 0
  find(menu.props.children(() => { closed++ }), (node) => node.props?.label === '看這一版').props.onClick()
  assert.equal(closed, 1)
  const studio = () => find(render(), (node) => typeof node.props?.onSaveComponent === 'function')
  const { film, bar } = studio().props.past
  assert.equal(film.version.preview_url, '/preview/one')
  find(bar, (node) => node.type === 'button' && node.props.children === '回到這一版').props.onClick()
  // Going back first says what will happen; nothing changes until it is confirmed.
  assert.deepEqual(restored, [])
  const dialog = () => find(render(), (node) => node.props?.label === '回到這一版' && 'open' in node.props)
  find(dialog(), (node) => node.type === 'button' && node.props.children === '取消').props.onClick()
  assert.deepEqual(restored, [])
  find(studio().props.past.bar, (node) => node.type === 'button' && node.props.children === '回到現在').props.onClick()
  assert.equal(studio().props.past, null)
  assert.deepEqual(restored, [])
})

test('an earlier version shows its own timeline and leaves the film there is now as it was', (t) => {
  const pressed = {}
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { location: { search: '' }, setInterval: () => 0, clearInterval() {}, setTimeout: () => 0, clearTimeout() {}, addEventListener(kind, does) { (pressed[kind] ??= []).push(does) }, removeEventListener() {} } })
  t.after(() => { if (previousWindow) Object.defineProperty(globalThis, 'window', previousWindow); else delete globalThis.window })
  const h = harness(t)
  const { ReviewTimeline } = h.load('ReviewTimeline'), { EarlierTimeline, EarlierPicture, EarlierControls } = h.load('EarlierFilm')
  const was = { ...timeline, duration_frames: 60, tracks: [{ kind: 'video', items: [{ item_id: 'first', start_frame: 0, duration_frames: 60, effects: [] }] }] }
  const film = { version: { ...data.history[0], revision_id: 'old' }, is: { revision: { revision_id: 'old', timeline: was }, in_the_picture: [], film_changed: [], components: [], paintings: [] }, failed: false, player: { current: null }, now: 1.5, paused: true, fps: 30, seconds: 2, seek() {}, toggle() {}, step() {}, setNow() {}, setPaused() {} }
  const props = { visible: true, projectId: 'project', runId: 'run', csrf: 'token', video: null, disabled: false, onChanged() {}, onDirty() {}, data, past: { film, bar: null } }
  const tree = h.render(() => h.load('ReviewNotes').ReviewNotes(props))
  for (const part of [EarlierPicture, EarlierControls, EarlierTimeline]) assert.equal(find(tree, (node) => node.type === part).props.film, film)
  // The timeline there is now stays mounted, unseen and out of reach, so that it comes back as it was left.
  const waiting = find(tree, (node) => node.type === ReviewTimeline)
  assert.equal(waiting.props.away, true); assert.equal(waiting.props.timeline, timeline)
  assert.equal(find(tree, (node) => node.type === 'aside').props.inert, true)
  // The one shown is that version's, at that version's time, and offers nothing that changes a film.
  const shown = h.render(() => EarlierTimeline({ film }))
  assert.equal(shown.type, ReviewTimeline); assert.equal(shown.props.timeline, was); assert.equal(shown.props.now, 1.5)
  assert.deepEqual(Object.keys(shown.props).filter((name) => /^on[A-Z]/.test(name)), ['onSeek'])
  // Its timeline is never the current one's while it is read or cannot be.
  for (const failed of [false, true]) assert.equal(find(EarlierTimeline({ film: { ...film, is: null, failed } }), (node) => node.props?.role === 'status').type, 'p')
})

test('finishing an AI run refreshes the report and history even when revisionId is unchanged', async (t) => {
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  const previousNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: {
    location: { search: '' }, setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {}, addEventListener() {}, removeEventListener() {},
  } })
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { language: 'zh-TW', languages: ['zh-TW'] } })
  t.after(() => {
    if (previousWindow) Object.defineProperty(globalThis, 'window', previousWindow); else delete globalThis.window
    if (previousNavigator) Object.defineProperty(globalThis, 'navigator', previousNavigator); else delete globalThis.navigator
  })
  let stage = 'running'
  let fetches = 0
  const renders = []
  const runningData = {
    revision: { revision_id: 'rev-2', timeline },
    audio_assets: [],
    references: { version: 1, items: [] },
    history: [{ revision_id: 'rev-1', kind: 'ai_complete', label: 'Codex 製作完成', number: 1, created_at: '2026-10-29T00:00:00Z' }],
  }
  const finishedData = {
    ...runningData,
    history: [
      {
        revision_id: 'rev-2',
        kind: 'ai_complete',
        label: 'Codex 打磨完成',
        number: 2,
        created_at: '2026-10-29T00:05:00Z',
        report: { summary: '已加快節奏並換上新標題', changes: [], notes: [], not_done: [] },
      },
      ...runningData.history,
    ],
  }
  const usageData = {
    ...finishedData,
    ai_usage: { input_tokens: 1000, cached_input_tokens: 200, output_tokens: 300, total_tokens: 1300 },
    history: [{ ...finishedData.history[0], usage: { input_tokens: 1000, cached_input_tokens: 200, output_tokens: 300, total_tokens: 1300 } }, ...runningData.history],
  }
  const h = harness(t, {
    api: {
      async getAiLive() { return { steps: [] } },
      async getProviderAccount() { return { quota: null } },
      async renderProduction(_csrf, _project, _run, revision) { renders.push(revision) },
      async getProductionWorkbench() {
        fetches++
        return stage === 'running' ? runningData : stage === 'finished' ? finishedData : usageData
      },
    },
  })
  const base = { visible: true, projectId: 'project', runId: 'run', revisionId: 'rev-2', csrf: 'token', musicId: '', previews: [], onChanged() {}, onMusicChange() {} }
  const render = (extra) => h.render(() => h.load('ProductionWorkbench').ProductionWorkbench({ ...base, ...extra }))

  // While running, rev-2 is already the draft revision but the change report and history entry do not exist yet.
  render({ active: true, runState: 'running', runCompletedAt: null, providerAttemptId: null })
  await h.flushEffects()
  assert.equal(fetches, 1)
  const studioWhileRunning = find(render({ active: true, runState: 'running', runCompletedAt: null, providerAttemptId: null }), (node) => typeof node.props?.onSaveComponent === 'function')
  assert.equal(studioWhileRunning.props.report, undefined)
  // The AI renders its own previews while it works; the page does not start one for it.
  assert.deepEqual(renders, [])

  // When the run finishes on the same revisionId, workbench reloads and shows the report and new history entry.
  stage = 'finished'
  render({ active: false, runState: 'succeeded', runCompletedAt: '2026-10-29T00:05:00Z', providerAttemptId: null })
  await h.flushEffects()
  assert.equal(fetches, 2)
  const finishedTree = render({ active: false, runState: 'succeeded', runCompletedAt: '2026-10-29T00:05:00Z', providerAttemptId: null })
  const studioAfterFinish = find(finishedTree, (node) => typeof node.props?.onSaveComponent === 'function')
  assert.ok(studioAfterFinish.props.report)
  const menu = find(finishedTree, (node) => node.props?.label === '修改紀錄')
  const versionsList = find(menu.props.children(() => {}), (node) => node.type === 'ol')
  assert.equal(versionsList.props.children.length, 2)

  // When provider usage arrives moments later, workbench refreshes once more without needing a page reload.
  stage = 'usage'
  render({ active: false, runState: 'succeeded', runCompletedAt: '2026-10-29T00:05:00Z', providerAttemptId: 'att-1' })
  await h.flushEffects()
  assert.equal(fetches, 3)
  // The finished version had no preview, so it was updated on its own, once.
  assert.deepEqual(renders, ['rev-2'])
})

test('what was put into the film is done with, though the page hears of the new version in the same breath as that it is made', async (t) => {
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { location: { search: '' }, setInterval: () => 0, clearInterval() {}, setTimeout: () => 0, clearTimeout() {}, addEventListener() {}, removeEventListener() {} } })
  t.after(() => { if (previousWindow) Object.defineProperty(globalThis, 'window', previousWindow); else delete globalThis.window })
  const card = { id: 'card', name: 'card', kind: 'words', text: '不加麵包', texts: ['不加麵包'], at: 0, start_frame: 0, duration_frames: 60 }
  const look = { element: 'card', frame: 1, box: [80, 440, 300, 60], picture: 'x', picture_box: [80, 440, 300, 60], others: [], texts: ['不加麵包'], letters: { texts: ['不加麵包'], type: {}, font: 'A', size: 100, weight: 700, colour: '#fff', fonts: ['A'], weights: {} } }
  const at = (id) => ({ ...data, revision: { revision_id: id, timeline }, in_the_picture: [card] })
  for (const made of ['next', 'elsewhere']) {
    const h = harness(t, { api: { async lookAtElement() { return look }, async editByHand() { return { state: 'done', done: 1, of: 1, error: null, revision_id: 'next' } } } })
    const props = { visible: true, projectId: 'project', runId: 'run', csrf: 'token', video: null, disabled: false, onChanged() {}, onDirty() {}, data: at('new'), async onRefresh() { props.data = at('next') } }
    const render = () => h.render(() => h.load('ReviewNotes').ReviewNotes(props))
    const panel = () => find(render(), (node) => typeof node.props?.onApply === 'function' && node.props.moves)
    find(render(), (node) => typeof node.props?.onSelectElement === 'function').props.onSelectElement('card')
    await new Promise(setImmediate)
    panel().props.onStyle({ type: {}, words: { 不加麵包: '完全不加' } })
    assert.deepEqual(Object.keys(panel().props.moves), ['card'])
    if (made === 'next') { panel().props.onApply(); await new Promise(setImmediate) } else props.data = at('next')
    render()
    // Of this page's own making nothing is left to put in; beside a version from elsewhere it still waits, open as it was.
    if (made === 'next') assert.throws(panel)
    else assert.deepEqual(Object.keys(panel().props.moves), ['card'])
  }
})

test('what is not in the film yet is there when the page is opened again, only cannot be put in while an AI works, and is gone once left', async (t) => {
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { location: { search: '' }, setInterval: () => 0, clearInterval() {}, setTimeout: () => 0, clearTimeout() {}, addEventListener() {}, removeEventListener() {} } })
  t.after(() => { if (previousWindow) Object.defineProperty(globalThis, 'window', previousWindow); else delete globalThis.window })
  const card = { id: 'card', name: 'card', kind: 'words', text: '出發', texts: ['出發'], at: 0, start_frame: 0, duration_frames: 60 }
  const look = { element: 'card', frame: 1, box: [80, 440, 300, 60], picture: 'x', picture_box: [80, 440, 300, 60], others: [], texts: ['出發'], letters: { texts: ['出發'], type: {}, font: 'A', size: 100, weight: 700, colour: '#fff', fonts: ['A'], weights: {} } }
  const page = (held, kept) => {
    const h = harness(t, { values: new Map(Object.entries(kept ?? {})), api: { async lookAtElement() { return look } } })
    const props = { visible: true, projectId: 'project', runId: 'run', csrf: 'token', video: null, disabled: held, held, onChanged() {}, onDirty() {}, async onRefresh() {}, data: { ...data, revision: { revision_id: 'new', timeline }, in_the_picture: [card] } }
    const render = () => h.render(() => h.load('ReviewNotes').ReviewNotes(props))
    return { h, render, panel: () => find(render(), (node) => typeof node.props?.onApply === 'function' && node.props.moves) }
  }
  const first = page(true)
  find(first.render(), (node) => typeof node.props?.onSelectElement === 'function').props.onSelectElement('card')
  await new Promise(setImmediate)
  assert.deepEqual([first.panel().props.disabled, first.panel().props.held], [false, true])
  first.panel().props.onStyle({ type: {}, words: { 出發: '我的字' } })
  first.render(); await first.h.flushEffects()
  const [[key, kept]] = [...first.h.values].filter(([name]) => name.startsWith('clipen:moves:'))
  const second = page(false, { [key]: kept })
  second.render(); await second.h.flushEffects(); await new Promise(setImmediate)
  assert.deepEqual(second.panel().props.moves.card.style.words, { 出發: '我的字' })
  assert.equal(second.panel().props.held, false)
  second.panel().props.onCancel()
  second.render(); await second.h.flushEffects()
  assert.equal(second.h.values.has(key), false)
})

test('what could not be put in, because an AI made a version in between, is there again on that version', async (t) => {
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { location: { search: '' }, setInterval: () => 0, clearInterval() {}, setTimeout: () => 0, clearTimeout() {}, addEventListener() {}, removeEventListener() {} } })
  t.after(() => { if (previousWindow) Object.defineProperty(globalThis, 'window', previousWindow); else delete globalThis.window })
  const saying = (text) => ({ id: 'card', name: 'card', kind: 'words', text, texts: [text], at: 0, start_frame: 0, duration_frames: 60 })
  const look = (text) => ({ element: 'card', frame: 1, box: [80, 440, 300, 60], picture: 'x', picture_box: [80, 440, 300, 60], others: [], texts: [text], letters: { texts: [text], type: {}, font: 'A', size: 100, weight: 700, colour: '#fff', fonts: ['A'], weights: {} } })
  let refuse, says = '出發'
  const h = harness(t, { api: { async lookAtElement() { return look(says) }, editByHand: () => new Promise((_, no) => { refuse = () => no(new Error('影片已更新')) }) } })
  const at = (id) => ({ ...data, revision: { revision_id: id, timeline }, in_the_picture: [saying(says)] })
  const props = { visible: true, projectId: 'project', runId: 'run', csrf: 'token', video: null, disabled: false, onChanged() {}, onDirty() {}, async onRefresh() {}, data: at('new') }
  const render = async () => { const tree = h.render(() => h.load('ReviewNotes').ReviewNotes(props)); await h.flushEffects(); return tree }
  const isPanel = (node) => typeof node.props?.onApply === 'function' && node.props.moves
  find(await render(), (node) => typeof node.props?.onSelectElement === 'function').props.onSelectElement('card')
  await new Promise(setImmediate)
  find(await render(), isPanel).props.onStyle({ type: {}, words: { 出發: '我的字' } })
  find(await render(), isPanel).props.onApply()
  says = '上路'; props.data = at('theirs')
  await render(); await render(); refuse(); await new Promise(setImmediate)
  await render(); await new Promise(setImmediate)
  const tree = await render(), bin = find(tree, (node) => typeof node.props?.onSelectElement === 'function')
  bin.props.onSelectElement('card'); await new Promise(setImmediate); await render()
  assert.deepEqual(find(await render(), isPanel).props.moves.card.style.words, { 上路: '我的字' })
})

test('a component they had dragged, and an AI put elsewhere meanwhile, is in the film where they dragged it; theirs again is all of it', async (t) => {
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { location: { search: '' }, setInterval: () => 0, clearInterval() {}, setTimeout: (go) => { go(); return 0 }, clearTimeout() {}, addEventListener() {}, removeEventListener() {} } })
  t.after(() => { if (previousWindow) Object.defineProperty(globalThis, 'window', previousWindow); else delete globalThis.window })
  let box = [112, 720, 300, 150], asked = []
  const look = (type = {}, style) => ({ element: 'card', frame: 1, box: style?.type.size ? [box[0] - 50, box[1] - 20, box[2] + 100, box[3] + 40] : box, picture: 'x', picture_box: box, others: [], type, texts: ['出發'], letters: { texts: ['出發'], type, font: 'A', size: 100, weight: 700, colour: '#fff', fonts: ['A'], weights: {} } })
  const h = harness(t, { api: { async lookAtElement(...args) { return look({}, args[6]) }, async editByHand(...args) { asked.push(args[4][0]); return { state: 'failed', done: 0, of: 0, error: 'x', revision_id: null } } } })
  const at = (id) => ({ ...data, revision: { revision_id: id, timeline }, in_the_picture: [{ id: 'card', name: 'card', kind: 'words', text: '出發', texts: ['出發'], at: 0, start_frame: 0, duration_frames: 60 }] })
  const props = { visible: true, projectId: 'project', runId: 'run', csrf: 'token', video: null, disabled: false, onChanged() {}, onDirty() {}, async onRefresh() {}, data: at('new') }
  const render = async () => { const tree = h.render(() => h.load('ReviewNotes').ReviewNotes(props)); await h.flushEffects(); await new Promise(setImmediate); return tree }
  const panel = (tree) => find(tree, (node) => typeof node.props?.onApply === 'function' && node.props.moves).props
  const stands = ({ look, moves }) => [look.box[0] + (moves.card?.by[0] ?? 0), look.box[1] + (moves.card?.by[1] ?? 0)]
  find(await render(), (node) => typeof node.props?.onSelectElement === 'function').props.onSelectElement('card')
  await render(); panel(await render()).onMove(275, 611)
  await render(); assert.deepEqual(stands(panel(await render())), [275, 611])
  box = [111, 1187, 220, 110]; props.held = true; props.data = at('theirs')
  h.render(() => h.load('ReviewNotes').ReviewNotes(props))
  // It cannot be put in while it is not known yet where it goes.
  const between = panel(h.render(() => h.load('ReviewNotes').ReviewNotes(props))); assert.deepEqual([between.look, between.held], [null, true])
  await h.flushEffects(); await render(); await render(); props.held = false
  const now = panel(await render()); assert.deepEqual([stands(now), now.held], [[275, 611], false])
  now.onApply(); await render()
  assert.deepEqual([asked[0].from[0] + asked[0].by[0], asked[0].from[1] + asked[0].by[1]], [275, 611])
  // What was theirs of the film itself: its size and its place at once.
  panel(await render()).onCancel(); await render()
  props.putBack = { shot: null, name: 'card', back: { type: { size: 2 }, place: [40, 60] }, nonce: 1 }
  await render(); await render()
  const back = panel(await render()); assert.deepEqual([stands(back), back.moves.card.style.type], [[40, 60], { size: 2 }])
})

test('what is done by hand on the timeline stands there at once, one step after the other, and the film is read again once it is made', async (t) => {
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { location: { search: '' }, setInterval: () => 0, clearInterval() {}, setTimeout: () => 0, clearTimeout() {}, addEventListener() {}, removeEventListener() {} } })
  t.after(() => { if (previousWindow) Object.defineProperty(globalThis, 'window', previousWindow); else delete globalThis.window })
  const clip = (id, start) => ({ item_id: id, start_frame: start, duration_frames: 60, effects: [] })
  const film = { ...timeline, duration_frames: 120, tracks: [{ track_id: 'v1', kind: 'video', items: [clip('1', 0), clip('2', 60)] }] }
  const card = { id: 'card', name: 'card', kind: 'graphic', at: 9, shot: 'a', start_frame: 0, duration_frames: 60, can: ['gone', 'when', 'place'] }
  const asked = [], ahead = { elements: [{ ...card, start_frame: 10, duration_frames: 50 }], duration_frames: 120, shots: [{ name: 'b', start_frame: 0, duration_frames: 60 }, { name: 'a', start_frame: 60, duration_frames: 60 }] }
  const h = harness(t, { api: { async editByHand(...args) { asked.push(args[4]); return { state: 'running', ahead } }, elementsMoving: () => new Promise(() => {}) } })
  const props = { visible: true, projectId: 'project', runId: 'run', csrf: 'token', video: null, disabled: false, onChanged() {}, onDirty() {}, async onRefresh() {}, data: { ...data, revision: { revision_id: 'new', timeline: film }, in_the_picture: [card], shots: { 1: { made: true, name: 'a', earlier: 0, later: 0, source_start_seconds: 0 }, 2: { made: true, name: 'b', earlier: 0, later: 0, source_start_seconds: 0 } } } }
  const bin = () => find(h.render(() => h.load('ReviewNotes').ReviewNotes(props)), (node) => typeof node.props?.onSeek === 'function' && 'elements' in node.props).props
  assert.equal(bin().making, false)
  await bin().onWhen('card', 10, 50)
  assert.deepEqual([bin().elements[0].start_frame, bin().making, bin().timeline.tracks[0].items.map((one) => one.item_id)], [10, true, ['2', '1']])
  await bin().onOrder(['2', '1']); bin().onGone('card'); await new Promise(setImmediate); bin().onGone('2', undefined); await new Promise(setImmediate)
  assert.deepEqual(asked, [[{ id: 'card', start_frame: 10, duration_frames: 50 }], [{ order: ['b', 'a'] }], [{ id: 'card', gone: true }], [{ shot: 'b', gone: true }]])
  // While an AI is at it nothing is taken out, and what is put elsewhere waits.
  props.held = true; props.disabled = true
  bin().onGone('card'); await bin().onWhen('card', 20, 30); await new Promise(setImmediate)
  assert.equal(asked.length, 4)
  assert.deepEqual([bin().onOrder, bin().onSound, bin().elements[0].start_frame], [undefined, undefined, 20])
})

test('a film made the earlier way loses a caption the same way, and its shots stay', async (t) => {
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { location: { search: '' }, setInterval: () => 0, clearInterval() {}, setTimeout: () => 0, clearTimeout() {}, addEventListener() {}, removeEventListener() {} } })
  t.after(() => { if (previousWindow) Object.defineProperty(globalThis, 'window', previousWindow); else delete globalThis.window })
  const film = { ...timeline, duration_frames: 60, tracks: [{ track_id: 'v1', kind: 'video', items: [{ item_id: 's', start_frame: 0, duration_frames: 60, effects: [] }] }, { track_id: 'agent-subtitles', kind: 'title', items: [{ item_id: 'c', text: '你好', start_frame: 0, duration_frames: 30 }] }] }
  const h = harness(t), gone = []
  const props = { visible: true, projectId: 'project', runId: 'run', csrf: 'token', video: null, disabled: false, onChanged() {}, onDirty() {}, async onRemoveCaption(id) { gone.push(id); return true }, data: { ...data, captions: { c: { delivery: 'dialogue', emphasis: [] } }, revision: { revision_id: 'new', timeline: film } } }
  const bin = () => find(h.render(() => h.load('ReviewNotes').ReviewNotes(props)), (node) => typeof node.props?.onSeek === 'function' && 'elements' in node.props).props
  bin().onGone('s'); assert.deepEqual(gone, [])
  bin().onSelectCaption('c'); bin().onGone('c'); await new Promise(setImmediate)
  assert.deepEqual([gone, bin().selected, bin().onOrder], [['c'], null, undefined])
})
