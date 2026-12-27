import { useEffect, useState } from 'react'
import { hostKey, useRoom } from './live'
import { Badge, Message, Meter, Picture, rankOf, tint, useCountdown, Who, Wordmark } from './parts'
import { ordinal } from './Phone'
import { Demo } from './Tutorial'
import type { Game, Settings, Side } from './types'

type Send = (type: string, extra?: object) => void
const ROOM = 'promptanary.tv'

export default function Tv() {
  const [key] = useState(hostKey)
  const [code, setCode] = useState(sessionStorage.getItem(ROOM) ?? '')
  const [problem, setProblem] = useState('')

  useEffect(() => {
    if (code) return
    let stale = false
    fetch('/api/rooms', { method: 'POST', headers: { 'X-Host-Key': key } })
      .then(async reply => {
        if (stale) return
        if (!reply.ok) return setProblem(reply.status === 403 ? 'Open the TV link that the launcher printed. It has the host key in it.' : "The game server didn't answer properly.")
        const room = await reply.json()
        sessionStorage.setItem(ROOM, room.code)
        setCode(room.code)
      })
      .catch(() => !stale && setProblem("Can't reach the game server."))
    return () => { stale = true }
  }, [code, key])

  if (problem) return <Message title="This screen can't host yet"><p>{problem}</p></Message>
  if (!code) return <Message title="Opening a room…" />
  return <Stage key={code} code={code} hostKey={key} onGone={() => { sessionStorage.removeItem(ROOM); setCode('') }} />
}

function Stage({ code, hostKey, onGone }: { code: string; hostKey: string; onGone: () => void }) {
  const { game, online, notice, gone, send } = useRoom(code, { role: 'tv', key: hostKey })
  useEffect(() => { if (gone !== null) onGone() }, [gone, onGone])
  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement) return
      if (event.key === 'f') document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()
      if (event.key === ' ' && game && game.phase !== 'lobby') { event.preventDefault(); send('pause', { on: !game.paused }) }
      if (event.key === 'ArrowRight') send('skip')
    }
    addEventListener('keydown', press)
    return () => removeEventListener('keydown', press)
  }, [game, send])

  if (!game) return <Message title="Opening a room…" />
  return (
    <main className={`tv ${game.phase}`}>
      {(notice || !online) && <p className="notice" role="alert">{online ? notice : 'Lost the game server. Reconnecting…'}</p>}
      {game.phase === 'lobby' && <Lobby game={game} send={send} />}
      {(game.phase === 'round' || game.phase === 'reveal') && <Play game={game} send={send} />}
      {game.phase === 'final' && <Final game={game} send={send} />}
    </main>
  )
}

