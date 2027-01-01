import { useEffect, useRef } from 'react'
import { t } from './i18n'
import type { AspectRatio } from './api'
import { lengthText } from './filmLength'
import { LONGEST } from './requestReading'
import type { RequestReading } from './requestReading'
import type { Captions, Difference, Settled } from './requestSettings'

/** Says that a setting was filled in from the person's own words. Nothing shows when they wrote nothing of it. */
export function FromRequest() {
  return <span className="from-request">{t('依你寫的', 'From your request')}</span>
}

export const captionsText = (value: Captions) => value === 'none' ? t('不放', 'None') : value === 'wanted' ? t('要放', 'On') : t('讓 AI 決定', 'Let the AI decide')

const SHAPE_WORD: Record<AspectRatio, () => string> = {
  '16:9': () => t('橫式 16:9', 'Landscape 16:9'), '9:16': () => t('直式 9:16', 'Vertical 9:16'), '1:1': () => t('方形 1:1', 'Square 1:1'), '4:5': () => t('直式貼文 4:5', 'Portrait 4:5'),
}

/** The two sides of a difference as answers: the person's words, and the setting. */
function sides(difference: Difference): { asks: string; written: string; set: string } {
  const { words } = difference
  if (difference.setting === 'length') {
    const set = difference.set === null ? t('自動', 'Auto') : lengthText(difference.set)
    return { asks: t(`你寫「${words}」，片長設定是${difference.set === null ? '自動' : ` ${set}`}。用哪個？`, `You wrote “${words}”; the length is set to ${set}. Which one?`),
      // "Not over a minute" names no length: the AI picks one within it.
      written: difference.written === null ? t('照這句，由 AI 決定', 'Within that, the AI decides') : lengthText(difference.written), set }
  }
  if (difference.setting === 'shape') return { asks: t(`你寫「${words}」，畫面比例設定是${SHAPE_WORD[difference.set]()}。用哪個？`, `You wrote “${words}”; the shape is set to ${SHAPE_WORD[difference.set]()}. Which one?`),
    written: SHAPE_WORD[difference.written](), set: SHAPE_WORD[difference.set]() }
  const music = (value: 'none' | 'wanted') => value === 'none' ? t('不放配樂', 'No music') : t('放配樂', 'With music')
  return { asks: difference.set === 'none' ? t(`你寫「${words}」，配樂設定是不放。用哪個？`, `You wrote “${words}”; music is set to none. Which one?`)
    : t(`你寫「${words}」，但配樂設定是要放。用哪個？`, `You wrote “${words}”; music is set to be used. Which one?`),
    written: music(difference.written), set: music(difference.set) }
}

/** Under the request: where a setting says otherwise, or what cannot be done. Empty for most requests. */
export function RequestSays({ settled, reading, onFollow, disabled }: { settled: Settled; reading: RequestReading; onFollow: (difference: Difference) => void; disabled: boolean }) {
  const capped = reading.length?.capped
  if (!settled.differences.length && !capped) return null
  return <div className="request-says" role="status">
    {capped && <p className="production-brief-note">{t(`Clipen 一支影片最長 ${lengthText(LONGEST)}，做不到「${reading.length!.words}」。`, `A film in Clipen can be up to ${lengthText(LONGEST)}, so “${reading.length!.words}” is not possible.`)}</p>}
    {settled.differences.map((difference) => {
      const { written, set } = sides(difference)
      const name = difference.setting === 'length' ? t('片長', 'length') : difference.setting === 'shape' ? t('畫面比例', 'shape') : t('配樂', 'music')
      return <p className="production-brief-note" key={difference.setting}>{t(`你寫「${difference.words}」，${name}設定是「${set}」。`, `You wrote “${difference.words}”; the ${name} is set to “${set}”.`)}
        <button type="button" className="link-button" disabled={disabled} onClick={() => onFollow(difference)}>{difference.setting === 'length' && difference.written === null ? written : t(`改成「${written}」`, `Use “${written}”`)}</button></p>
    })}
  </div>
}

/** Asked once, after the start button: one press for each setting that differs from the request. */
export function SettingQuestions({ differences, onAnswer, onBack, disabled }: { differences: Difference[]; onAnswer: (difference: Difference, side: 'written' | 'set') => void; onBack: () => void; disabled: boolean }) {
  const title = useRef<HTMLHeadingElement>(null)
  // The question takes the button's place, so the keyboard and a screen reader follow it there.
  useEffect(() => { title.current?.focus({ preventScroll: true }); title.current?.scrollIntoView({ block: 'nearest' }) }, [])
  return <div className="setup-ask" role="group" aria-labelledby="setup-ask-title">
    <h3 className="setup-launch-title" id="setup-ask-title" tabIndex={-1} ref={title}>{t('開始前，先選一下', 'Before it starts, choose')}</h3>
    <button type="button" className="link-button setup-ask-back" disabled={disabled} onClick={onBack}>{t('先不開始', 'Not yet')}</button>
    {differences.map((difference) => {
      const { asks, written, set } = sides(difference)
      return <div className="setup-ask-one" role="group" aria-label={asks} key={difference.setting}>
        <p>{asks}</p>
        <button type="button" className="button secondary" disabled={disabled} onClick={() => onAnswer(difference, 'written')}><strong>{written}</strong><small>{t('你寫的', 'your request')}</small></button>
        <button type="button" className="button secondary" disabled={disabled} onClick={() => onAnswer(difference, 'set')}><strong>{set}</strong><small>{t('設定', 'the setting')}</small></button>
      </div>
    })}
  </div>
}
