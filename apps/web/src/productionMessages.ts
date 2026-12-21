import { english, t } from './i18n'
import type { EditAgentStatus } from './api'
import { clock } from './reviewModel'
/** Human explanations describe only known causes. */
type ProductionProblem = { title: string; next: string }
const problems: Record<string, ProductionProblem> = {
  provider_protocol_error: { title: 'AI 未正常完成製作流程', next: '先確認保留的製作結果，再決定是否重新製作。' },
  delivery_blocked: { title: '影片還沒通過交付檢查', next: '草稿已保留，可以先看影片。到「剪輯」看 AI 的說明，再寫下要怎麼處理，例如快剪段落改用配樂、對話段落保留完整句子。' },
  provider_stopped_early: { title: 'AI 先停下來了', next: '到「剪輯」看 AI 的說明，照說明處理後再送出一次修改；如果只是中途停下，也可以按「繼續這份草稿」。' },
  provider_usage_limit: { title: '{provider} 額度用完', next: '草稿已保留，額度恢復後可接著做。' },
  provider_authentication_required: { title: '{provider} 需要重新登入', next: '在終端機執行 {login} 完成登入，再按「繼續這份草稿」接著做；不用重新啟動 Clipen，草稿不受影響。' },
  provider_network_error: { title: '與 AI 的連線中斷', next: '確認網路恢復，再重新製作。' },
  provider_timed_out: { title: 'AI 停住了', next: '草稿已保留，按「繼續這份草稿」接續製作。' },
  tool_budget_exhausted: { title: '這次製作尚未完成', next: '先查看保留的結果，試著縮小製作範圍後重新製作。' },
  preview_budget_exhausted: { title: '這次影片尚未完成', next: '先查看目前預覽，再以明確的修改需求建立新工作。' },
  provider_permission_error: { title: 'AI 無法執行需要的操作', next: '檢查 {provider} 的權限設定，處理後再重新製作。' },
  provider_unavailable: { title: '目前無法使用 {provider}', next: '確認 {provider} 可以啟動，重啟 Clipen 後再試。' },
  provider_launch_failed: { title: 'AI 工作未能啟動', next: '確認 {provider} 可以啟動，重啟 Clipen 後再試。' },
  provider_mismatch: { title: '這份工作屬於另一個 AI', next: '用建立它的 AI 重新啟動 Clipen 再繼續，或建立新的製作工作。' },
  controller_stopped: { title: 'Clipen 關閉時中斷了製作', next: '草稿已保留，按「繼續這份草稿」就能從中斷的地方接著做。' },
  controller_restarted: { title: '上次製作尚未完成', next: '先檢查已保留的草稿；重新製作會建立另一個工作。' },
  root_unavailable: { title: '讀不到素材磁碟', next: '重新連接磁碟，回到素材頁確認位置並完成檢查。' },
  root_changed: { title: '素材位置已改變', next: '回到素材頁重新選擇資料夾並完成檢查。' },
  ffmpeg_unavailable: { title: '找不到影片處理工具', next: '確認 FFmpeg 已安裝並可使用，再重新製作。' },
}
const problemsEn: Record<string, ProductionProblem> = {
  provider_protocol_error: { title: 'The AI did not finish the production properly', next: 'Look at the draft that was kept, then decide whether to make it again.' },
  delivery_blocked: { title: 'The film has not passed the delivery checks', next: 'The draft is kept and you can watch it. In “Edit”, read the AI\'s explanation and say how to handle what is left, for example: let music carry the fast cuts, keep whole sentences where people talk.' },
  provider_stopped_early: { title: 'The AI stopped early', next: 'Read the AI\'s explanation in “Edit”, do what it asks, then send a revision; if it just stopped midway, press “Continue this draft”.' },
  provider_usage_limit: { title: '{provider} is out of usage', next: 'The draft is kept; carry on once usage is back.' },
  provider_authentication_required: { title: '{provider} needs you to sign in again', next: 'Run {login} in Terminal, then press “Continue this draft”. No need to restart Clipen; the draft stays safe.' },
  provider_network_error: { title: 'The connection to the AI dropped', next: 'Check the network is back, then make it again.' },
  provider_timed_out: { title: 'The AI stopped making progress', next: 'The draft is kept. Press “Continue this draft” to carry on.' },
  tool_budget_exhausted: { title: 'This production is not finished', next: 'Look at the result that was kept, then try again with a smaller scope.' },
  preview_budget_exhausted: { title: 'This film is not finished', next: 'Watch the current preview, then start a new job with a clear change.' },
  provider_permission_error: { title: 'The AI could not do what it needed', next: 'Check {provider}\'s permission settings, then make it again.' },
  provider_unavailable: { title: '{provider} is not available', next: 'Check {provider} starts, restart Clipen and try again.' },
  provider_launch_failed: { title: 'The AI job did not start', next: 'Check {provider} starts, restart Clipen and try again.' },
  provider_mismatch: { title: 'This job belongs to another AI', next: 'Restart Clipen with the AI that started it to continue, or start a new production.' },
  controller_stopped: { title: 'Clipen closed during the production', next: 'The draft was kept. Press “Continue this draft” to pick up where it stopped.' },
  controller_restarted: { title: 'The last production did not finish', next: 'Look at the draft that was kept; making it again starts another job.' },
  root_unavailable: { title: 'The footage drive cannot be read', next: 'Reconnect the drive, then check the folder and the footage on the Media page.' },
  root_changed: { title: 'The footage folder changed', next: 'Choose the folder again on the Media page and check it.' },
  ffmpeg_unavailable: { title: 'The video tools are missing', next: 'Make sure FFmpeg is installed and works, then make it again.' },
}
export function productionProblem(code?: string | null, provider = 'Codex', reason?: string | null): ProductionProblem {
  const problem = (english ? problemsEn : problems)[code ?? ''] ?? (english
    ? { title: 'This production is not finished', next: 'Look at the result that was kept, or make it again later.' }
    : { title: '這次製作尚未完成', next: '可以先查看保留的結果，或稍後重新製作。' })
  const login = provider === 'Claude' ? 'claude auth login' : provider === 'Antigravity' ? 'agy' : 'codex login'
  const named = (text: string) => text.replaceAll('{provider}', provider).replaceAll('{login}', login)
  const cleanReason = reason?.trim()
  const baseTitle = named(problem.title)
  const title = code === 'provider_protocol_error' && cleanReason
    ? (english ? `${baseTitle}, ${cleanReason}` : `${baseTitle}，${cleanReason}`)
    : baseTitle
  return { title, next: named(problem.next) }
}

