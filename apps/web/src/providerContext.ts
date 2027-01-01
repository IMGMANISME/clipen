import { createContext, useContext } from 'react'

/** The AI provider this Clipen session was started with (`clipen codex`, `clipen claude`, `clipen antigravity`). */
type ProviderInfo = {
  name: string
  id?: string
  /** Whether it can be used, as last looked at. */
  ready?: boolean
  /** Look again now, such as when an AI has just said that nobody is signed in. */
  look?: () => Promise<void>
}

export const ProviderContext = createContext<ProviderInfo>({ name: 'Codex' })

export function useProvider(): ProviderInfo {
  return useContext(ProviderContext)
}

const NAMES: Record<string, string> = { codex: 'Codex', claude: 'Claude', antigravity: 'Antigravity' }

/** A provider's display name from its id, for runs created with another AI. */
export function providerName(id: string | null | undefined): string {
  return (id && NAMES[id]) || 'AI'
}
