import assert from 'node:assert/strict'
import test from 'node:test'
import { createSourceLoader } from './sourceLoader.mjs'

const { readRequest } = createSourceLoader()('requestReading')
const seconds = (text) => readRequest(text).length?.fill ?? null
const shape = (text) => readRequest(text).shape?.fill ?? null
const flag = (name) => (text) => readRequest(text)[name]?.wanted ?? null

function table(read, rows) {
  const wrong = rows.map(([text, expected]) => [text, expected, read(text)]).filter(([, expected, got]) => expected !== got)
  assert.deepEqual(wrong.map(([text, expected, got]) => `${text} → ${got}, not ${expected}`), [])
}

test('a length written for the whole film is read, in Chinese', () => table(seconds, [
  ['剪一支 10 分鐘的旅遊精華。', 600],
  ['10 分鐘', 600],
  ['十分鐘', 600],
  ['剪成十分鐘', 600],
  ['剪成 1 分半', 90],
  ['一分半鐘的短片', 90],
  ['1 分 30 秒', 90],
  ['片長 90 秒', 90],
  ['片長：２分鐘', 120],
  ['片長1:30', 90],
  ['影片長度約 3 分鐘', 180],
  ['影片要 3 分鐘左右', 180],
  ['總長控制在兩分鐘', 120],
  ['全片大約 45 秒', 45],
  ['半分鐘的短片', 30],
  ['1.5 分鐘的影片', 90],
  ['三十秒的預告', 30],
  ['二十五秒的短片', 25],
  ['日系旅遊 vlog，10 分鐘，直式', 600],
  ['10分鐘直式vlog', 600],
  ['旅遊 vlog 10 分鐘', 600],
  ['直式 10 分鐘 不要字幕', 600],
  ['幫我剪 3 分鐘', 180],
  ['幫我剪一支三分鐘的京都旅行影片，節奏輕快', 180],
  ['想要一支 60 秒的直式短片', 60],
  ['把 10 分鐘的素材剪成 1 分鐘', 60],
  ['把這次旅行的畫面剪成 1 分鐘的短片', 60],
  ['把這些鏡頭剪成 30 秒', null], // "這些" alone is too close to "each of these"
  ['從 10 分鐘剪到 3 分鐘', 180],
  ['剪成 60 秒，開頭 3 秒要抓住人', 60],
  ['片長 3 分鐘，每顆鏡頭 2 秒左右', 180],
  ['最後剪成 2 分鐘', 120],
  ['剪一支跟著音樂走的 30 秒短片', 30],
  ['剪成3分钟的视频', 180],
  ['时长 2 分钟', 120],
  ['1. 片長 10 分鐘\n2. 直式', 600],
  ['剪成 2-3 分鐘', 150],
  ['兩三分鐘的影片', 150],
  ['30 秒到 1 分鐘的短片', 45],
  ['我想要一支大概 3 分鐘的家庭旅行影片，給爸媽看', 180],
  ['請剪成一支 15 秒的廣告', 15],
  ['做一支十五分鐘的紀錄片', 900],
  ['3 分鐘內講完，剪成 2 分鐘', 120],
  ['影片總長度控制在 90 秒以內，剪成 80 秒', 80],
  ['沖繩五天四夜的旅遊影片，5 分鐘', 300],
  ['剪輯一個 45 秒左右的產品介紹影片', 45],
  ['片長五分鐘。節奏前面慢、後面快。', 300],
  ['100 秒的短片', 100],
  ['8 分鐘左右就可以了', 480],
  ['成品 8 分鐘', 480],
  ['時間 5 分鐘', 300],
  ['把訪談剪成 3 分鐘的影片', 180],
]))

test('a length written for the whole film is read, in English', () => table(seconds, [
  ['A 10-minute travel vlog', 600],
  ['Make a 10 minute video of our trip.', 600],
  ['make it 90 seconds', 90],
  ['Cut this down to 2 minutes', 120],
  ['cut the 10-minute interview down to 2 minutes', 120],
  ['Turn the footage into a 60-second reel', 60],
  ['length: 3 min', 180],
  ['The video should be about 5 minutes long', 300],
  ['a minute and a half', 90],
  ['one and a half minutes', 90],
  ['1 min 30 sec', 90],
  ['Runtime 2:30', 150],
  ['ten-minute film with a calm mood', 600],
  ['keep it to 90s', 90],
  ['a 30s reel', 30],
  ["I'd like a video that's about 2 minutes long, vertical for TikTok", 120],
]))

