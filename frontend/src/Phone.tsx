import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useRoom } from './live'
import { Badge, heat, Message, Meter, Picture, rankOf, tint, useCountdown, Who } from './parts'
import { Practice } from './Tutorial'
import type { Game, Me, Side } from './types'

type Send = (type: string, extra?: object) => void
interface Props { game: Game; me: Me; side?: Side; send: Send }

export function Phone({ code, name, onLeave }: { code: string; name?: string; onLeave: (reason: string) => void }) {
  const { game, online, notice, gone, send } = useRoom(code, { role: 'player', name })
  useEffect(() => { if (gone !== null) onLeave(gone) }, [gone, onLeave])

  if (!game?.me) return <Message title="Finding your seat…" />
  const me = game.me
  const side = game.sides.find(s => s.id === me.side)
  const props = { game, me, side, send }
  return (
    <main className={`phone ${game.phase}`} style={tint(side)}>
      <header>
        <div>
          <strong>{me.name}</strong>
          {side && game.settings.teams && game.phase !== 'lobby' && <span>Team: {side.name}</span>}
        </div>
        <b>{(side?.score ?? 0).toLocaleString()}</b>
      </header>
      {!online && <p className="offline" role="status">Reconnecting. Your score is safe.</p>}
      {notice && <p className="notice" role="alert">{notice}</p>}
      {game.phase === 'lobby' && <Lobby {...props} />}
      {game.phase === 'round' && <Guessing key={game.round!.number} {...props} />}
      {game.phase === 'reveal' && <Reveal {...props} />}
      {game.phase === 'final' && <Final {...props} />}
    </main>
  )
}

/** Without a TV there's no code on the wall, so the phones show it. */
function Invite({ game }: { game: Game }) {
  const [copied, setCopied] = useState(false)
  const url = `${location.origin}/${game.code}`
  const share = async () => {
    try {
      if (navigator.share) return await navigator.share({ title: 'Promptanary', url })
      await navigator.clipboard.writeText(url)
      setCopied(true)
    } catch { /* they closed the share sheet */ }
  }
  return (
    <section className="card share">
      <h3>Get everyone in</h3>
      <p className="roomcode" aria-label="Lobby code">{game.code}</p>
      <p>{url.replace(/^https?:\/\//, '')}</p>
      {window.isSecureContext && <button onClick={share}>{copied ? 'Link copied' : 'Share the link'}</button>}
      <p role="status">{game.count === 1 ? "You're the only one here so far" : `${game.count} players are here`}</p>
    </section>
  )
}

function Lobby({ game, me, side, send }: Props) {
  const [learning, setLearning] = useState(false)
  // Starting the game takes the lobby away, and the practice round with it.
  if (learning) return <Practice teams={game.settings.teams} bonus={game.settings.bonus > 0} onDone={() => setLearning(false)} />
  return (
    <>
      <section className="hero">
        <h2>You're in</h2>
        <button onClick={() => setLearning(true)}>How to play</button>
      </section>
      {!game.tv && <Invite game={game} />}
      {game.settings.teams && side && <Team side={side} me={me} send={send} />}
      {game.settings.bonus > 0 && <WritePrompt game={game} me={me} send={send} />}
      {me.captain && (
        <section className="captain">
          <p>You joined first, so you can run the game from here too.</p>
          <div className="row">
            {game.settings.teams && <button onClick={() => send('shuffle')}>Shuffle teams</button>}
            <button className="solid" onClick={() => send('start')}>Start game</button>
          </div>
        </section>
      )}
    </>
  )
}

function Team({ side, me, send }: { side: Side; me: Me; send: Send }) {
  const [name, setName] = useState<string | null>(null)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (name?.trim()) send('rename', { text: name })
    setName(null)
  }
  return (
    <section className="card team">
      {name === null ? (
        <div className="title"><h3>{side.name}</h3><button onClick={() => setName(side.name)}>Rename</button></div>
      ) : (
        <form className="title" onSubmit={submit}>
          <input value={name} onChange={e => setName(e.target.value)} onFocus={e => e.target.select()} maxLength={20} autoFocus autoComplete="off" enterKeyHint="done" aria-label="Team name" />
          <button className="solid" disabled={!name.trim()}>Save</button>
        </form>
      )}
      <Who names={side.members} me={me.name} />
      {!me.mates.length && <p>Teammates will pop up here.</p>}
    </section>
  )
}

function WritePrompt({ game, me, send }: { game: Game; me: Me; send: Send }) {
  const [text, setText] = useState('')
  const [editing, setEditing] = useState(false)
  if (me.prompt && !editing) {
    return (
      <section className="card">
        <h3>Your bonus prompt</h3>
        <p className="quote">“{me.prompt.text}”</p>
        <p>{me.prompt.failed ? "That one didn't paint. Try another." : me.prompt.ready ? "It's painted. Don't tell anyone what you wrote." : 'Painting it now…'}</p>
        {game.takingPrompts && <button onClick={() => { setText(me.prompt!.text); setEditing(true) }}>Change it</button>}
      </section>
    )
  }
  if (!game.takingPrompts) return null
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!text.trim()) return
    send('prompt', { text })
    setEditing(false)
  }
  return (
    <form className="card" onSubmit={submit}>
      <h3>Write one for the bonus round</h3>
      <p>The AI paints it and everyone else guesses. The better they do, the more you score.</p>
      <input value={text} onChange={e => setText(e.target.value)} maxLength={90} aria-label="Your prompt" placeholder="a raccoon hosting a cooking show" enterKeyHint="send" autoComplete="off" />
      <button className="solid" disabled={text.trim().split(/\s+/).length < 2}>Paint it</button>
    </form>
  )
}

