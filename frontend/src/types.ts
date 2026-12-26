export type Phase = 'lobby' | 'round' | 'reveal' | 'final'

export interface Guess {
  text: string
  similarity: number
  points: number
  player: string
  side: string
}

/** A team, or one player when teams are off. */
export interface Side {
  id: string
  name: string
  color: number
  score: number
  gained: number
  similarity: number
  members: string[]
  online: boolean
}

export interface Settings {
  rounds: number
  seconds: number
  bonus: number
  team_size: number
  reveal_seconds: number
  teams: boolean
}

export interface Round {
  number: number
  total: number
  stage: number
  stages: number
  words: number
  bonus: boolean
  author: string
  prompt: string | null
  highlights: (Guess & { label: string })[]
}

export interface Me {
  id: string
  name: string
  side: string
  captain: boolean
  guesses: Guess[]
  best: number
  sittingOut: boolean
  mates: { name: string; guess: Guess | null }[]
  prompt: { text: string; ready: boolean; failed: boolean; used: boolean } | null
}

export interface Game {
  code: string
  phase: Phase
  paused: boolean
  remaining: number
  duration: number
  settings: Settings
  deck: number
  takingPrompts: boolean
  bonusReady: number
  sides: Side[]
  players: { id: string; name: string; side: string; connected: boolean }[]
  round: Round | null
  awards: { title: string; player: string; detail: string }[]
  me?: Me
  joinUrl?: string
  /** performance.now() when the current phase runs out. Added on arrival. */
  endsAt: number
}
