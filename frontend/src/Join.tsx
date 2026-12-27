import { useEffect, useRef, useState, type FormEvent } from 'react'
import { hostKey, LOBBY, openLobby, savedSeat } from './live'
import { NAME_LENGTH, randomName } from './names'
import { Phone } from './Phone'
import { Wordmark } from './parts'
import { PracticePage } from './Tutorial'

const LAST_NAME = 'promptanary.name'
// Too small to be the screen everyone watches, so whoever creates a lobby here plays in it.
const small = matchMedia('(max-width: 700px), (max-height: 500px)').matches

export function Join({ linked }: { linked: string }) {
  const [code, setCode] = useState(linked.slice(0, 4))
  const [name, setName] = useState(localStorage.getItem(LAST_NAME) ?? '')
  const [seat, setSeat] = useState<{ code: string; name?: string } | null>(savedSeat(linked) ? { code: linked } : null)
  const [problem, setProblem] = useState('')
  const [learning, setLearning] = useState(false)
  const [asking, setAsking] = useState(linked.length !== 4) // for the code, when the link didn't have a working one
  const [opening, setOpening] = useState(false)
  const [isHost] = useState(() => Boolean(hostKey()))

  if (seat) return <Phone {...seat} onLeave={reason => { setSeat(null); setProblem(reason); setAsking(true) }} />

  if (learning) return <PracticePage onDone={() => setLearning(false)} />

  const sit = (code: string, name: string) => {
    localStorage.setItem(LAST_NAME, name)
    history.replaceState(null, '', `/${code}`)
    setCode(code)
    setProblem('')
    setSeat({ code, name })
  }

  const create = async () => {
    if (!small) {
      sessionStorage.removeItem(LOBBY)
      location.href = '/tv'
      return
    }
    const clean = name.trim()
    if (!clean) return setProblem('Type your name first.')
    setOpening(true)
    try {
      sit((await openLobby()).code, clean)
    } catch (error) {
      setProblem((error as Error).message)
    }
    setOpening(false)
  }

  const join = async (event: FormEvent) => {
    event.preventDefault()
    const clean = name.trim()
    if (!clean) return setProblem('Type your name first.')
    try {
      const reply = await fetch(`/api/rooms/${encodeURIComponent(code)}`)
      if (!reply.ok) {
        setAsking(true)
        return setProblem(reply.status === 404 ? `There's no lobby ${code}. Check the code with whoever opened it.` : (await reply.json()).detail)
      }
    } catch {
      return setProblem("Can't reach the game. Check your signal and try again.")
    }
    sit(code, clean)
  }

  return (
    <main className="join">
      <Wordmark />
      <p>An AI painted something. Guess what it was told to paint.</p>
      <form onSubmit={join}>
        {asking && (
          <label>
            Lobby code
            <input className="code" value={code} onChange={e => setCode(e.target.value.toUpperCase().replace(/[^A-Z]/g, ''))}
              maxLength={4} autoCapitalize="characters" autoComplete="off" autoCorrect="off" spellCheck={false} placeholder="ABCD" />
          </label>
        )}
        <div className="field">
          <label htmlFor="name">Your name</label>
          <input id="name" value={name} onChange={e => setName(e.target.value)} maxLength={NAME_LENGTH} autoComplete="given-name" enterKeyHint="go" autoFocus={!asking} />
          <Dice onRoll={setName} />
        </div>
        {problem && <p className="problem" role="alert">{problem}</p>}
        <button className="big" disabled={code.length !== 4 || !name.trim()}>Join {asking ? 'game' : code}</button>
        <button type="button" onClick={() => setLearning(true)}>How to play</button>
      </form>
      {asking && (
        <section className="create">
          <button className="big" onClick={create} disabled={opening}>{opening ? 'Opening…' : 'Create a lobby'}</button>
          <p>{small ? 'You play too, and get a code to share.' : 'This screen shows the pictures, and everyone joins on their phones.'}{isHost && ' Includes your own pictures.'}</p>
        </section>
      )}
      <a href="https://github.com/lennysgarage" target="_blank" rel="noreferrer">Made by lennysgarage</a>
    </main>
  )
}

const PIPS = [[4], [0, 8], [0, 4, 8], [0, 2, 6, 8], [0, 2, 4, 6, 8], [0, 2, 3, 5, 6, 8]]

/** Flicks through a few silly names and lands on one. */
function Dice({ onRoll }: { onRoll: (name: string) => void }) {
  const [face, setFace] = useState(4)
  const timer = useRef(0)
  useEffect(() => () => clearTimeout(timer.current), [])
  const roll = (left: number) => {
    clearTimeout(timer.current)
    setFace(n => (n + 1 + Math.floor(Math.random() * 5)) % 6)
    onRoll(randomName())
    if (left) timer.current = window.setTimeout(roll, 70, left - 1)
  }
  return (
    <button type="button" className="dice" aria-label="Random name" title="Random name"
      onClick={() => roll(matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 6)}>
      <svg viewBox="0 0 30 30" aria-hidden="true">
        <rect width="30" height="30" />
        {PIPS[face].map(n => <circle key={n} cx={7 + (n % 3) * 8} cy={7 + Math.floor(n / 3) * 8} r="2.8" />)}
      </svg>
    </button>
  )
}
