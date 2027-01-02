import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useRoom } from './live'
import { Badge, GameOptions, heat, Message, Meter, Picture, rankOf, tint, useCountdown, Who, Wordmark } from './parts'
import { Practice } from './Tutorial'
import type { Game, Me, Side } from './types'

type Send = (type: string, extra?: object) => void
interface Props { game: Game; me: Me; side?: Side; send: Send }

/** A player's own screen, on a phone or a computer. `lobbyKey` is what makes whoever created the lobby its host. */
export function Phone({ code, name, lobbyKey, onLeave }: { code: string; name?: string; lobbyKey?: string; onLeave: (reason: string) => void }) {
  const { game, online, notice, gone, send } = useRoom(code, { role: 'player', name, key: lobbyKey })
  useEffect(() => { if (gone !== null) onLeave(gone) }, [gone, onLeave])

  if (!game?.me) return <Message title="Finding your seat…" />
  if (game.solo && game.phase === 'lobby') return <Message title="Picking some pictures…" /> // it starts by itself
  const me = game.me
  const side = game.sides.find(s => s.id === me.side)
  const props = { game, me, side, send }
  const playing = game.phase === 'round' || game.phase === 'reveal'
  const leave = () => (game.phase === 'final' || game.count === 1 || confirm('Leave this lobby?')) && send('leave')
  return (
    <main className={`phone ${game.phase}`} style={tint(side)}>
      <header>
        <div>
          <strong>{me.name}</strong>
          {side && game.settings.teams && game.phase !== 'lobby' && <span>Team: {side.name}</span>}
        </div>
        {playing ? <b>{(side?.score ?? 0).toLocaleString()}</b> : <button className="leave" onClick={leave}>Leave</button>}
      </header>
      {!online && <p className="offline" role="status">Reconnecting. Your score is safe.</p>}
      {notice && <p className="notice" role="alert">{notice}</p>}
      {game.phase === 'lobby' && <Lobby {...props} />}
      {game.phase === 'round' && <Guessing key={game.round!.number} {...props} />}
      {game.phase === 'reveal' && <Reveal {...props} />}
      {game.phase === 'final' && (game.solo ? <SoloFinal {...props} /> : <Final {...props} />)}
    </main>
  )
}

