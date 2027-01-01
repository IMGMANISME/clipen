import { english, t } from './i18n'
import type { EditAgentStatus } from './api'
import { clock } from './reviewModel'
import { inApp } from './system'
/** Human explanations describe only known causes. */
type ProductionProblem = { title: string; next: string }
/** In Chinese, then in English. */
const problems: Record<string, [ProductionProblem, ProductionProblem]> = {
  provider_protocol_error: [{ title: '{provider} 的程式中途停了', next: '可以接著剪；又停一次就{report}。' }, { title: '{provider} stopped midway', next: 'You can carry on. If it stops again, {report}.' }],
  delivery_blocked: [{ title: '影片還沒通過檢查', next: '可以先看，再寫要怎麼改。' }, { title: 'The film has not passed its checks', next: 'You can watch it, then say what to change.' }],
  provider_stopped_early: [{ title: 'AI 先停下來了', next: '先看 AI 說明，或接著剪。' }, { title: 'The AI stopped early', next: 'Read its notes, or carry on.' }],
  provider_usage_limit: [{ title: '{provider} 額度用完', next: '額度恢復就能接著剪。' }, { title: '{provider} is out of quota', next: 'Carry on once the quota is back.' }],
  provider_authentication_required: [{ title: '{provider} 需要重新登入', next: '在終端機執行 {login}，再接著剪。' }, { title: '{provider} needs you to sign in again', next: 'Run {login} in Terminal, then carry on.' }],
  provider_model_unavailable: [{ title: '這個帳號不能用你選的模型', next: '換一個模型，再接著剪。' }, { title: 'Your account cannot use this model', next: 'Choose another model, then carry on.' }],
  provider_network_error: [{ title: '和 AI 的連線斷了', next: '網路恢復就能接著剪。' }, { title: 'The connection to the AI dropped', next: 'Carry on once you are online.' }],
  provider_timed_out: [{ title: 'AI 停住了', next: '可以接著剪。' }, { title: 'The AI stopped making progress', next: 'You can carry on.' }],
  tool_budget_exhausted: [{ title: '這次沒做完', next: '縮小範圍，再重新製作。' }, { title: 'This was not finished', next: 'Ask for less, then make it again.' }],
  preview_budget_exhausted: [{ title: '這次沒做完', next: '先看預覽，再寫要改什麼。' }, { title: 'This was not finished', next: 'Watch the preview, then say what to change.' }],
  provider_permission_error: [{ title: 'AI 沒有需要的權限', next: '檢查 {provider} 的權限設定，再重新製作。' }, { title: 'The AI lacks a permission it needs', next: 'Check {provider}\'s permissions, then make it again.' }],
  provider_unavailable: [{ title: '{provider} 現在不能用', next: '確認它裝好、打得開，再試一次。' }, { title: '{provider} is not available', next: 'Check that it is installed and opens, then try again.' }],
  footage_gone: [{ title: '素材磁碟「{what}」未連接', next: '進度已保留，連接後可繼續。' }, { title: 'The footage disk “{what}” is not connected', next: 'Your progress is kept. Connect it to continue.' }],
  footage_folder_gone: [{ title: '找不到素材資料夾「{what}」', next: '進度已保留，還原位置後可繼續。' }, { title: 'The footage folder “{what}” cannot be found', next: 'Your progress is kept. Restore its location to continue.' }],
  footage_back: [{ title: '素材磁碟已連接', next: '可以繼續。' }, { title: 'The footage disk is connected', next: 'You can continue.' }],
  footage_missing: [{ title: '找不到 {count} 個素材', next: '{what}。還原檔名或位置後可繼續。' }, { title: '{count} footage files cannot be found', next: '{what}. Restore their names or locations to continue.' }],
  // How a film ended is kept with the projects, so these are only ever read once they are there again (Trouble.tsx has the words for until then).
  workspace_gone: [{ title: '作品磁碟已連接', next: '可以繼續。' }, { title: 'The project disk is connected', next: 'You can continue.' }],
  workspace_moved: [{ title: '作品資料夾已回到原位置', next: '可以繼續。' }, { title: 'The project folder is back in place', next: 'You can continue.' }],
  disk_full: [{ title: '磁碟空間不足', next: '進度已保留，釋出空間後可繼續。' }, { title: 'The disk is full', next: 'Your progress is kept. Free some space to continue.' }],
  disk_readonly: [{ title: '磁碟無法寫入', next: '進度已保留，請確認磁碟未鎖定。' }, { title: 'The disk cannot be written to', next: 'Your progress is kept. Check that the disk is not locked.' }],
  clipen_error: [{ title: 'Clipen 自己出了錯', next: '再試一次；還是一樣就{report}。' }, { title: 'Something in Clipen went wrong', next: 'Try again. If it happens again, {report}.' }],
  only_outside_the_scope: [{ title: '這次沒有改成', next: 'AI 改到指定範圍外，沒有收；影片沒變。想改整支，不要限定範圍再說一次。' }, { title: 'Nothing was changed', next: 'The AI changed more than the part you chose, so it was not taken in. To change the whole film, ask again without choosing a part.' }],
  // What versions up to 1.1.100 called the same thing.
  provider_launch_failed: [{ title: 'Clipen 自己出了錯', next: '再試一次；還是一樣就{report}。' }, { title: 'Something in Clipen went wrong', next: 'Try again. If it happens again, {report}.' }],
  provider_mismatch: [{ title: '換了 AI', next: '可以接著剪。' }, { title: 'Another AI is in use', next: 'You can carry on.' }],
  controller_stopped: [{ title: 'Clipen 關閉時中斷了', next: '可以接著剪。' }, { title: 'Clipen closed during this', next: 'You can carry on.' }],
  controller_restarted: [{ title: '上次沒做完', next: '先看留下的草稿，或重新製作。' }, { title: 'The last one was not finished', next: 'Look at the draft, or make it again.' }],
  root_unavailable: [{ title: '素材磁碟未連接', next: '連接後，再到素材頁檢查。' }, { title: 'The footage disk is not connected', next: 'Connect it, then check it on the Media page.' }],
  root_changed: [{ title: '素材資料夾換了', next: '到素材頁重新選擇。' }, { title: 'The footage folder changed', next: 'Choose it again on the Media page.' }],
  ffmpeg_unavailable: [{ title: '缺少 FFmpeg', next: '裝好再重新製作。' }, { title: 'FFmpeg is missing', next: 'Install it, then make it again.' }],
}
/** what: what it is about, where the code alone does not say it: a folder's name, or the files' names as trouble.py has them, "a.mov / b.mov / +2". */
export function productionProblem(code?: string | null, provider = 'Codex', about?: string | null): ProductionProblem {
  const names = code === 'footage_missing' && about ? about.split(' / ') : []
  const more = Number(/^\+(\d+)$/.exec(names[names.length - 1] ?? '')?.[1] ?? 0)
  const what = names.length ? names.join(english ? ', ' : '、') : about
  const count = String(names.length - (more ? 1 : 0) + more)
  const problem = problems[code ?? '']?.[english ? 1 : 0] ?? (english ? { title: 'This was not finished', next: 'Look at the draft, or make it again.' } : { title: '這次沒做完', next: '先看留下的草稿，或重新製作。' })
  // In the app the sign-in is a button beside these words; elsewhere it is a command.
  if (code === 'provider_authentication_required' && inApp()) {
    return {
      title: t(`${provider} 需要重新登入`, `${provider} needs you to sign in again`),
      next: t('登入後接著剪。', 'Sign in, then carry on.'),
    }
  }
  const login = provider === 'Claude' ? 'claude auth login' : provider === 'Antigravity' ? 'agy' : 'codex login'
  // Only the app has a menu; an npm install has a command for it.
  const report = inApp()
    ? (english ? 'choose “Report a Problem” in the menu' : '用選單的「回報問題」告訴我們')
    : (english ? 'type clipen report in Terminal' : '在終端機執行 clipen report')
  const named = (text: string) => text.replaceAll('{provider}', provider).replaceAll('{login}', login).replaceAll('{report}', report).replaceAll('{count}', count).replaceAll('{what}', what || t('素材', 'The footage')).replace(/^1 footage files/, '1 footage file')
  return { title: named(problem.title), next: named(problem.next) }
}

