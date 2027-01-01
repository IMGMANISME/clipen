// Cloudflare's own tool, the same one each time: the version that was read and tried with this, not whatever is newest. It is run
// by the Node that runs this (it needs 22.19), whatever Node the computer has, and it only ever uses a sign-in made in the browser.
import { delimiter, dirname } from 'node:path'

export const [command, ...first] = (process.env.CLIPEN_WRANGLER ?? 'npx --yes wrangler@4.177.0').split(' ')
export const env = { ...process.env, PATH: `${dirname(process.execPath)}${delimiter}${process.env.PATH ?? ''}`, NO_COLOR: '1', FORCE_COLOR: '0',
  WRANGLER_SEND_METRICS: 'false', WRANGLER_SEND_ERROR_REPORTS: 'false', WRANGLER_WRITE_LOGS: 'false', WRANGLER_HIDE_BANNER: 'true', WRANGLER_NO_SKILLS_UPDATE_PROMPTS: 'true' }
for (const name of ['CLOUDFLARE_API_TOKEN', 'CF_API_TOKEN', 'CLOUDFLARE_API_KEY', 'CF_API_KEY', 'CLOUDFLARE_EMAIL', 'CF_EMAIL', 'CLOUDFLARE_ACCOUNT_ID', 'CF_ACCOUNT_ID']) delete env[name]
