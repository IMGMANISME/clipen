// A component of which nothing is to be seen: the film stays before the person, and the AI can be asked to draw it.
import assert from 'node:assert/strict'
import test from 'node:test'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createSourceLoader } from './sourceLoader.mjs'

const { ElementPanel, ElementStage } = createSourceLoader()('ElementEditor')
const none = () => {}
const look = (more) => ({ element: 'e', frame: 0, box: null, fills: false, others: [], without: 'data:film', ...more })
const panel = (more) => renderToStaticMarkup(React.createElement(ElementPanel, { elements: [{ id: 'e', kind: 'graphic', name: '紙飛機', start_frame: 0, duration_frames: 30, at: 1 }], open: 'e', look: null, part: 0, canvas: { width: 9, height: 16 }, moves: {}, moving: null, drawing: false, disabled: false, unread: false,
  onPart: none, onAsk: none, onMove: none, onStyle: none, onPick: none, onDrop: none, onApply: none, onCancel: none, onClose: none, onStop: none, ...more }))

test('what could not be drawn is said over the film, which stays', () => {
  for (const [why, said] of [['broken', '沒畫出來'], ['nothing', '沒畫出來'], ['outside', '在畫面外']]) {
    const html = renderToStaticMarkup(React.createElement(ElementStage, { look: look({ why }), part: 0, error: '', canvas: { width: 9, height: 16 }, moves: {}, onMove: none, onPart: none, disabled: false }))
    assert.match(html, /src="data:film"/)
    assert.ok(html.includes(said))
  }
})

test('there is a way to have it drawn instead of an Apply that does nothing', () => {
  assert.ok(panel({ look: look({ why: 'nothing' }) }).includes('請 AI 重畫') && !panel({ look: look({ why: 'nothing' }) }).includes('套用'))
  assert.ok(panel({ look: look({ why: 'outside' }) }).includes('請 AI 移回來'))
  assert.ok(panel({ unread: true }).includes('請 AI 重畫'))
  // Others that were moved are still put into the film from here, and one that is there is set by hand as before.
  assert.ok(panel({ look: look({ why: 'nothing' }), moves: { f: { by: [1, 1], from: [0, 0] } } }).includes('套用'))
  const there = panel({ look: look({ box: [1, 1, 2, 2] }) })
  assert.ok(there.includes('套用') && !there.includes('請 AI'))
})

test('all that were not drawn can be asked for in one go, and not while an AI is at work', () => {
  const lost = { look: look({ why: 'nothing' }), onAskAll: none, lost: 3 }
  assert.match(panel(lost), /<button[^>]*>全部重畫 3<\/button>/)
  assert.match(panel({ ...lost, held: true }), /<button[^>]*disabled=""[^>]*>全部重畫 3<\/button>/)
  // One that is there to be seen has nothing to do with it, and neither has the only one that is not.
  assert.ok(!panel({ ...lost, look: look({ box: [1, 1, 2, 2] }) }).includes('全部重畫') && !panel({ look: look({ why: 'nothing' }) }).includes('全部重畫'))
})

test('where it stands comes before its buttons, whose order never changes, and the picture has no figures in its corner', () => {
  const there = { look: look({ box: [100, 200, 20, 20] }) }
  const foot = (html) => html.slice(html.indexOf('rv-element-foot'))
  for (const html of [panel(there), panel({ ...there, moves: { e: { by: [40, 0], from: [100, 200] } } })]) assert.ok(html.indexOf('>X<') >= 0 && html.indexOf('>X<') < html.indexOf('>Y<') && html.indexOf('>Y<') < html.indexOf('套用'))
  assert.ok(foot(panel({ ...there, moves: { e: { by: [40, 0], from: [100, 200] } } })).indexOf('套用') < foot(panel({ ...there, moves: { e: { by: [40, 0], from: [100, 200] } } })).indexOf('取消'))
  assert.doesNotMatch(renderToStaticMarkup(React.createElement(ElementStage, { look: there.look, part: 0, error: '', canvas: { width: 9, height: 16 }, moves: {}, onMove: none, onPart: none, disabled: false })), />0, ?0</)
})
