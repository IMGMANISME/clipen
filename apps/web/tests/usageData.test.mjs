import assert from 'node:assert/strict'
import test from 'node:test'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createSourceLoader } from './sourceLoader.mjs'
import { readFileSync } from 'node:fs'

const load = createSourceLoader({ './usageData.css': {} })
const { UsageNotice, UsageDataDialog } = load('UsageData')
const place = { name: 'Example', through: 'Middle', where: { zh: '德國', en: 'Germany' }, keeps: { zh: '最多留一年', en: 'for a year at most' }, contact: '' }
const state = (change = {}) => ({ available: true, here: true, told: false, on: true, ask_first: false, code: null, destination: place, can_forget: false, forgetting: false, forgot: null, waiting: [], sent: [], ...change })
const html = (Part, value) => renderToStaticMarkup(React.createElement(Part, { csrf: '', state: value, onState() {}, onClose() {} }))
const words = (markup) => markup.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()

test('the page is shown until it is answered, and never where there is nowhere to send anything', () => {
  assert.match(words(html(UsageNotice, state())), /Clipen 會收集使用資料/)
  assert.equal(html(UsageNotice, state({ told: true })), '')
  assert.equal(html(UsageNotice, null), '')
})

test('it says in three lines what is and is not collected and how to end it, and holds nothing else but the switch and its button', () => {
  const markup = html(UsageNotice, state())
  assert.match(markup, /role="switch"[^>]*aria-checked="true"/)
  assert.equal(words(markup), 'Clipen 會收集使用資料 會收 剪片時間、錯誤這類資料 不收 影片、字幕、你打的字 關掉 設定裡隨時能關、能刪 分享使用資料 分享並繼續')
})

test('where the law wants a yes first it asks, turned off', () => {
  const markup = html(UsageNotice, state({ on: false, ask_first: true }))
  assert.match(markup, /aria-checked="false"/)
  assert.match(words(markup), /要不要分享使用資料？.*Clipen 的開發者收，只用來改進 Clipen.*隱私說明 不分享，繼續/)
})

test('the settings hold the switch, the way to delete and the way to the privacy page', () => {
  assert.equal(words(html(UsageDataDialog, state({ told: true, code: 'abc', sent: ['{}'], can_forget: true }))), '使用資料 分享使用資料 送過的資料 刪除 隱私說明 好')
})

test('where it is not collected the switch cannot be pressed and says why, and what was sent before can still be deleted', () => {
  const elsewhere = state({ here: false, told: true, on: false, can_forget: true }), markup = html(UsageDataDialog, elsewhere)
  assert.match(markup, /<button[^>]*role="switch"[^>]*aria-checked="false"[^>]*disabled/)
  assert.equal(words(markup), '使用資料 分享使用資料 這個地區不收 送過的資料 刪除 隱私說明 好')
  assert.doesNotMatch(/<button[^>]*>刪除</.exec(markup)[0], /disabled/)
  assert.equal(html(UsageNotice, elsewhere), '')
})

test('what was sent can be deleted only once something was, and it says where that stands', () => {
  const button = (change) => /<button[^>]*>刪除</.exec(html(UsageDataDialog, state({ told: true, ...change })))[0]
  assert.match(button({}), /disabled/)
  assert.doesNotMatch(button({ can_forget: true }), /disabled/)
  assert.match(words(html(UsageDataDialog, state({ told: true, forgetting: true }))), /正在刪除/)
  assert.match(words(html(UsageDataDialog, state({ told: true, forgot: '2026-12-30' }))), /2026-12-30 刪掉了/)
})

const file = (name) => readFileSync(new URL(`../../../${name}`, import.meta.url), 'utf8')
const BUILT_IN = JSON.parse(file('src/clipen/usage_destination.json'))
/** usageTold as somebody reads it who has Clipen in English. */
const spoken = (english) => createSourceLoader({ './i18n': { t: (zh, en) => english ? en : zh } })('usageTold')

test('every row of what is collected belongs to a word that is told, or to what 這類 and "etc." cover', () => {
  const long = file('relay/RECORDS.md').split('\n# 使用資料')[0]
  const table = long.slice(long.indexOf('| Collected | What it holds |')).split('\n\n')[0]
  const rows = [...table.matchAll(/^\| \*\*(.+?)\*\* \|/gm)].map((row) => row[1])
  assert.ok(rows.length > 9)
  assert.deepEqual(Object.values(spoken(true).KINDS).flat().sort(), rows.sort())
  // The words are never told as if they were all there is.
  for (const [english, rest] of [[true, /, etc\.$/], [false, /這類資料$/]]) {
    const { told, privacy } = spoken(english)
    for (const lines of [told(), privacy(BUILT_IN).lines]) assert.match(lines[0].said, rest)
  }
})

test('every row of what is told is true to what is written down name by name', () => {
  const [long, zh] = file('relay/RECORDS.md').split('\n# 使用資料'), { told, privacy } = spoken(true)
  const never = long.slice(long.indexOf('**Never collected:**')).split('. ')[0]
  for (const one of [...told(), ...privacy(BUILT_IN).lines]) {
    assert.ok(one.rows || one.never, one.said)
    for (const row of one.rows ?? []) assert.match(long, new RegExp(`^\\| (\\*\\*)?${row}(\\*\\*)? \\|`, 'm'))
    for (const word of one.never ?? []) assert.ok(never.includes(word), word)
  }
  const never_zh = zh.slice(zh.indexOf('**永遠不收：**')).split('。')[0]
  for (const word of ['毛片', '字幕', '你打的要求、注記和回答']) assert.ok(never_zh.includes(word), word)
  assert.match(long, /^\| Collected by \| The maker of Clipen, only to improve Clipen/m)
})

test('every row of the privacy page in the app stands word for word in PRIVACY.md, in both languages', () => {
  for (const [english, from, to] of [[true, '## Usage data', '## What Clipen fetches'], [false, '## 使用資料', '## Clipen 會連到哪裡']]) {
    const page = file('PRIVACY.md').split(`${from}\n`)[1].split(to)[0], { lead, lines } = spoken(english).privacy(BUILT_IN)
    assert.ok(page.includes(lead))
    for (const { name, said } of lines) assert.ok(page.includes(`| ${name} | ${said} |`), said)
  }
})

test('features are told once a day, only while sharing is on, and nothing is kept from before', async () => {
  const told = []
  const { shareFeatures, usedFeature } = createSourceLoader({ './api': { tellFeatures: async (_, seen, used) => { told.push([seen, used]) } } })('features')
  const wait = () => new Promise((done) => { setTimeout(done, 2050) })
  usedFeature('undo'); await wait()
  shareFeatures('token'); usedFeature('history'); usedFeature('history'); await wait()
  usedFeature('history'); shareFeatures(null); usedFeature('note'); shareFeatures('token'); await wait()
  assert.deepEqual(told, [[[], ['history']]])
})