test('a length of one part, of the footage, or of something else is left to the AI', () => table(seconds, [
  ['開頭 3 秒要抓住人', null],
  ['開頭 15 秒先放精華', null],
  ['開頭先放最好看的，控制在 15 秒', null],
  ['前 10 秒要快', null],
  ['每顆鏡頭 2 秒', null],
  ['每顆鏡頭控制在 12 秒', null],
  ['每段 30 秒', null],
  ['鏡頭不要超過 15 秒', null],
  ['素材有 10 分鐘', null],
  ['素材大概 10 分鐘', null],
  ['素材總長 30 分鐘', null],
  ['我拍了 10 分鐘的影片', null],
  ['這支 10 分鐘的影片節奏太慢', null],
  ['把 10 分鐘的影片剪短', null],
  ['10 分鐘的素材', null],
  ['10 分鐘的訪談要保留', null],
  ['影片 10 秒後出現標題', null],
  ['影片第 20 秒放標題', null],
  ['第 30 秒放高潮', null],
  ['結尾停 10 秒', null],
  ['片尾留 15 秒', null],
  ['片頭做 10 秒', null],
  ['配樂從 30 秒開始', null],
  ['用歌曲 1:30 的地方', null],
  ['走路 10 分鐘就到', null],
  ['車程 20 分鐘，路上很美', null],
  ['我們在那裡等了 20 分鐘', null],
  ['主角走了 10 分鐘才到山頂', null],
  ['下午 3 點 20 分出發', null],
  ['滿分 10 分', null],
  ['上次剪成 10 分鐘太長了', null],
  ['不要剪成 10 分鐘', null],
  ['剪掉 3 分鐘', null],
  ['10 分鐘太長', null],
  ['15 秒換一次場景', null],
  ['慢動作 10 秒', null],
  ['標題停 10 秒', null],
  ['剪兩個版本，30 秒和 60 秒', null],
  ['一支 30 秒、一支 60 秒', null],
  ['剪成 5 秒', null],
  ['the first 10 seconds should hook people', null],
  ['Each shot 12 seconds', null],
  ['keep each clip under 15 seconds', null],
  ['I have 10 minutes of footage', null],
  ['the 10-minute video I uploaded', null],
  ['a 30-second intro', null],
  ['make a 15 second opening', null],
  ['show the title after 20 seconds', null],
  ['90s style music', null],
  ['a 90s video look', null],
  ['we walked for 20 minutes', null],
  ['a 15-second montage at the start', null],
  ['not a 10 minute video', null],
  ['倒數 10 秒', null],
  ['高鐵 90 分鐘到台南', null],
  ['煮 10 分鐘，再放涼', null],
  ['影片裡有 20 秒是黑的', null],
  ['音樂剪成 30 秒', null],
  ['把開頭剪成 15 秒', null],
  ['訪談剪到 30 秒', null],
  ['保留 30 秒的對話', null],
  ['留 20 秒給結尾', null],
  ['重複 3 次，每次 10 秒', null],
  ['從第 1 分鐘到第 3 分鐘不要用', null],
  ['1 分 20 秒的地方有雜音', null],
  ['片中 30 秒左右加一張照片', null],
  ['30 秒左右放標題', null],
  ['Trim the intro to 15 seconds', null],
  ['fade the music over 10 seconds', null],
  ['hold the last shot for 10 seconds', null],
  ['cook for 20 minutes', null],
  ['a 20 minute walk to the beach', null],
  ['cut 30 seconds from the middle', null],
  ['cut out 2 minutes', null],
]))

test('vague words change nothing', () => {
  for (const text of ['不要太長', '短一點', '節奏快一點', '長一點也可以', 'keep it short', 'not too long', '', '   ', '剪得好看一點', '看內容決定長度']) assert.deepEqual(readRequest(text), {}, text)
})

test('a limit fills nothing in but says which lengths agree with it', () => {
  for (const [text, low, high] of [['不要超過 1 分鐘', 10, 60], ['一分鐘以內', 10, 60], ['片長最多 3 分鐘', 10, 180], ['影片至少 2 分鐘', 120, 1200], ['under 2 minutes', 10, 120], ['Keep it under 90 seconds', 10, 90]]) {
    const read = readRequest(text).length
    assert.deepEqual([read?.fill, read?.low, read?.high], [null, low, high], text)
  }
  assert.equal(readRequest('片長 50 秒，不要超過 1 分鐘').length.fill, 50)
  assert.equal(readRequest('片長 2 分鐘，不要超過 1 分鐘').length, undefined)
})

