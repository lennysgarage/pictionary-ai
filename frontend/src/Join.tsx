import { useEffect, useRef, useState, type FormEvent } from 'react'
import { savedSeat } from './live'
import { NAME_LENGTH, randomName } from './names'
import { Phone } from './Phone'
import { Wordmark } from './parts'
import { PracticePage } from './Tutorial'

const LAST_NAME = 'promptanary.name'

export function Join({ linked }: { linked: string }) {
  const [code, setCode] = useState(linked.slice(0, 4))
  const [name, setName] = useState(localStorage.getItem(LAST_NAME) ?? '')
  const [seat, setSeat] = useState<{ code: string; name?: string } | null>(savedSeat(linked) ? { code: linked } : null)
  const [problem, setProblem] = useState('')
  const [learning, setLearning] = useState(false)

  if (seat) return <Phone {...seat} onLeave={reason => { setSeat(null); setProblem(reason) }} />

  if (learning) return <PracticePage onDone={() => setLearning(false)} />

  const join = async (event: FormEvent) => {
    event.preventDefault()
    const clean = name.trim()
    if (!clean) return setProblem('Type your name first.')
    try {
      const reply = await fetch(`/api/rooms/${encodeURIComponent(code)}`)
      if (!reply.ok) return setProblem(`There's no room ${code}. Check the code on the TV.`)
    } catch {
      return setProblem("Can't reach the game. Check your signal and try again.")
    }
    localStorage.setItem(LAST_NAME, clean)
    history.replaceState(null, '', `/${code}`)
    setProblem('')
    setSeat({ code, name: clean })
  }

  return (
    <main className="join">
      <Wordmark />
      <p>An AI painted something. Guess what it was told to paint.</p>
      <form onSubmit={join}>
        {linked.length !== 4 && (
          <label>
            Room code
            <input className="code" value={code} onChange={e => setCode(e.target.value.toUpperCase().replace(/[^A-Z]/g, ''))}
              maxLength={4} autoCapitalize="characters" autoComplete="off" autoCorrect="off" spellCheck={false} placeholder="ABCD" />
          </label>
        )}
        <div className="field">
          <label htmlFor="name">Your name</label>
          <input id="name" value={name} onChange={e => setName(e.target.value)} maxLength={NAME_LENGTH} autoComplete="given-name" enterKeyHint="go" autoFocus={linked.length === 4} />
          <Dice onRoll={setName} />
        </div>
        {problem && <p className="problem" role="alert">{problem}</p>}
        <button className="big" disabled={code.length !== 4 || !name.trim()}>Join {linked.length === 4 ? linked : 'game'}</button>
        <button type="button" onClick={() => setLearning(true)}>How to play</button>
      </form>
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
