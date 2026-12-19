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
  Object.defineProperty(globalThis, 'document', { configurable: true, value: { documentElement: { classList: {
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
    useRef(initial) { const index = cursor++; return slots[index] ??= { current: initial } },
    useEffect(effect, deps) {
      const index = cursor++
      const prev = slots[index]
      const changed = !prev || !deps || !prev.deps || deps.length !== prev.deps.length || deps.some((value, i) => !Object.is(value, prev.deps[i]))
      if (changed) {
        slots[index] = { deps }
        effects.push(effect)
      }
    },
    useId() { cursor++; return 'review' },
    useSyncExternalStore(_subscribe, read) { return read() },
  }
  const load = createSourceLoader({ react, './api': api, './providerContext': {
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
  const edit = find(tree, (node) => node.type === 'button' && node.props.children === '修改')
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
  const edit = find(render(), (node) => node.type === 'button' && node.props.children === '修改')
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
  const stage = studio().props.stage
  assert.equal(find(stage, (node) => node.type === 'video').props.src, '/preview/one')
  find(stage, (node) => node.type === 'button' && node.props.children === '回到這一版').props.onClick()
  // Going back first says what will happen; nothing changes until it is confirmed.
  assert.deepEqual(restored, [])
  const dialog = () => find(render(), (node) => node.props?.label === '回到較早的樣子')
  find(dialog(), (node) => node.type === 'button' && node.props.children === '取消').props.onClick()
  assert.deepEqual(restored, [])
  find(studio().props.stage, (node) => node.type === 'button' && node.props.children === '回到現在').props.onClick()
  assert.equal(studio().props.stage, undefined)
  assert.deepEqual(restored, [])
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
