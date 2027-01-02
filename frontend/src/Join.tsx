import { useEffect, useRef, useState, type FormEvent } from 'react'
import { findLobby, hostKey, LOBBY, openLobby, savedSeat } from './live'
import { NAME_LENGTH, randomName } from './names'
import { CodeInput, Wordmark } from './parts'
import { Phone } from './Phone'
import { PracticePage } from './Tutorial'

const LAST_NAME = 'promptanary.name'
interface Seat { code: string; name?: string; lobbyKey?: string }

export function Join({ linked }: { linked: string }) {
  const [code, setCode] = useState(linked.slice(0, 4))
  const [name, setName] = useState(localStorage.getItem(LAST_NAME) ?? '')
  const [seat, setSeat] = useState<Seat | null>(savedSeat(linked) ? { code: linked } : null)
  const [problem, setProblem] = useState('')
  const [learning, setLearning] = useState(false)
  const [home, setHome] = useState(linked.length !== 4) // a link with a working code only asks for a name
  const [busy, setBusy] = useState<'' | 'lobby' | 'solo' | 'join'>('')
  useEffect(() => { hostKey() }, []) // saves the key if the link had one

  const leave = (reason: string) => {
    setSeat(null)
    setProblem(reason)
    setHome(true)
    if (reason) return
    setCode('') // they left on purpose
    history.replaceState(null, '', '/')
  }
  if (seat) return <Phone {...seat} onLeave={leave} />

  if (learning) return <PracticePage onDone={() => setLearning(false)} />

  /** Takes a seat in the lobby `find` comes back with, or says why not. */
  const sit = async (doing: typeof busy, clean: string, find: () => Promise<{ code: string; key?: string }>) => {
    if (busy) return
    if (!clean) return setProblem('Type your name first.')
    setBusy(doing)
    setProblem('')
    try {
      const lobby = await find()
      localStorage.setItem(LAST_NAME, clean)
      setName(clean)
      setCode(lobby.code)
      history.replaceState(null, '', `/${lobby.code}`)
      setSeat({ code: lobby.code, name: clean, lobbyKey: lobby.key })
    } catch (error) {
      setProblem((error as Error).message)
      setHome(true)
    }
    setBusy('')
  }
  const create = () => sit('lobby', name.trim(), () => openLobby())
  const solo = () => sit('solo', name.trim() || randomName(), () => openLobby(true))
  const join = () => code.length === 4 ? sit('join', name.trim(), async () => { await findLobby(code); return { code } }) : setProblem('Type the 4-letter code first.')
  const on = (act: () => void) => (event: FormEvent) => { event.preventDefault(); act() }

  return (
    <main className="join">
      <Wordmark />
      <p>An AI painted something. Guess what it was told to paint.</p>
      <form onSubmit={on(home ? create : join)}>
        <div className="field">
          <label htmlFor="name">Your name</label>
          <input id="name" value={name} onChange={e => setName(e.target.value)} maxLength={NAME_LENGTH} autoComplete="given-name" enterKeyHint="go" autoFocus={!home} />
          <Dice onRoll={setName} />
        </div>
        {problem && <p className="problem" role="alert">{problem}</p>}
        {home ? (
          <>
            <button className="big main">{busy === 'lobby' ? 'Opening…' : 'Create a lobby'}</button>
            <button type="button" className="big" onClick={solo}>{busy === 'solo' ? 'Opening…' : 'Play solo'}</button>
          </>
        ) : <button className="big main" disabled={!name.trim()}>Join {code}</button>}
      </form>
      {home && (
        <form className="more" onSubmit={on(join)}>
          <div className="field">
            <label htmlFor="code">Have a code?</label>
            <CodeInput value={code} onChange={setCode} />
            <button className="solid">Join</button>
          </div>
        </form>
      )}
      <nav>
        <button type="button" onClick={() => setLearning(true)}>How to play</button>
        {home && <a href="/tv" onClick={() => sessionStorage.removeItem(LOBBY)}>Use this screen as the TV</a>}
        <a href="https://github.com/lennysgarage" target="_blank" rel="noreferrer">Made by lennysgarage</a>
      </nav>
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
