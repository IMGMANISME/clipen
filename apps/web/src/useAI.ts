import { createContext, useContext } from 'react'
import type { ProviderAccount, ProviderState } from './api'

/** The AI that edits: which one, its models and how hard they think, and what is left of the plan. There is one of it, whichever page
 * shows it. */
export type AI = {
  account: ProviderAccount | null
  id: string
  name: string
  /** What to do when it cannot be used, where there is no window to do it in. */
  next: string
  /** Whether it can be used now, and what is in the way where it cannot. */
  ready: boolean
  state: ProviderState | null
  why: string
  /** An AI is at work: nothing of it can be changed. null: not known yet. */
  locked: boolean | null
  saving: boolean
  error: string
  /** Look whether it can be changed, while a menu of it is open. */
  watch: () => () => void
  /** A model of the one in use; null is what its own program is set to. */
  chooseModel: (model: string | null) => Promise<void>
  chooseEffort: (effort: string | null) => Promise<void>
  /** Another AI and a model of it, without leaving the page; false when that cannot be done now. */
  change: (id: string, model: string | null, known: ProviderAccount | null) => Promise<boolean>
  look: () => Promise<void>
}

const nothing = async () => undefined
export const AIContext = createContext<AI>({ account: null, id: '', name: '', next: '', ready: false, state: null, why: '', locked: null, saving: false, error: '',
  watch: () => () => undefined, chooseModel: nothing, chooseEffort: nothing, change: async () => false, look: nothing })
export const useAI = () => useContext(AIContext)

/** What the program of an AI is called, which is what has settings of its own. */
export const programOf = (name: string) => name === 'Claude' ? 'Claude Code' : name

type Model = NonNullable<ProviderAccount['models']>[number]
const LEVEL = /\s*\((?:minimal|low|medium|high|very high|xhigh|max|thinking)\)$/i

/** The models as they are listed. Where the level is part of a model's name, each model is there once and the level is chosen beside it. */
export function modelsOf(account: ProviderAccount | null): Model[] {
  const all = account?.models ?? []
  if (!account?.effort_models) return all
  const found = new Map<string, Model>()
  for (const one of all) {
    const name = one.name.replace(LEVEL, '')
    if (!found.has(name) || one.id === account.model?.id) found.set(name, { ...one, name })
  }
  return [...found.values()]
}

/** The one of them that is used now, also where nothing was chosen here. */
export function modelInUse(account: ProviderAccount | null): Model | undefined {
  const list = modelsOf(account)
  const id = account?.selected_model ?? account?.model?.id
  return list.find((one) => one.id === id) ?? list.find((one) => one.name === (account?.own_model ?? account?.model?.name))
}

export const modelText = (account: ProviderAccount | null) => modelInUse(account)?.name ?? account?.own_model ?? account?.model?.name.replace(LEVEL, '') ?? ''
export const effortOf = (account: ProviderAccount | null) => account?.selected_effort ?? account?.model?.effort ?? null
