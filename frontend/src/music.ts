import { useCallback, useEffect, useRef, useState } from 'react'
import type { Game } from './types'

/** The TV's music. Every mp3 in music/lobby and music/game is played, in a random order. */
export type Place = 'lobby' | 'game'
export type Music = Record<Place, boolean>

const FILES = import.meta.glob<string>('./music/*/*.mp3', { eager: true, query: '?url', import: 'default' })
const VOLUME: Record<Place, number> = { lobby: 0.8, game: 0.5 } // people talk over the game
const FADE = 700 // ms
const SAVED = 'promptanary.music'

function saved(): Music {
  try {
    return { lobby: true, game: true, ...JSON.parse(localStorage.getItem(SAVED) ?? '{}') }
  } catch {
    return { lobby: true, game: true }
  }
}

function shuffled<T>(list: T[]): T[] {
  return list.map(item => [Math.random(), item] as const).sort((a, b) => a[0] - b[0]).map(([, item]) => item)
}

function jukebox(place: Place, onBlocked: (blocked: boolean) => void) {
  const tracks = Object.keys(FILES).filter(path => path.startsWith(`./music/${place}/`)).map(path => FILES[path])
  const audio = new Audio()
  let queue: string[] = []
  let current = ''
  let wanted = false
  let misses = 0
  let fading = 0

  const next = () => {
    if (!queue.length) {
      queue = shuffled(tracks)
      if (queue[0] === current) queue.push(queue.shift()!) // not the same one twice in a row
    }
    current = queue.shift()!
    audio.src = current
  }
  const start = () => audio.play().then(
    () => onBlocked(false),
    (error: Error) => { if (wanted && error.name === 'NotAllowedError') onBlocked(true) },
  )
  const fade = (to: number, done?: () => void) => {
    clearInterval(fading)
    const from = audio.volume
    const began = performance.now()
    fading = window.setInterval(() => {
      const share = Math.min(1, (performance.now() - began) / FADE)
      audio.volume = from + (to - from) * share
      if (share === 1) {
        clearInterval(fading)
        done?.()
      }
    }, 40)
  }
  audio.onended = () => { misses = 0; next(); start() }
  audio.onerror = () => { // try another, but not forever if the server is gone
    if (wanted && ++misses < 4) setTimeout(() => { if (wanted) { next(); start() } }, 1500)
  }

  return {
    play() {
      if (!tracks.length) return
      wanted = true
      misses = 0
      if (!current || audio.error) next()
      if (audio.paused) audio.volume = 0
      start()
      fade(VOLUME[place])
    },
    stop() {
      wanted = false
      if (!audio.paused) fade(0, () => audio.pause())
    },
    close() {
      wanted = false
      clearInterval(fading)
      audio.pause()
      audio.onended = audio.onerror = null
      audio.removeAttribute('src')
    },
  }
}

export function useMusic(game: Game | null) {
  const [music, setMusic] = useState(saved)
  const [blocked, setBlocked] = useState(false) // browsers stay silent until someone clicks or types
  const boxes = useRef<Record<Place, ReturnType<typeof jukebox>> | null>(null)
  const place: Place = game?.phase === 'round' || game?.phase === 'reveal' ? 'game' : 'lobby'
  const playing = game && !game.paused && music[place] ? place : null

  useEffect(() => {
    boxes.current = { lobby: jukebox('lobby', setBlocked), game: jukebox('game', setBlocked) }
    return () => { boxes.current?.lobby.close(); boxes.current?.game.close() }
  }, [])

  useEffect(() => {
    if (playing !== 'lobby') boxes.current?.lobby.stop()
    if (playing !== 'game') boxes.current?.game.stop()
    if (playing) boxes.current?.[playing].play()
    else setBlocked(false)
  }, [playing])

  useEffect(() => {
    if (!blocked || !playing) return
    const retry = () => boxes.current?.[playing].play()
    addEventListener('click', retry)
    addEventListener('keydown', retry)
    return () => { removeEventListener('click', retry); removeEventListener('keydown', retry) }
  }, [blocked, playing])

  const change = useCallback((values: Partial<Music>) => setMusic(now => {
    const then = { ...now, ...values }
    localStorage.setItem(SAVED, JSON.stringify(then))
    return then
  }), [])
  /** For the screen that's up now. While it's blocked, the same click or key starts it instead. */
  const toggle = useCallback(() => { if (!blocked) change({ [place]: !music[place] }) }, [blocked, change, music, place])

  return { music, blocked, on: music[place] && !blocked, change, toggle }
}
