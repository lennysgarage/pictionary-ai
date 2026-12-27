import { useEffect, useRef, useState, type CSSProperties } from 'react'
import type { Game, Side } from './types'

const COLORS = ['#ff5a36', '#ffc21a', '#12b5a0', '#4b8dff', '#ff8fc7', '#b7e14b', '#b58cff', '#ff9f43', '#5fd3f3', '#e8637c', '#d9c7a0', '#6fcf7c']
export const sideColor = (n: number) => COLORS[n] ?? `hsl(${(n * 137.5) % 360} 70% 66%)`
export const tint = (side?: Side) => ({ '--side': side ? sideColor(side.color) : '#ffc21a' }) as CSSProperties

/** Ties share a place. */
export const rankOf = (game: Game, side?: Side) => (side ? 1 + game.sides.filter(s => s.score > side.score).length : 0)

/** At or above this, a guess counts as solved. */
export const NAILED = 90

export function heat(similarity: number): string {
  if (similarity >= NAILED) return 'Nailed it'
  if (similarity >= 70) return 'So close'
  if (similarity >= 50) return 'Getting warm'
  if (similarity >= 25) return 'Lukewarm'
  return 'Ice cold'
}

/** Counts down against the local clock, so it stays smooth between server updates. */
export function useCountdown(game: Game): { seconds: number; share: number } {
  const [, tick] = useState(0)
  const running = !game.paused && (game.phase === 'round' || game.phase === 'reveal')
  useEffect(() => {
    if (!running) return
    const timer = setInterval(() => tick(n => n + 1), 200)
    return () => clearInterval(timer)
  }, [running])
  const left = Math.max(0, game.paused ? game.remaining : game.endsAt - performance.now())
  return { seconds: Math.ceil(left / 1000), share: game.duration ? left / game.duration : 0 }
}

/** The mosaic. The next stage is loaded before it's shown, so the picture never blinks. */
export function Picture({ game }: { game: Game }) {
  const round = game.round!
  const src = `/api/rooms/${game.code}/picture/${round.number}/${round.stage}?game=${round.game}&ticket=${game.ticket}${game.me ? '&phone=1' : ''}`
  const [shown, setShown] = useState({ src: '', number: 0, game: 0, sharp: false })
  const latest = useRef(src)
  useEffect(() => {
    latest.current = src
    let tries = 0
    const load = () => {
      const image = new Image()
      image.onload = () => latest.current === src && setShown({ src, number: round.number, game: round.game, sharp: round.stage === round.stages - 1 })
      image.onerror = () => latest.current === src && tries++ < 4 && setTimeout(load, 400)
      image.src = src
    }
    load()
  }, [src, round.game, round.number, round.stage, round.stages])
  const current = shown.number === round.number && shown.game === round.game
  return (
    <div className="picture">
      {current && <img src={shown.src} alt={round.prompt ?? 'The mystery picture'} className={shown.sharp ? '' : 'mosaic'} draggable={false} />}
    </div>
  )
}

/** Someone's initials in a circle. */
export function Badge({ name }: { name: string }) {
  return <i className="badge" aria-hidden="true">{name.split(' ').slice(0, 2).map(word => [...word][0]).join('').toUpperCase()}</i>
}

/** People as bubbles. */
export function Who({ names, me }: { names: string[]; me?: string }) {
  return <span className="who">{names.map(name => <span key={name} className={`chip ${name === me ? 'me' : ''}`}><Badge name={name} />{name === me ? 'You' : name}</span>)}</span>
}

export function Wordmark() {
  return (
    <h1 className="wordmark" aria-label="Promptanary">
      <span aria-hidden="true" className="blocks">{Array.from({ length: 12 }, (_, i) => <i key={i} />)}</span>
      Promptanary
    </h1>
  )
}

export function Meter({ value }: { value: number }) {
  return <span className="meter" role="presentation"><span style={{ transform: `scaleX(${value / 100})` }} /></span>
}

export function Message({ title, children }: { title: string; children?: React.ReactNode }) {
  return <main className="message"><Wordmark /><h2>{title}</h2>{children}</main>
}