function Clock({ game }: { game: Game }) {
  const { seconds, share } = useCountdown(game)
  return (
    <div className={`clock ${seconds <= 10 ? 'late' : ''}`}>
      <span>{game.paused ? 'Paused' : seconds}</span>
      <i style={{ transform: `scaleX(${share})` }} />
    </div>
  )
}

function Guessing({ game, me, send }: Props) {
  const [text, setText] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const round = game.round!
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!text.trim()) return
    send('guess', { text })
    setText('')
    input.current?.focus()
  }
  const guesses = [...me.guesses].reverse()
  return (
    <>
      <Clock game={game} />
      <Picture game={game} />
      <p className="hint">{round.bonus ? `${round.author} wrote this one. Double points. ` : ''}{round.words} words</p>
      {me.sittingOut ? (
        <section className="card"><h3>This one's yours</h3><p>Sit back and look innocent. You score whatever everyone else averages.</p></section>
      ) : (
        <>
          <form className="guess" onSubmit={submit}>
            <input ref={input} value={text} onChange={e => setText(e.target.value)} maxLength={90} autoFocus autoComplete="off" enterKeyHint="send" aria-label="Your guess" placeholder="What's the prompt?" disabled={game.paused} />
            <button className="solid" disabled={!text.trim() || game.paused}>Guess</button>
          </form>
          <ul className="guesses" aria-live="polite">
            {guesses.map((g, i) => (
              <li key={me.guesses.length - i + g.text}><span>{g.text}</span><b>{g.similarity}%</b><Meter value={g.similarity} />{i === 0 && <em>{heat(g.similarity)}</em>}</li>
            ))}
            {me.mates.filter(m => m.guess).map(m => (
              <li key={m.name} className="mate"><span><Badge name={m.name} />{m.name}: {m.guess!.text}</span><b>{m.guess!.similarity}%</b><Meter value={m.guess!.similarity} /></li>
            ))}
          </ul>
        </>
      )}
      {me.captain && <CaptainBar game={game} send={send} />}
    </>
  )
}

function CaptainBar({ game, send }: { game: Game; send: Send }) {
  return (
    <div className="row quiet">
      <button onClick={() => send('pause', { on: !game.paused })}>{game.paused ? 'Resume' : 'Pause'}</button>
      <button onClick={() => send('skip')}>{game.phase === 'round' ? 'End round' : 'Next round'}</button>
    </div>
  )
}

function Reveal({ game, me, side, send }: Props) {
  const round = game.round!
  return (
    <>
      <section className="hero">
        <p>It was</p>
        <h2 className="answer">{round.prompt}</h2>
      </section>
      <Picture game={game} />
      <dl className="tally">
        <div><dt>{me.sittingOut ? 'Earned' : 'This round'}</dt><dd>+{side?.gained ?? 0}</dd></div>
        <div><dt>Place</dt><dd>{rankOf(game, side)} of {game.sides.length}</dd></div>
      </dl>
      {me.captain && <CaptainBar game={game} send={send} />}
    </>
  )
}

function Final({ game, me, side, send }: Props) {
  const rank = rankOf(game, side)
  const tied = game.sides.filter(s => s.score === side?.score).length > 1
  const mine = game.awards.filter(a => a.player === me.name)
  return (
    <>
      <section className="hero">
        <h2>{rank === 1 ? (tied ? 'You tied for first' : 'You won') : `You came ${ordinal(rank)}`}</h2>
        <p>{(side?.score ?? 0).toLocaleString()} points, against {game.sides.length - 1} other {game.settings.teams ? 'teams' : 'players'}</p>
      </section>
      {mine.map(a => <section className="card" key={a.title}><h3>{a.title}</h3><p>{a.detail}</p></section>)}
      {me.captain && <button className="solid big" onClick={() => send('again')}>Back to the lobby</button>}
    </>
  )
}

export function ordinal(n: number) {
  const tail = n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] ?? 'th'
  return `${n}${tail}`
}
