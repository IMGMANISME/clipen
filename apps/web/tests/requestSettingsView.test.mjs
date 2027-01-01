import assert from 'node:assert/strict'
import test from 'node:test'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createSourceLoader } from './sourceLoader.mjs'

const load = createSourceLoader()
const { readRequest } = load('requestReading')
const { settle } = load('requestSettings')
const { RequestSays, SettingQuestions } = load('RequestSettings')
const untouched = { length: { seconds: '', custom: false, by: 'default' }, shape: { value: '16:9', by: 'default' }, captions: null, music: { touched: false, none: false }, kept: {} }
const says = (text, change = {}) => {
  const reading = readRequest(text), settled = settle(reading, { ...untouched, ...change }, [20, 60])
  const words = (element) => renderToStaticMarkup(element).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
  return {
    under: words(React.createElement(RequestSays, { settled, reading, onFollow() {}, disabled: false })),
    asked: words(React.createElement(SettingQuestions, { differences: settled.differences, onAnswer() {}, onBack() {}, disabled: false })),
  }
}

test('nothing is shown under a request that says nothing of the settings', () => {
  assert.equal(says('節奏輕快').under, '')
})

// Each row of the settings says of itself that it was written.
test('what was filled in from the request asks and says nothing more', () => {
  assert.equal(says('10 分鐘的直式影片，不要字幕，不要配樂').under, '')
})

test('a request for more than a film can hold says so', () => {
  assert.match(says('剪成 30 分鐘的影片').under, /最長 20 分鐘，做不到「30 分鐘」/)
})

test('a question names both sides, and each side is an answer', () => {
  const { asked } = says('剪一支 10 分鐘的影片，直式', { length: { seconds: '20', custom: false, by: 'hand' }, shape: { value: '16:9', by: 'hand' } })
  assert.match(asked, /你寫「10 分鐘」，片長設定是 20 秒。用哪個？ 10 分鐘 你寫的 20 秒 設定/)
  assert.match(asked, /你寫「直式」，畫面比例設定是橫式 16:9。用哪個？ 直式 9:16 你寫的 橫式 16:9 設定/)
  const auto = says('10 分鐘的影片', { length: { seconds: '', custom: false, by: 'hand' } }).asked
  assert.match(auto, /片長設定是自動。用哪個？ 10 分鐘 你寫的 自動 設定/)
})