test('"about" and a span agree with the lengths near them, and the longest film is the limit', () => {
  assert.deepEqual((({ low, high }) => [low, high])(readRequest('大約 60 秒的短片').length), [54, 66])
  assert.deepEqual((({ low, high }) => [low, high])(readRequest('2 到 3 分鐘的影片').length), [120, 180])
  const long = readRequest('剪成 30 分鐘的影片').length
  assert.deepEqual([long.fill, long.capped, long.words], [1200, true, '30 分鐘'])
  assert.equal(readRequest('剪成 1 小時').length.capped, true)
})

test('the words shown are the ones the person typed', () => {
  assert.equal(readRequest('剪一支 10 分鐘的旅遊精華。').length.words, '10 分鐘')
  assert.equal(readRequest('片長：２分鐘').length.words, '２分鐘')
  assert.equal(readRequest('不要超過 1 分鐘').length.words, '不要超過 1 分鐘')
  assert.equal(readRequest('Make it VERTICAL').shape.words, 'VERTICAL')
  assert.equal(readRequest('日系感，不要放字。').captions.words, '不要放字')
})

test('the film\'s shape is read', () => table(shape, [
  ['直式', '9:16'],
  ['剪成直式', '9:16'],
  ['直式短片', '9:16'],
  ['我要直式的', '9:16'],
  ['30 秒直式 Reels', '9:16'],
  ['做一支直式的旅遊影片', '9:16'],
  ['9:16', '9:16'],
  ['比例 9：16', '9:16'],
  ['9比16', '9:16'],
  ['橫式', '16:9'],
  ['畫面用橫式', '16:9'],
  ['剪一支 16:9 的影片', '16:9'],
  ['横屏视频', '16:9'],
  ['竖屏', '9:16'],
  ['方形影片', '1:1'],
  ['比例 1:1', '1:1'],
  ['直式 4:5', '4:5'],
  ['畫面比例 4:5', '4:5'],
  ['把橫式素材剪成直式', '9:16'],
  ['素材是橫的，剪成直式', '9:16'],
  ['剪成 Reels', '9:16'],
  ['要發 IG Reels', '9:16'],
  ['剪一支 30 秒的 Shorts', '9:16'],
  ['vertical', '9:16'],
  ['a vertical 30 second video', '9:16'],
  ['Make it vertical', '9:16'],
  ['A 10-minute landscape film', '16:9'],
  ['in landscape', '16:9'],
  ['square video for the feed', '1:1'],
  ['make a TikTok', '9:16'],
  ['for Instagram Reels', '9:16'],
]))

test('a shape of the footage, of text or of a movement is not the film\'s', () => table(shape, [
  ['素材是直式的', null],
  ['直式素材很多', null],
  ['有些直式鏡頭要放大', null],
  ['直式照片也用', null],
  ['標題用直式排', null],
  ['直式字幕', null],
  ['橫向移動的鏡頭', null],
  ['用直式拍的', null],
  ['不要直式', null],
  ['不要剪成直式', null],
  ['直式和橫式各一支', null],
  ['早上 9:16 出發', null],
  ['比數 4:5', null],
  ['像 Reels 那種節奏', null],
  ['Reels 風格', null],
  ['發 YouTube 和 Reels', null],
  ['開頭放一張方形照片', null],
  ['beautiful landscape shots', null],
  ['the landscape is stunning', null],
  ['vertical shots are fine', null],
  ['Times Square at night', null],
  ['a portrait of my dad', null],
  ['the train at 9:16', null],
  ['a highlight reel', null],
  ['a 30 second highlight reel', null],
  ['直的街道', null],
  ['直式的招牌', null],
  ['方形的盒子', null],
  ['橫式構圖的照片', null],
  ['把直式影片放中間', null],
  ['抖音風', null],
  ['風景橫向展開', null],
  ['a square box on the table', null],
  ['cut on vertical movement', null],
  ['footage is vertical', null],
  ['horizontal wipe', null],
  ['like a TikTok', null],
]))

