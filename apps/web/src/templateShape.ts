import type { AspectRatio } from './api'

/** The shape a new film takes when a template is chosen.
 *
 *  A template brings its own default shape (a vertical reel for short highlights; no template means landscape),
 *  so choosing it is enough to get a film made for where it will be posted. Once the person picks a shape by hand
 *  for this film, that choice stays through any template switch, and the note under the shape offers the
 *  template's own instead. */
export function shapeAfterTemplateChange(current: AspectRatio, pickedByHand: boolean, templateShape: AspectRatio | undefined): AspectRatio {
  if (pickedByHand) return current
  return templateShape ?? '16:9'
}
