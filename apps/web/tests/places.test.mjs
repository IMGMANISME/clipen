import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { placeName } = createSourceLoader()('places')

test('a place is named without the way there, which holds the name of an account', () => {
  const said = {
    '/Users/someone/Movies/九月日本': 'Movies / 九月日本',
    '/Users/someone/Desktop': 'Desktop',
    '~/Movies/九月日本': 'Movies / 九月日本',
    'C:\\Users\\some one\\Videos\\Clipen App': 'Videos / Clipen App',
    '/home/someone/毛片': '毛片',
    '/media/someone/SSD': 'SSD',
  }
  for (const [path, name] of Object.entries(said)) assert.equal(placeName(path), name)
  assert.equal(placeName('/Users/someone/Movies/九月日本/Clipen 匯出/京都.mp4', 3), '九月日本 / Clipen 匯出 / 京都.mp4')
  for (const home of ['/Users/someone', '/Users/someone/', 'C:\\Users\\someone', '~', '/home/someone']) assert.doesNotMatch(placeName(home), /someone|~/)
})

test('another disk is named, for the person has to find it', () => {
  assert.equal(placeName('/Volumes/SSD/素材/九月日本'), 'SSD / 素材 / 九月日本')
  assert.equal(placeName('/Volumes/SSD/2026/素材/九月日本'), 'SSD / … / 素材 / 九月日本')
  assert.equal(placeName('/Volumes/SSD/素材'), 'SSD / 素材')
  assert.equal(placeName('/Volumes/SSD'), 'SSD')
  assert.equal(placeName('D:\\a\\b\\c\\d'), 'D: / … / c / d')
  assert.equal(placeName('/Volumes/SSD/2026/素材/九月日本', 2, false), '素材 / 九月日本')
  assert.equal(placeName('/Users/Shared/毛片'), 'Shared / 毛片')
})