type Validation = NonNullable<NonNullable<EditAgentStatus['production']>['validation']>
const SPEECH_CAPTIONS = ['program_subtitles_missing', 'subtitle_coverage_incomplete', 'subtitle_source_range_unresolved']
// Captions that are there but whose timing was not checked against the speech: not missing captions.
const UNCHECKED_TIMING = 'subtitle_alignment_required'
// What failed, and what to ask the AI for, in both languages.
const PLAIN: Record<string, [string, string, string, string]> = {
  production_music_required: ['影片還沒有配樂', 'the film has no music yet', '加上配樂', 'add music'],
  music_not_wanted: ['影片放了你不要的配樂', 'the film has music you did not want', '拿掉配樂', 'take the music out'],
  captions_not_wanted: ['影片放了你不要的字幕', 'the film has captions you did not want', '拿掉字幕', 'take the captions out'],
  user_music_mismatch: ['配樂不是你指定的那首', 'the music is not the track you chose', '改用我指定的配樂', 'use the music I chose'],
  production_duration_below_target: ['影片比你要的長度短', 'the film is shorter than you asked for', '把影片補到我要的長度', 'bring the film up to the length I asked for'],
  program_graphics_missing: ['影片還沒有片名、地名或其他畫面設計', 'the film has no graphics such as titles or place names yet', '依畫面加上適合的文字、圖像或特效', 'add words, a picture or an effect that fits the footage'],
  production_editing_required: ['還沒有實際剪輯，只是在原片上加字', 'the footage has not actually been cut yet', '實際挑選片段並剪接，至少要有一個剪點', 'choose and cut the footage, with at least one cut'],
  video_gap_or_overlap: ['鏡頭之間有空隙或互相重疊', 'there is a gap or an overlap between shots', '把鏡頭接緊，不留空隙也不重疊', 'close the gaps and overlaps between shots'],
  music_effectively_silent: ['配樂幾乎聽不到', 'the music can hardly be heard', '把配樂調到聽得見的音量', 'make the music loud enough to hear'],
  text_layout_collision: ['有兩段文字同時疊在同一個位置', 'two pieces of text show in the same place at once', '把疊在同一個位置的文字錯開時間或換位置', 'move the overlapping text apart in time or place'],
  program_component_collision: ['有兩個畫面設計同時疊在一起', 'two graphics cover each other on screen', '把互相疊住的畫面設計錯開時間或位置', 'move the overlapping graphics apart in time or place'],
  production_transition_required: ['找不到跨過剪點的轉場', 'no transition carries one shot into the next', '在適合的剪點加入轉場，或用自訂的畫面效果把前一鏡的畫面帶到下一鏡', 'add a transition at a suitable cut or use a custom graphic that carries the outgoing image into the next shot'],
  video_required: ['影片裡還沒有任何畫面', 'the film has no footage in it yet', '從素材挑選片段放進影片', 'choose footage and put it in the film'],
  multiple_video_tracks_unsupported: ['畫面放在不只一條畫面軌上', 'the footage is spread over more than one video track', '把畫面都放回同一條畫面軌', 'put all the footage back on one video track'],
  graphics_delivery_unsupported: ['圖像軌上有目前還不能輸出的東西', 'something on the graphics track cannot be exported yet', '把圖像軌上的東西改成畫面效果，或刪掉它', 'turn what is on the graphics track into a graphic, or remove it'],
  video_end_mismatch: ['影片長度和最後一個鏡頭的結尾對不上', "the film's length does not match where its last shot ends", '讓影片剛好停在最後一個鏡頭的結尾', 'make the film end exactly where its last shot ends'],
  item_out_of_bounds: ['有東西超出影片結尾', 'something runs past the end of the film', '把超出影片結尾的部分剪短或移進來', 'shorten or move in whatever runs past the end of the film'],
  unsupported_effect: ['有鏡頭用了不能輸出的效果', 'a shot uses an effect that cannot be exported', '換掉或拿掉不能輸出的效果', 'replace or remove the effect that cannot be exported'],
  source_speech_evidence_missing: ['有保留的原音還沒轉成文字', 'some speech that is kept has not been transcribed yet', '把保留的原音轉成文字，或調整剪輯', 'transcribe the speech that is kept, or change the cut'],
  subtitle_muted_source: ['有字幕對應的原音被靜音了', 'a caption belongs to speech that is muted', '確認那段原音要不要保留，再重做它的字幕', 'decide whether that speech stays, then redo its caption'],
  retimed_speech_mapping_unavailable: ['有說話的鏡頭被加速或放慢，字幕對不上', 'a shot with speech is sped up or slowed down, so its captions cannot line up', '拿掉說話鏡頭的變速，或讓它不帶字幕', 'remove the speed change on the shot with speech, or keep it without captions'],
  subtitle_source_changed: ['原音的文字更正過，字幕還是舊的', 'the transcript was corrected but the captions still use the old words', '用更正後的文字重做相關字幕', 'redo the captions with the corrected transcript'],
  mix_review_required: ['配樂和人聲的音量還沒檢查過', 'the music and voice levels have not been checked yet', '檢查配樂和人聲的音量', 'check the music and voice levels'],
  text_style_missing: ['有文字沒有設定樣式', 'some text has no style', '幫沒有樣式的文字設定樣式', 'give the unstyled text a style'],
  audio_out_of_bounds: ['有聲音超出來源或影片的範圍', 'some sound runs past its source or the film', '把超出範圍的聲音剪短', 'trim the sound that runs past its source or the film'],
  agent_audio_out_of_bounds: ['有聲音超出來源或影片的範圍', 'some sound runs past its source or the film', '把超出範圍的聲音剪短', 'trim the sound that runs past its source or the film'],
  title_cards_disabled: ['你選了不要字卡，影片裡卻還有字卡', 'you chose no title cards, but the film has some', '拿掉字卡', 'remove the title cards'],
  program_subtitle_style_required: ['字幕沒有用這部片的字幕樣式', "the captions are not in the film's caption style", '把字幕改成這部片的字幕樣式', "put the captions in the film's caption style"],
  subtitle_draft_unreliable: ['有字幕像是聽錯了，例如字詞重複', 'a caption looks misheard, for example with repeated words', '修正可疑的字幕，或拿掉那句字幕、保留原音', 'fix the doubtful caption, or drop it and keep the sound'],
  component_too_short: ['有畫面效果太短，播放時看不到', 'a graphic is too short to be seen', '把太短的畫面效果拉長或刪掉', 'lengthen or remove the graphic that is too short'],
  component_too_long: ['有畫面效果停留太久', 'a graphic stays on screen too long', '把停留太久的畫面效果縮短或拆開', 'shorten or split the graphic that stays on too long'],
  component_anchor_missing: ['有畫面效果沒有對到鏡頭', 'a graphic is not attached to a shot', '把畫面效果放到它的鏡頭上', 'attach the graphic to its shot'],
  component_anchor_out_of_bounds: ['有畫面效果超出它所在的鏡頭', 'a graphic runs outside its shot', '把畫面效果移回它的鏡頭裡', 'move the graphic back inside its shot'],
  component_retired: ['有畫面效果用的是停用的樣式，不會出現在影片裡', 'a graphic uses a retired design and will not show in the film', '刪掉停用的畫面效果，需要的話重新設計一個', 'remove the retired graphic and design a new one if needed'],
  component_still_missing: ['有畫面效果做不出來', 'a graphic could not be made', '重做那個畫面效果，或刪掉它', 'remake that graphic, or remove it'],
  custom_component_render_failed: ['有畫面效果做不出來', 'a graphic could not be made', '重做那個畫面效果，或刪掉它', 'remake that graphic, or remove it'],
  preview_title_font_missing: ['有文字用的字型找不到', 'a font used for text is missing', '換成可以用的字型', 'switch to a font that is available'],
  preview_text_overflow: ['有文字太長，超出畫面', 'some text is too long for the screen', '縮短太長的文字或讓它換行', 'shorten the text that is too long, or break it over lines'],
  program_subtitle_overflow: ['有字幕太長，超出畫面', 'a caption is too long for the screen', '縮短太長的字幕或讓它換行', 'shorten the caption that is too long, or break it over lines'],
  preview_title_limit_exceeded: ['畫面上的文字太多', 'there is too much text in the film', '減少文字的數量', 'cut down the number of texts'],
  text_limit_96: ['畫面上的文字太多', 'there is too much text in the film', '減少文字的數量', 'cut down the number of texts'],
  production_text_limit: ['畫面上的文字太多', 'there is too much text in the film', '減少文字的數量', 'cut down the number of texts'],
}
// Over a limit: which one, from the check's field.
const LIMITS: Record<string, [string, string, string, string]> = {
  duration_seconds: ['影片比這次允許的長度長', 'the film is longer than this production allows', '把影片剪到允許的長度內', 'cut the film down to the allowed length'],
  titles: ['文字比這次允許的多', 'the film has more text than this production allows', '減少文字的數量', 'cut down the number of texts'],
  effects: ['效果比這次允許的多', 'the film has more effects than this production allows', '減少效果的數量', 'cut down the number of effects'],
}
type Issue = Validation['issues'][number]
/** A check in plain words, or null for one with no plain wording. */
/** Captions whose timing is not yet checked against the speech. Where this computer cannot check timing at
 *  all, no edit can pass it, so it offers nothing for the AI to do. */