function Lobby({ game, send }: { game: Game; send: Send }) {
  const { settings, players } = game
  const [demo, setDemo] = useState(false)
  const set = (values: Partial<Settings>) => send('settings', { values })
  const shortUrl = (game.joinUrl ?? '').replace(/^https?:\/\//, '')
  return (
    <>
      <section className="invite">
        <Wordmark />
        <img className="qr" src={`/api/qr/${game.code}?${encodeURIComponent(game.joinUrl ?? '')}`} alt={`QR code for ${shortUrl}`} />
        <p>Scan to join, or go to <b>{shortUrl}</b></p>
        <p className="roomcode" aria-label="Room code">{game.code}</p>
      </section>
      <section className="crowd">
        <h2>{players.length ? `${players.length} ${players.length === 1 ? 'player' : 'players'}` : 'Waiting for the first player'}</h2>
        <ul className={`teams ${game.sides.length > 12 ? 'many crammed' : game.sides.length > 4 ? 'many' : ''}`}>
          {game.sides.map(side => (
            <li key={side.id} style={tint(side)}>
              {settings.teams && <strong>{side.name}</strong>}
              {players.filter(p => p.side === side.id).map(p => (
                <button key={p.id} className={`chip ${p.connected ? '' : 'away'}`} title={`Remove ${p.name}`} onClick={() => confirm(`Remove ${p.name}?`) && send('kick', { id: p.id })}><Badge name={p.name} />{p.name}</button>
              ))}
            </li>
          ))}
        </ul>
        <div className="controls">
          <label>Rounds<Pick value={settings.rounds} options={[3, 5, 8, 10, 12, 15]} onPick={rounds => set({ rounds })} /></label>
          <label>Seconds<Pick value={settings.seconds} options={[30, 45, 60, 90]} onPick={seconds => set({ seconds })} /></label>
          <label>Bonus rounds<Pick value={settings.bonus} options={[0, 1, 2, 3, 5]} onPick={bonus => set({ bonus })} /></label>
          <label>Teams of<Pick value={settings.teams ? settings.team_size : 1} options={[1, 2, 3, 4]} onPick={n => set(n === 1 ? { teams: false } : { teams: true, team_size: n })} /></label>
          {settings.teams && <button onClick={() => send('shuffle')}>Shuffle teams</button>}
          <button onClick={() => setDemo(true)}>How to play</button>
          <button className="solid" disabled={!players.length || !game.deck} onClick={() => send('start')}>Start game</button>
        </div>
        <p className="small">
          {game.deck ? `${game.deck} pictures ready` : 'No pictures approved yet'}
          {settings.bonus > 0 && `, ${game.bonusReady} guest ${game.bonusReady === 1 ? 'prompt' : 'prompts'} painted`}. F for full screen, space to pause, → to skip.
        </p>
      </section>
      {demo && <Demo teams={settings.teams} bonus={settings.bonus > 0} onDone={() => setDemo(false)} />}
    </>
  )
}

function Pick({ value, options, onPick }: { value: number; options: number[]; onPick: (n: number) => void }) {
  const all = options.includes(value) ? options : [...options, value].sort((a, b) => a - b)
  return <select value={value} onChange={e => onPick(Number(e.target.value))}>{all.map(n => <option key={n} value={n}>{n === 1 && options[0] === 1 ? '1 (no teams)' : n}</option>)}</select>
}

/** A team with its players underneath, since people look for their own name. */
function SideName({ side, players, short }: { side: Side; players: boolean; short?: boolean }) {
  return <><span>{side.name}</span>{players && (short ? <span className="who">{side.members.map(name => <Badge key={name} name={name} />)}</span> : <Who names={side.members} />)}</>
}

function Play({ game, send }: { game: Game; send: Send }) {
  const round = game.round!
  const reveal = game.phase === 'reveal'
  const { seconds, share } = useCountdown(game)
  // Live progress during the round, standings at the reveal.
  const players = game.settings.teams && game.sides.length <= 10 // more than that and teams fall off the bottom
  const short = reveal || (round.bonus && game.sides.length > 6)
  const sides = reveal ? game.sides : [...game.sides].sort((a, b) => b.similarity - a.similarity)
  return (
    <>
      <Picture game={game} />
      <section className="side">
        <header>
          <span>{round.bonus ? 'Bonus round' : `Round ${round.number} of ${round.total}`}</span>
          <span className={`count ${!reveal && seconds <= 10 ? 'late' : ''}`}>{game.paused ? 'Paused' : seconds}</span>
        </header>
        <div className="bar"><i style={{ transform: `scaleX(${share})` }} /></div>
        {reveal ? (
          <div className="answer">
            <p>The prompt was</p>
            <h2>{round.prompt}</h2>
            {round.highlights.map(h => <p key={h.label} className="highlight"><b>{h.label}</b> {h.player}: “{h.text}” {h.similarity}%</p>)}
          </div>
        ) : (
          <div className="ask">
            <h2>{round.bonus ? `${round.author} wrote this one` : 'What was the prompt?'}</h2>
            <p>{round.words} words{round.bonus && ', double points'}</p>
          </div>
        )}
        <ol className={`board ${sides.length > 10 ? 'many crammed' : sides.length > (reveal ? 3 : 4) ? 'many' : ''}`}>
          {sides.map(side => (
            <li key={side.id} style={tint(side)} className={side.online ? '' : 'away'}>
              <SideName side={side} players={players} short={short} />
              {reveal ? <><em>{side.gained > 0 && `+${side.gained}`}</em><b>{side.score.toLocaleString()}</b></> : <><Meter value={side.similarity} /><b>{side.similarity || ''}{side.similarity > 0 && '%'}</b></>}
            </li>
          ))}
        </ol>
        <footer>
          <span>Join at <b>{(game.joinUrl ?? '').replace(/^https?:\/\//, '')}</b></span>
          <button onClick={() => send('pause', { on: !game.paused })}>{game.paused ? 'Resume' : 'Pause'}</button>
          <button onClick={() => send('skip')}>{reveal ? 'Next' : 'End round'}</button>
        </footer>
      </section>
    </>
  )
}

function Final({ game, send }: { game: Game; send: Send }) {
  const [first, ...rest] = game.sides
  const longest = Math.max(...(first?.name ?? '').split(' ').map(word => word.length))
  return (
    <>
      <section className="winner" style={tint(first)}>
        <p>{rest[0]?.score === first?.score ? 'Tied for first' : game.settings.teams ? 'Winning team' : 'Winner'}</p>
        <h1 style={{ fontSize: `calc(var(--u) * ${Math.min(7, 43 / longest)})` }}>{first?.name}</h1>
        {game.settings.teams && <Who names={first?.members ?? []} />}
        <p className="score">{first?.score.toLocaleString()}</p>
      </section>
      <section className="side">
        <ol className={`board ${rest.length > 4 ? 'many' : ''}`}>
          {rest.map(side => <li key={side.id} style={tint(side)}><i>{ordinal(rankOf(game, side))}</i><SideName side={side} players={game.settings.teams && rest.length <= 8} /><b>{side.score.toLocaleString()}</b></li>)}
        </ol>
        <dl className="awards">
          {game.awards.map(a => <div key={a.title}><dt>{a.title}</dt><dd><b>{a.player}</b> {a.detail}</dd></div>)}
        </dl>
        <footer><button className="solid" onClick={() => send('again')}>Play again</button></footer>
      </section>
    </>
  )
}