/** Without a TV there's no code on the wall, so the players' screens show it. */
function Invite({ game, me }: { game: Game; me: Me }) {
  const [copied, setCopied] = useState(false)
  const [showing, setShowing] = useState(false)
  const url = game.joinUrl
  const sheet = 'share' in navigator && matchMedia('(pointer: coarse)').matches // computers have one too, but there a link is handier
  const share = async () => {
    try {
      if (sheet) return await navigator.share({ title: 'Promptanary', url })
      await navigator.clipboard.writeText(url)
      setCopied(true)
    } catch { /* they closed the share sheet */ }
  }
  return (
    <section className="card share">
      <Wordmark />
      <img className="qr" loading="lazy" src={`/api/qr/${game.code}?ticket=${game.ticket}&to=${encodeURIComponent(url)}`} alt={`QR code for ${url}`} />
      <div>
        <h3>Get everyone in</h3>
        <p className="roomcode" aria-label="Lobby code">{game.code}</p>
        <p>{url.replace(/^https?:\/\//, '')}</p>
      </div>
      <div className="row">
        {window.isSecureContext && <button onClick={share}>{copied ? 'Link copied' : sheet ? 'Share the link' : 'Copy link'}</button>}
        {me.host && <button onClick={() => setShowing(true)}>Show on a TV</button>}
      </div>
      {showing && <ShowOnTv game={game} onDone={() => setShowing(false)} />}
    </section>
  )
}

function ShowOnTv({ game, onDone }: { game: Game; onDone: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])
  const open = () => {
    window.open(`/tv/${game.code}`, 'promptanary-tv', 'popup,width=1280,height=720')
    dialog.current?.close()
  }
  return (
    <dialog ref={dialog} className="showtv" onClose={onDone} aria-labelledby="showtv">
      <h2 id="showtv">Show on a TV</h2>
      <p>You keep your seat and the controls. The TV only shows the game.</p>
      {!matchMedia('(pointer: coarse)').matches && (
        <section>
          <h3>This computer is plugged into it</h3>
          <p>Drag the new window over, then press F for full screen.</p>
          <button className="solid" onClick={open}>Open TV window</button>
        </section>
      )}
      <section>
        <h3>The TV has its own browser</h3>
        <p>Go to <b>{game.joinUrl.replace(/^https?:\/\//, '').replace(/[^/]*$/, 'tv')}</b> and type <b className="roomcode">{game.code}</b></p>
      </section>
      <button onClick={() => dialog.current?.close()}>Close</button>
    </dialog>
  )
}

function Lobby({ game, me, side, send }: Props) {
  const [learning, setLearning] = useState(false)
  // Starting the game takes the lobby away, and the practice round with it.
  if (learning) return <Practice teams={game.settings.teams} bonus={game.settings.bonus > 0} onDone={() => setLearning(false)} />
  const { teams } = game.settings
  const everyone = !game.tv || me.host // otherwise the TV has the list
  const remove = me.host ? (name: string) => {
    const player = game.players.find(p => p.name === name)
    if (player && confirm(`Remove ${name}?`)) send('kick', { id: player.id })
  } : undefined
  return (
    <>
      <section className="hero">
        <h2>You're in</h2>
        <p role="status">{game.count === 1 ? "You're the only one here so far" : `${game.count} players are here`}</p>
        <button onClick={() => setLearning(true)}>How to play</button>
      </section>
      {everyone && <Invite game={game} me={me} />}
      {teams && side && <Team side={side} me={me} send={send} onPick={remove} />}
      {everyone && teams && game.sides.length > 1 && (
        <div className="others">
          {game.sides.filter(s => s !== side).map(s => (
            <section key={s.id} className="card team" style={tint(s)}><h3>{s.name}</h3><Who names={s.members} onPick={remove} /></section>
          ))}
        </div>
      )}
      {everyone && !teams && <section className="card team"><h3>Players</h3><Who names={game.sides.flatMap(s => s.members)} me={me.name} sides={game.sides} onPick={remove} /></section>}
      {game.settings.bonus > 0 && <WritePrompt game={game} me={me} send={send} />}
      {me.captain ? (
        <>
          {me.host ? <section className="options"><GameOptions game={game} set={values => send('settings', { values })} /></section>
            : <p>You joined first, so you can run the game from here too.</p>}
          <div className="row start">
            {teams && <button onClick={() => send('shuffle')}>Shuffle teams</button>}
            <button className="solid" onClick={() => send('start')}>Start game</button>
          </div>
        </>
      ) : <p className="waiting">The host starts the game.</p>}
    </>
  )
}

function Team({ side, me, send, onPick }: { side: Side; me: Me; send: Send; onPick?: (name: string) => void }) {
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
      <Who names={side.members} me={me.name} onPick={onPick} />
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
      <p className="hint"><span>{round.bonus ? `${round.author} wrote this one. Double points.` : `Round ${round.number} of ${round.total}`}</span><span>{round.words} words</span></p>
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

/** Everyone's scores, for when there's no TV to look at. */
function Standings({ game, side }: { game: Game; side?: Side }) {
  return (
    <ol className={`standings ${game.sides.length > 9 ? 'many' : ''}`} aria-label="Scores">
      {game.sides.map(s => (
        <li key={s.id} style={tint(s)} className={s === side ? 'mine' : ''}>
          <i>{rankOf(game, s)}</i><span>{s.name}</span>{game.phase === 'reveal' && <em>+{s.gained}</em>}<b>{s.score.toLocaleString()}</b>
        </li>
      ))}
    </ol>
  )
}

function CaptainBar({ game, send }: { game: Game; send: Send }) {
  return (
    <div className="row quiet">
      <button onClick={() => send('pause', { on: !game.paused })}>{game.paused ? 'Resume' : 'Pause'}</button>
      <button onClick={() => send('skip')}>{game.phase === 'round' ? 'End round' : 'Next'}</button>
      {game.solo && <button onClick={() => confirm('Quit this game?') && send('leave')}>Quit</button>}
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
      {(game.tv || game.sides.length === 1 || game.sides.length > 6) && ( // in a long list it's hard to find yourself
        <dl className="tally">
          <div><dt>{me.sittingOut ? 'Earned' : 'This round'}</dt><dd>+{side?.gained ?? 0}</dd></div>
          {game.sides.length === 1 ? <div><dt>Best guess</dt><dd>{me.best}%</dd></div>
            : <div><dt>Place</dt><dd>{rankOf(game, side)} of {game.sides.length}</dd></div>}
        </dl>
      )}
      {!game.tv && game.sides.length > 1 && <Standings game={game} side={side} />}
      {!game.tv && !game.solo && round.highlights.length > 0 && (
        <section className="card">{round.highlights.map(h => <p key={h.label}><b>{h.label}</b> {h.player}: “{h.text}” {h.similarity}%</p>)}</section>
      )}
      {me.captain && <CaptainBar game={game} send={send} />}
    </>
  )
}

function Final({ game, me, side, send }: Props) {
  const rank = rankOf(game, side)
  const tied = game.sides.filter(s => s.score === side?.score).length > 1
  const others = game.sides.length - 1
  const awards = game.tv ? game.awards.filter(a => a.player === me.name) : game.awards
  return (
    <>
      <section className="hero">
        <h2>{!others ? 'Game over' : rank === 1 ? (tied ? 'You tied for first' : 'You won') : `You came ${ordinal(rank)}`}</h2>
        <p>{(side?.score ?? 0).toLocaleString()} points{others > 0 && `, against ${others} other ${game.settings.teams ? 'team' : 'player'}${others === 1 ? '' : 's'}`}</p>
      </section>
      {!game.tv && others > 0 && <Standings game={game} side={side} />}
      {awards.map(a => <section className="card" key={a.title}><h3>{a.title}{!game.tv && `: ${a.player}`}</h3><p>{a.detail}</p></section>)}
      {me.captain && <button className="solid big" onClick={() => send('again')}>Back to the lobby</button>}
    </>
  )
}

function SoloFinal({ game, side, send }: Props) {
  const best = game.awards.find(a => a.title === 'Mind reader')
  return (
    <>
      <section className="hero">
        <p>Your score</p>
        <h2>{(side?.score ?? 0).toLocaleString()} points</h2>
      </section>
      {best && <section className="card"><h3>Your best guess</h3><p>{best.detail}</p></section>}
      <section className="card">
        <h3>More fun with people</h3>
        <p>Turn this into a lobby and bring friends in.</p>
        <button onClick={() => send('invite')}>Invite friends</button>
      </section>
      <button className="solid big" onClick={() => send('again')}>Play again</button>
    </>
  )
}

export function ordinal(n: number) {
  const tail = n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] ?? 'th'
  return `${n}${tail}`
}