function uncheckedTiming(issue: Issue): Blocker {
  const count = issue.item_ids?.length ?? 0
  const lines = count ? t(`${count} 段`, `${count} `) : ''
  if (issue.alignment_supported === false) {
    return { what: t('字幕時間沒辦法核對，請自己看一下', 'caption timing cannot be checked here; look at it yourself'), fix: '', fixable: false }
  }
  return { what: t(`${lines}字幕的時間還沒和說話核對（字幕都在）`, `the timing of ${lines}${count === 1 ? 'caption' : 'captions'} is not yet checked against the speech (the captions are there)`),
    fix: t('用本機字詞對齊核對這些字幕的時間，對不上的再修正', 'check these captions\' timing with local word alignment, and fix any that do not line up') }
}
function plain(issue: Issue): Blocker | null {
  if (issue.code === UNCHECKED_TIMING) return uncheckedTiming(issue)
  const words = issue.code === 'production_limits_exceeded'
    ? LIMITS[(issue as { field?: string }).field ?? ''] ?? ['文字、效果或長度超過這次的上限', 'the film has more text, effects or length than this production allows', '減少超過上限的文字、效果或長度', 'cut back whatever goes over the limit']
    : PLAIN[issue.code]
  if (!words) return null
  const [zh, en, zhFix, enFix] = words
  return { what: t(zh, en), fix: t(zhFix, enFix) }
}
/** The checks no plain wording covers, as one line, so a held-back draft always says what is left. */
function others(count: number): Blocker {
  return { what: t(`還有 ${count} 項其他檢查沒通過`, `${count} other ${count === 1 ? 'check' : 'checks'} failed`),
    fix: t('處理其他沒通過的交付檢查', 'fix the other failed delivery checks') }
}
type Blocker = { what: string; fix: string; fixable?: boolean }
// Checks on how the AI worked rather than on the film itself.
const STEPS = ['mix_review_required']
/** The first check that held a draft back, said plainly; checks with no plain wording are counted instead. */
function deliveryBlocker(validation: Validation | null | undefined, frameRate: { num: number; den: number }): Blocker | null {
  if (!validation || validation.valid) return null
  // A check on the AI's own steps is named only when nothing the person would notice in the film failed.
  const ordered = [...validation.issues.filter((issue) => !STEPS.includes(issue.code)), ...validation.issues.filter((issue) => STEPS.includes(issue.code))]
  for (const issue of ordered) {
    if (SPEECH_CAPTIONS.includes(issue.code)) {
      // Only some caption checks say where; any of them places the line.
      const frame = validation.issues.filter((each) => SPEECH_CAPTIONS.includes(each.code)).flatMap((each) => each.ranges ?? [])[0]?.start_frame
      const at = frame === undefined ? '' : clock(frame * frameRate.den / frameRate.num)
      return { what: t(`${at ? at + ' ' : ''}有說話的地方還沒有字幕`, `${at ? `at ${at} ` : ''}someone speaks without a caption`),
        fix: t(`補上${at ? ' ' + at + ' ' : ''}說話處的字幕`, `add the caption where someone speaks${at ? ` at ${at}` : ''}`) }
    }
    const words = plain(issue)
    if (words) return words
  }
  return validation.issues.length ? others(new Set(validation.issues.map((issue) => issue.code)).size) : null
}
/** One check a draft failed, said plainly, with where in the film it is when the check says so (the time is
 *  shown beside the words, and is part of the fix sent to the AI). */
