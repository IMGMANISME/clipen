import test from 'node:test'
import assert from 'node:assert/strict'
import { createSourceLoader } from './sourceLoader.mjs'

const {
  REVIEW_LAYOUT_KEY,
  besideTimeline,
  clampBesideTimelineHeight,
  uprightStageWidth,
  clampComposerHeight,
  clampSplitWidth,
  clampTimelineHeight,
  emptyReviewLayout,
  hasCustomOrientationLayout,
  orientationFor,
  parseReviewLayout,
  readReviewLayout,
  resetOrientationLayout,
  resolveReviewLayout,
  writeReviewLayout,
  heldTimelineHeight,
  timelineFor,
} = createSourceLoader()('reviewLayout')

test('orientationFor classifies portrait/square vs landscape films automatically', () => {
  assert.equal(orientationFor(1080, 1920), 'portrait')
  assert.equal(orientationFor(1080, 1350), 'portrait')
  assert.equal(orientationFor(1080, 1080), 'portrait')
  assert.equal(orientationFor(1920, 1080), 'landscape')
})

test('review layout preferences persist per orientation and tolerate corrupt storage', () => {
  const store = new Map()
  const storage = {
    getItem: (k) => store.get(k) ?? null,
    setItem: (k, v) => store.set(k, v),
    removeItem: (k) => store.delete(k),
  }

  assert.deepEqual(parseReviewLayout('{bad json'), emptyReviewLayout())
  assert.deepEqual(parseReviewLayout('{"landscape":{"panelWidth":-10,"timelineHeight":"nope"}}'), emptyReviewLayout())

  const saved = {
    landscape: { panelWidth: 420, composerHeight: 112, timelineHeight: 240 },
    portrait: { stageWidth: 480, timelineHeight: 260 },
  }
  writeReviewLayout(saved, storage)
  assert.equal(store.has(REVIEW_LAYOUT_KEY), true)
  const loaded = readReviewLayout(storage)
  assert.deepEqual(loaded, saved)
  assert.equal(hasCustomOrientationLayout(loaded, 'landscape'), true)
  assert.equal(hasCustomOrientationLayout(loaded, 'portrait'), true)

  const resetLandscape = resetOrientationLayout(loaded, 'landscape')
  assert.equal(hasCustomOrientationLayout(resetLandscape, 'landscape'), false)
  assert.equal(hasCustomOrientationLayout(resetLandscape, 'portrait'), true)

  const resetAll = resetOrientationLayout(resetLandscape, 'portrait')
  writeReviewLayout(resetAll, storage)
  assert.equal(store.has(REVIEW_LAYOUT_KEY), false)
})

test('saved large-monitor sizes clamp safely when reopened on a 14-inch screen', () => {
  const bigMonitorPrefs = {
    landscape: { panelWidth: 960, composerHeight: 260, timelineHeight: 520 },
    portrait: { stageWidth: 1100, composerHeight: 240, timelineHeight: 480 },
  }

  const landscape14 = resolveReviewLayout(bigMonitorPrefs, 'landscape', { width: 1448, height: 840 })
  assert.ok(landscape14.panelWidth <= clampSplitWidth('landscape', 960, 1448))
  assert.ok(landscape14.panelWidth <= 1448 - 360)
  assert.ok(landscape14.timelineHeight <= clampTimelineHeight(520, 840, landscape14.composerHeight))
  assert.ok(landscape14.composerHeight <= clampComposerHeight(260, 840, landscape14.timelineHeight))

  const portrait14 = resolveReviewLayout(bigMonitorPrefs, 'portrait', { width: 1448, height: 840 })
  assert.ok(portrait14.stageWidth <= clampSplitWidth('portrait', 1100, 1448))
  assert.ok(portrait14.stageWidth <= 1448 - 380)
})

test('saved pane sizes never squeeze the picture below half the studio height', () => {
  for (const height of [600, 840, 1300]) {
    const usable = height - 20
    const timeline = clampTimelineHeight(900, height, 56)
    const composer = clampComposerHeight(520, height, timeline)
    assert.ok(usable - timeline - composer >= Math.round(usable * 0.5) - 1, `picture keeps half at ${height}px`)
  }
})

test('a timeline height dragged by hand is remembered as such, and only with a height', () => {
  const kept = parseReviewLayout('{"portrait":{"timelineHeight":180,"timelineByHand":true}}')
  assert.equal(kept.portrait.timelineHeight, 180)
  assert.equal(kept.portrait.timelineByHand, true)
  const alone = parseReviewLayout('{"portrait":{"timelineByHand":true}}')
  assert.equal(alone.portrait.timelineByHand, undefined)
  const notTrue = parseReviewLayout('{"portrait":{"timelineHeight":180,"timelineByHand":"yes"}}')
  assert.equal(notTrue.portrait.timelineByHand, undefined)
})

test('only a film taller than wide gets the column beside its timeline', () => {
  assert.equal(besideTimeline(1080, 1920), true)
  assert.equal(besideTimeline(1080, 1350), true)
  assert.equal(besideTimeline(1080, 1080), false)
  assert.equal(besideTimeline(1920, 1080), false)
})

test('an upright film stands as wide as its picture at full height, leaving the column beside it room', () => {
  // 14-inch and 13-inch screens: the picture fits exactly, so it shows with no bars.
  for (const [width, height] of [[1392, 720], [1232, 640]]) {
    assert.equal(uprightStageWidth(width, height, 1080, 1920), Math.round(height * 1080 / 1920))
    assert.ok(width - 10 - uprightStageWidth(width, height, 1080, 1920) >= 660, `column beside keeps room at ${width}px`)
  }
  // A tall studio on a narrow screen gives the picture only what the column beside can spare.
  assert.equal(uprightStageWidth(1200, 1400, 1080, 1350), 1200 - 10 - 660)
})

test('beside an upright film the timeline takes what its tracks need while the notes keep a share', () => {
  assert.equal(clampBesideTimelineHeight(260, 720, 96), 260)
  assert.equal(clampBesideTimelineHeight(900, 720, 96), 720 - 96 - 10 - 160)
  assert.equal(clampBesideTimelineHeight(40, 720, 96), 132)
})

test('the timeline gives the status line its room back, so the picture keeps its height', () => {
  const held = { studio: 786, timeline: 134 }
  assert.equal(heldTimelineHeight(held, 828), 176)
  assert.equal(828 - heldTimelineHeight(held, 828), held.studio - held.timeline)
  assert.equal(heldTimelineHeight({ studio: 828, timeline: 176 }, 786), 134)
  assert.equal(heldTimelineHeight({ studio: 828, timeline: 120 }, 700), 110)
})

test('the timeline is as tall as its tracks need, up to its share of the studio', () => {
  // 28 for its bar, 20 for the ruler, five lanes of which the last is the main picture: more than a first cut starts with.
  assert.equal(timelineFor(163, 736), 163)
  assert.equal(timelineFor(900, 736), Math.round(736 * 0.44))
  assert.equal(timelineFor(0, 736), 0)
})
