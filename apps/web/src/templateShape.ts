import type { AspectRatio } from './api'
import type { Chosen } from './requestSettings'

/** The shape a new film takes when a template is chosen.
 *
 *  A template that is made for a shape brings it (a vertical reel for short highlights), so choosing it is enough to
 *  get a film made for where it will be posted. One that says nothing of a shape (a style learnt from a film, one of
 *  the person's own, or no template) leaves the film's as it was before a template brought another. Once the person
 *  picks a shape by hand for this film, that choice stays through any template switch, and the note under the shape
 *  offers the template's own instead. */
export function shapeAfterTemplateChange(shape: Chosen['shape'], templateShape: AspectRatio | undefined): Chosen['shape'] {
  if (shape.by === 'hand') return shape
  if (templateShape) return { value: templateShape, by: 'default', before: shape.before ?? { value: shape.value, by: shape.by } }
  return shape.before ?? shape
}