export type DeliveryIssue = { key: string; what: string; fix: string; seconds: number | null; fixable?: boolean }
/** Whether handing this check to the AI can clear it. */
export const aiCanFix = (issue: DeliveryIssue) => issue.fixable !== false
/** Every check that held a draft back, one line each: each place someone speaks without a caption is its own
 *  line, so the person can jump to it. Checks with no plain wording share one last line, so none goes unsaid. */
export function deliveryIssues(validation: Validation | null | undefined, frameRate: { num: number; den: number }): DeliveryIssue[] {
  if (!validation || validation.valid) return []
  const seconds = (frame: number) => frame * frameRate.den / frameRate.num
  const lines: DeliveryIssue[] = []
  const seen = new Set<string>()
  const unknown = new Set<string>()
  const captionFrames = [...new Set(validation.issues.filter((each) => SPEECH_CAPTIONS.includes(each.code)).flatMap((each) => (each.ranges ?? []).map((range) => range.start_frame)))].sort((a, b) => a - b)
  for (const issue of validation.issues) {
    if (SPEECH_CAPTIONS.includes(issue.code)) {
      if (seen.has('captions')) continue
      seen.add('captions')
      if (captionFrames.length === 0) lines.push({ key: 'captions', what: t('有說話的地方還沒有字幕', 'someone speaks without a caption'), fix: t('補上說話處的字幕', 'add the captions where someone speaks'), seconds: null })
      for (const frame of captionFrames) {
        const at = clock(seconds(frame))
        lines.push({ key: `captions-${frame}`, what: t('有說話但沒有字幕', 'someone speaks without a caption'), fix: t(`補上 ${at} 說話處的字幕`, `add the caption where someone speaks at ${at}`), seconds: seconds(frame) })
      }
    } else if (!seen.has(issue.code)) {
      seen.add(issue.code)
      const words = plain(issue)
      if (!words) { unknown.add(issue.code); continue }
      const frame = issue.ranges?.[0]?.start_frame
      lines.push({ key: issue.code, ...words, seconds: frame === undefined ? null : seconds(frame) })
    }
  }
  if (unknown.size) lines.push({ key: 'others', ...others(unknown.size), seconds: null })
  return lines
}
/** The revision request that fixes the given checks and keeps the rest. */
export function deliveryFixRequest(issues: DeliveryIssue[]): string | null {
  const fixes = issues.filter(aiCanFix).map((issue) => issue.fix)
  if (fixes.length === 0) return null
  return t(`請先處理沒通過交付檢查的地方：${fixes.join('；')}。其他部分保留。`, `First fix what failed the delivery checks: ${fixes.join('; ')}. Keep everything else.`)
}
/** The status line under a draft the checks held back. */
export function deliveryHint(validation: Validation | null | undefined, frameRate: { num: number; den: number }): string | null {
  const blocker = deliveryBlocker(validation, frameRate)
  if (!blocker) return null
  return blocker.fixable === false
    ? t(`還沒通過：${blocker.what}`, `Not passed yet: ${blocker.what}`)
    : t(`還沒通過：${blocker.what}`, `Not passed yet: ${blocker.what}`)
}
/** The revision request that clears it, ready to send. */
export function deliveryRequest(validation: Validation | null | undefined, frameRate: { num: number; den: number }): string | null {
  return deliveryFixRequest(deliveryIssues(validation, frameRate))
}
