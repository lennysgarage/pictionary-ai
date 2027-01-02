import { useEffect, useRef, useState, type FormEvent } from 'react'
import blur0 from './duck/0.webp'
import blur1 from './duck/1.webp'
import blur2 from './duck/2.webp'
import blur3 from './duck/3.webp'
import sharp from './duck/4.webp'
import { heat, Meter, NAILED, tint } from './parts'

// Not in the deck, so learning spoils nothing. The server scores practice guesses against the same prompt.
const PROMPT = 'a duck wearing a top hat'
const STAGES = [blur0, blur1, blur2, blur3, sharp]

function Duck({ stage }: { stage: number }) {
  useEffect(() => { for (const src of STAGES) new Image().src = src }, [])
  const last = stage === STAGES.length - 1
  return <div className="picture"><img src={STAGES[stage]} alt={last ? PROMPT : 'The practice picture'} className={last ? '' : 'mosaic'} draggable={false} /></div>
}

interface Rules { teams: boolean; bonus: boolean; onDone: () => void }

/** One practice round on a phone, with real scores. */
export function Practice({ teams, bonus, onDone }: Rules) {
  const [stage, setStage] = useState(0)
  const [over, setOver] = useState(false)
  const [text, setText] = useState('')
  const [guesses, setGuesses] = useState<{ text: string; similarity: number }[]>([])
  const [problem, setProblem] = useState('')
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (stage === STAGES.length - 1) return
    const timer = setTimeout(() => setStage(stage + 1), 4000)
    return () => clearTimeout(timer)
  }, [stage])

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const guess = text.trim()
    if (!guess) return
    setText('')
    setProblem('')
    input.current?.focus()
    try {
      const reply = await fetch('/api/practice', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: guess }) })
      if (!reply.ok) throw new Error(reply.statusText)
      const { similarity } = await reply.json()
      setGuesses(all => [{ text: guess, similarity }, ...all])
    } catch {
      setProblem("That guess didn't get scored. Try it again.")
    }
  }

  if (over) {
    return (
      <>
        <section className="lesson"><p>It was</p><h2>{PROMPT}</h2></section>
        <Duck stage={STAGES.length - 1} />
        <ul className="card facts">
          <li>Guess as often as you like. {teams ? "Your team's best guess" : 'Your best guess'} counts.</li>
          <li>The earlier you get it, the more it's worth.</li>
          {bonus && <li>Write your own prompt before the game, and it could be the bonus round.</li>}
        </ul>
        <button className="solid big" onClick={onDone}>Got it</button>
      </>
    )
  }
  const nailed = guesses.some(g => g.similarity >= NAILED)
  return (
    <>
      <section className="lesson">
        <h2>Practice round</h2>
        <p>An AI painted this. Guess what it was told to paint. The picture gets sharper as you go.</p>
      </section>
      <Duck stage={stage} />
      <p className="hint">{PROMPT.split(' ').length} words</p>
      {!nailed && (
        <form className="guess" onSubmit={submit}>
          <input ref={input} value={text} onChange={e => setText(e.target.value)} maxLength={90} autoComplete="off" enterKeyHint="send" aria-label="Your guess" placeholder="What's the prompt?" />
          <button className="solid" disabled={!text.trim()}>Guess</button>
        </form>
      )}
      {problem && <p className="notice" role="alert">{problem}</p>}
      <ul className="guesses" aria-live="polite">
        {guesses.map((g, i) => (
          <li key={guesses.length - i}><span>{g.text}</span><b>{g.similarity}%</b><Meter value={g.similarity} />{i === 0 && <em>{heat(g.similarity)}</em>}</li>
        ))}
      </ul>
      <div className="row quiet">
        <button className={nailed ? 'solid' : ''} onClick={() => setOver(true)}>Show the answer</button>
        <button onClick={onDone}>Close</button>
      </div>
    </>
  )
}

/** Practice before joining, when there's no team colour or header to sit under. */
export function PracticePage({ onDone }: { onDone: () => void }) {
  return <main className="phone" style={tint()}><Practice teams={false} bonus onDone={onDone} /></main>
}

interface Scene { seconds: number; stages: number[]; say: string; guess?: string; score?: number; writes?: string }
const TYPING_STARTS = 1.2
const PER_LETTER = 0.08

const script = (teams: boolean, bonus: boolean): Scene[] => [
  { seconds: 3.5, stages: [0], say: 'An AI painted something.' },
  { seconds: 6, stages: [1], say: 'Guess what it was told to paint. Type it on your phone.', guess: 'a bird in a hat', score: 60 },
  { seconds: 6.5, stages: [2, 3], say: `Keep guessing. Your ${teams ? "team's " : ''}best one counts.`, guess: 'duck in a top hat', score: 91 },
  { seconds: 4, stages: [3], say: "Early guesses score more, so don't wait." },
  { seconds: 4, stages: [4], say: `It was “${PROMPT}”.` },
  ...(bonus ? [{ seconds: 6, stages: [4], say: 'Write a prompt too. It could be the bonus round.', writes: 'a raccoon on a game show' }] : []),
]

/** The same lesson playing by itself on the TV. Everything on screen follows from the time. */
export function Demo({ teams, bonus, onDone }: Rules) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [time, setTime] = useState(0)
  const scenes = script(teams, bonus)
  const total = scenes.reduce((sum, s) => sum + s.seconds, 0)

  useEffect(() => { dialog.current?.showModal() }, [])
  useEffect(() => {
    const started = performance.now()
    const timer = setInterval(() => {
      const now = (performance.now() - started) / 1000
      setTime(now)
      if (now >= total) dialog.current?.close()
    }, 50)
    return () => clearInterval(timer)
  }, [total])

  let index = 0
  let into = time
  while (index < scenes.length - 1 && into >= scenes[index].seconds) into -= scenes[index++].seconds
  const scene = scenes[index]
  const letters = Math.max(0, Math.floor((into - TYPING_STARTS) / PER_LETTER))
  const typing = scene.writes ?? scene.guess ?? ''
  const sent = !!scene.guess && letters > typing.length + 4
  const guesses = scenes.slice(0, sent ? index + 1 : index).filter(s => s.guess).reverse()

  return (
    <dialog ref={dialog} className="tv round demo" onClose={onDone} aria-label="How to play">
      <Duck stage={scene.stages[Math.min(scene.stages.length - 1, Math.floor((into / scene.seconds) * scene.stages.length))]} />
      <section className="side">
        <header><span>How to play</span><button onClick={() => dialog.current?.close()}>Skip</button></header>
        <div className="bar"><i style={{ transform: `scaleX(${Math.min(1, time / total)})` }} /></div>
        <h2 aria-live="polite">{scene.say}</h2>
        <div className="handset" style={tint()} aria-hidden="true">
          <strong>{scene.writes ? 'Write one for the bonus round' : 'Your phone'}</strong>
          <p className="typed"><span>{sent ? '' : typing.slice(0, letters)}<i /></span><b>{scene.writes ? 'Paint it' : 'Guess'}</b></p>
          {!scene.writes && (
            <ul className="guesses">
              {guesses.map((g, i) => <li key={g.guess}><span>{g.guess}</span><b>{g.score}%</b><Meter value={g.score!} />{i === 0 && <em>{heat(g.score!)}</em>}</li>)}
            </ul>
          )}
        </div>
      </section>
    </dialog>
  )
}