test('captions asked for or turned down', () => table(flag('captions'), [
  ['不要字幕', false],
  ['不要放字', false],
  ['不要放字。', false],
  ['不要加字幕', false],
  ['字幕不要', false],
  ['無字幕', false],
  ['不用上字幕', false],
  ['不要任何文字', false],
  ['不要字幕和配樂', false],
  ['不要字幕、配樂', false],
  ['直式 不要字幕 10 分鐘', false],
  ['直式不要字幕不要配樂', false],
  ['不要片頭，不要字幕', false],
  ['畫面上不要有任何文字', false],
  ['no text on screen', false],
  ['剪一支沒有字幕的影片', false],
  ['不要配樂但要字幕', true],
  ['加上字幕', true],
  ['要中英雙語字幕', true],
  ['加字幕和配樂', true],
  ['上繁中字幕', true],
  ['no captions', false],
  ['A calm vlog with no subtitles.', false],
  ['without captions or music', false],
  ["don't add any text", false],
  ['add captions', true],
  ['with English subtitles', true],
]))

test('words about how captions look, or only some of them, say nothing', () => table(flag('captions'), [
  ['不要字幕太大', null],
  ['字幕不要太多', null],
  ['字幕不要擋到臉', null],
  ['不要英文字幕', null],
  ['素材裡的字幕不要', null],
  ['開頭不要字幕', null],
  ['開頭先放風景，不要字幕', null],
  ['有人說話的時候，加字幕', null],
  ['不要字幕，除了地名', null],
  ['重點的地方放字', null],
  ['不要標題', null],
  ['字幕清楚一點', null],
  ['文字從畫面長出來', null],
  ['不要字幕。加上字幕', null],
  ['no captions on the intro', null],
  ['no big captions', null],
  ['small captions', null],
  ['不要遮到字幕', null],
  ['字要少', null],
  ['字不要太多', null],
  ['不要字幕條', null],
  ['加上字幕條的動畫', null],
  ['最好不要只有字幕', null],
  ['有字幕的地方慢一點', null],
  ['沒有字幕的素材', null],
  ['the captions should be yellow', null],
]))

test('music turned down or asked for', () => table(flag('music'), [
  ['不要配樂', false],
  ['不要音樂', false],
  ['不要背景音樂', false],
  ['不要放音樂', false],
  ['配樂不要', false],
  ['無配樂', false],
  ['只留現場聲', false],
  ['只要原音', false],
  ['不要字幕跟配樂', false],
  ['不要字幕不要配樂', false],
  ['字幕和配樂都不要', false],
  ['不要配樂，保留大家聊天的聲音', false],
  ['加上輕快的配樂', true],
  ['no music', false],
  ['No background music, please', false],
  ['a film without music', false],
  ['only natural sound', false],
  ['with upbeat music', true],
  ['開頭不要配樂', null],
  ['說話的時候，不要配樂', null],
  ['不要配樂太大聲', null],
  ['不要配樂蓋過人聲', null],
  ['配樂不要太吵', null],
  ['配樂可以換不只一首，跟著段落走', null],
  ['不要音效', null],
  ['保留有意思的現場聲和對話', null],
  ['no music during the interview', null],
  ['no loud music', null],
  ['不要用流行音樂', null],
  ['不要歌詞', null],
  ['不要有人聲的配樂', null],
  ['音樂停下來的時候不要配樂', null],
  ['配樂不要換', null],
  ['沒有音樂的地方留白', null],
  ['cut on the music', null],
]))

test('a whole request is read for everything it says, and only that', () => {
  const read = readRequest('剪一支 10 分鐘的旅遊精華。\n照時間或地點分成幾個段落，每段有自己的重點和節奏，有快有慢。\n鏡頭長短看內容決定，好看的畫面可以留久一點，不要為了湊時間重複用同一個畫面。\n保留有意思的現場聲和對話，配樂可以換不只一首，跟著段落走。\n強的後製放在段落轉換和幾個高潮就好，其他地方乾淨地接。\n以毛片為主，不要另外畫圖案。結尾停在一個完整的畫面。')
  assert.equal(read.length.fill, 600)
  assert.deepEqual(Object.keys(read), ['length'])
  const all = readRequest('10 分鐘、直式、不要字幕、不要配樂')
  assert.deepEqual([all.length.fill, all.shape.fill, all.captions.wanted, all.music.wanted], [600, '9:16', false, false])
})

test('a template\'s own request is not the person\'s, but what they add to it is', () => {
  const given = '用素材剪出一支旅遊 vlog：保留路上最值得看的對話和發現，加上字幕和配樂。'
  assert.deepEqual(readRequest(given, [given]), {})
  const more = readRequest(`${given}不要字幕，3 分鐘`, [given])
  assert.equal(more.captions.wanted, false)
  assert.equal(more.length.fill, 180)
})
