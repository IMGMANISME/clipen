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
const SPEECH_CAPTIONS = ['program_subtitles_missing', 'subtitle_coverage_incomplete', 'subtitle_alignment_required', 'subtitle_source_range_unresolved']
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
}
type Blocker = { what: string; fix: string }
/** The one check that held a draft back, said plainly; null when no check is one a person would recognise. */
function deliveryBlocker(validation: Validation | null | undefined, frameRate: { num: number; den: number }): Blocker | null {
  if (!validation || validation.valid) return null
  for (const issue of validation.issues) {
    if (SPEECH_CAPTIONS.includes(issue.code)) {
      // Only some caption checks say where; any of them places the line.
      const frame = validation.issues.filter((each) => SPEECH_CAPTIONS.includes(each.code)).flatMap((each) => each.ranges ?? [])[0]?.start_frame
      const at = frame === undefined ? '' : clock(frame * frameRate.den / frameRate.num)
      return { what: t(`${at ? at + ' ' : ''}有說話的地方還沒有字幕`, `${at ? `at ${at} ` : ''}someone speaks without a caption`),
        fix: t(`補上${at ? ' ' + at + ' ' : ''}說話處的字幕`, `add the caption where someone speaks${at ? ` at ${at}` : ''}`) }
    }
    if (PLAIN[issue.code]) {
      const [zh, en, zhFix, enFix] = PLAIN[issue.code]
      return { what: t(zh, en), fix: t(zhFix, enFix) }
    }
  }
  return null
}
/** One check a draft failed, said plainly, with where in the film it is when the check says so (the time is
 *  shown beside the words, and is part of the fix sent to the AI). */
export type DeliveryIssue = { key: string; what: string; fix: string; seconds: number | null }
/** Every check that held a draft back, one line each: each place someone speaks without a caption is its own
 *  line, so the person can jump to it. Checks with no plain wording are left out. */
export function deliveryIssues(validation: Validation | null | undefined, frameRate: { num: number; den: number }): DeliveryIssue[] {
  if (!validation || validation.valid) return []
  const seconds = (frame: number) => frame * frameRate.den / frameRate.num
  const lines: DeliveryIssue[] = []
  const seen = new Set<string>()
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
    } else if (PLAIN[issue.code] && !seen.has(issue.code)) {
      seen.add(issue.code)
      const [zh, en, zhFix, enFix] = PLAIN[issue.code]
      const frame = issue.ranges?.[0]?.start_frame
      lines.push({ key: issue.code, what: t(zh, en), fix: t(zhFix, enFix), seconds: frame === undefined ? null : seconds(frame) })
    }
  }
  return lines
}
/** The revision request that fixes the given checks and keeps the rest. */
export function deliveryFixRequest(issues: DeliveryIssue[]): string | null {
  if (issues.length === 0) return null
  const fixes = issues.map((issue) => issue.fix)
  return t(`請先處理沒通過交付檢查的地方：${fixes.join('；')}。其他部分保留。`, `First fix what failed the delivery checks: ${fixes.join('; ')}. Keep everything else.`)
}
/** The status line under a draft the checks held back. */
export function deliveryHint(validation: Validation | null | undefined, frameRate: { num: number; den: number }): string | null {
  const blocker = deliveryBlocker(validation, frameRate)
  return blocker && t(`還沒通過：${blocker.what}。草稿已保留，交給 AI 修改時，要改什麼已經幫你寫好。`,
    `Not passed yet: ${blocker.what}. The draft is kept; when you hand it to the AI, the change is already written for you.`)
}
/** The revision request that clears it, ready to send. */
export function deliveryRequest(validation: Validation | null | undefined, frameRate: { num: number; den: number }): string | null {
  return deliveryFixRequest(deliveryIssues(validation, frameRate))
}