type Validation = NonNullable<NonNullable<EditAgentStatus['production']>['validation']>
const SPEECH_CAPTIONS = ['program_subtitles_missing', 'subtitle_coverage_incomplete', 'subtitle_source_range_unresolved']
// Captions that are there but whose timing was not checked against the speech: not missing captions.
const UNCHECKED_TIMING = 'subtitle_alignment_required'
// What failed, and what to ask the AI for, in both languages.
const PLAIN: Record<string, [string, string, string, string]> = {
  production_music_required: ['影片還沒有配樂', 'the film has no music yet', '加上配樂', 'add music'],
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
  hdr_preview_unsupported: ['有 HDR 素材目前不能預覽', 'an HDR clip cannot be previewed yet', '換成不是 HDR 的素材，或拿掉那個鏡頭', 'swap in a clip that is not HDR, or remove that shot'],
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
    return { what: t(`這台電腦還不能核對字幕時間（${lines || '部分'}字幕），AI 再修改也無法通過這一項`, `this computer cannot check caption timing yet (${count ? `${count} ${count === 1 ? 'caption' : 'captions'}` : 'some captions'}), so no AI edit can pass this check`), fix: '', fixable: false }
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
    ? t(`還沒通過：${blocker.what}。草稿已保留，可以先看。`, `Not passed yet: ${blocker.what}. The draft is kept to watch.`)
    : t(`還沒通過：${blocker.what}。草稿已保留，交給 AI 修改時，要改什麼已經幫你寫好。`,
      `Not passed yet: ${blocker.what}. The draft is kept; when you hand it to the AI, the change is already written for you.`)
}
/** The revision request that clears it, ready to send. */
export function deliveryRequest(validation: Validation | null | undefined, frameRate: { num: number; den: number }): string | null {
  return deliveryFixRequest(deliveryIssues(validation, frameRate))
}
