import { useEffect, useRef, useState, type CSSProperties } from 'react'
import type { Game, Settings, Side } from './types'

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

/** People as bubbles, each in their own colour with `sides`. With `onPick`, everyone but you is a button. */
export function Who({ names, me, sides, onPick }: { names: string[]; me?: string; sides?: Side[]; onPick?: (name: string) => void }) {
  return (
    <span className="who">
      {names.map(name => {
        const style = sides && tint(sides.find(s => s.members.includes(name)))
        const label = <><Badge name={name} />{name === me ? 'You' : name}</>
        return onPick && name !== me
          ? <button key={name} type="button" className="chip" style={style} title={`Remove ${name}`} onClick={() => onPick(name)}>{label}</button>
          : <span key={name} className={`chip ${name === me ? 'me' : ''}`} style={style}>{label}</span>
      })}
    </span>
  )
}

/** What whoever runs the lobby can change before the game. */
export function GameOptions({ game, set }: { game: Game; set: (values: Partial<Settings>) => void }) {
  const { settings, general } = game
  return (
    <>
      {!general && (
        <label>Pictures
          <select value={settings.own ? 'own' : 'all'} onChange={e => set({ own: e.target.value === 'own' })}>
            <option value="all">All</option>
            <option value="own">Only ours</option>
          </select>
        </label>
      )}
      <label>Rounds<Pick value={settings.rounds} options={[3, 5, 8, 10, 12, 15]} onPick={rounds => set({ rounds })} /></label>
      <label>Seconds<Pick value={settings.seconds} options={[30, 45, 60, 90]} onPick={seconds => set({ seconds })} /></label>
      {!general && <label>Bonus rounds<Pick value={settings.bonus} options={[0, 1, 2, 3, 5]} onPick={bonus => set({ bonus })} /></label>}
      <label>Teams
        <select value={settings.teams ? settings.team_size : 0} onChange={e => set(e.target.value === '0' ? { teams: false } : { teams: true, team_size: Number(e.target.value) })}>
          <option value={0}>None</option>
          {[2, 3, 4].map(n => <option key={n} value={n}>{n} each</option>)}
        </select>
      </label>
    </>
  )
}

function Pick({ value, options, onPick }: { value: number; options: number[]; onPick: (n: number) => void }) {
  const all = options.includes(value) ? options : [...options, value].sort((a, b) => a - b)
  return <select value={value} onChange={e => onPick(Number(e.target.value))}>{all.map(n => <option key={n} value={n}>{n}</option>)}</select>
}

/** Where to type a lobby code. */
export function CodeInput({ value, onChange }: { value: string; onChange: (code: string) => void }) {
  return (
    <input id="code" className="code" value={value} onChange={e => onChange(e.target.value.toUpperCase().replace(/[^A-Z]/g, ''))}
      maxLength={4} autoCapitalize="characters" autoComplete="off" autoCorrect="off" spellCheck={false} placeholder="ABCD" enterKeyHint="go" />
  )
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
