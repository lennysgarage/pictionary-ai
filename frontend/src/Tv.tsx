import { useCallback, useEffect, useRef, useState } from 'react'
import { LOBBY, openLobby, savedLobby, useRoom, type Lobby as Opened } from './live'
import { useMusic } from './music'
import { Badge, Message, Meter, Picture, rankOf, tint, useCountdown, Who, Wordmark } from './parts'
import { ordinal } from './Phone'
import { Demo } from './Tutorial'
import type { Game, Settings, Side } from './types'

type Send = (type: string, extra?: object) => void
type Sound = ReturnType<typeof useMusic>
export default function Tv() {
  const [lobby, setLobby] = useState(savedLobby)
  const [problem, setProblem] = useState('')
  const reopen = useCallback(() => { sessionStorage.removeItem(LOBBY); setLobby(null) }, [])

  useEffect(() => {
    if (lobby || problem) return
    let stale = false
    openLobby().then(opened => {
      if (stale) return
      sessionStorage.setItem(LOBBY, JSON.stringify(opened))
      setLobby(opened)
    }, (error: Error) => !stale && setProblem(error.message))
    return () => { stale = true }
  }, [lobby, problem])

  if (problem) return <Message title="No lobby yet"><p>{problem}</p><button onClick={() => setProblem('')}>Try again</button></Message>
  if (!lobby) return <Message title="Opening a lobby…" />
  return <Stage key={lobby.code} lobby={lobby} onGone={reopen} />
}

function Stage({ lobby, onGone }: { lobby: Opened; onGone: () => void }) {
  const { game, online, notice, gone, send } = useRoom(lobby.code, { role: 'tv', key: lobby.key })
  const sound = useMusic(game)
  const { toggle } = sound
  useEffect(() => { if (gone !== null) onGone() }, [gone, onGone])
  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement) return
      if (event.key === 'f') document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()
      if (event.key === ' ' && game && game.phase !== 'lobby') { event.preventDefault(); send('pause', { on: !game.paused }) }
      if (event.key === 'ArrowRight') send('skip')
      if (event.key === 'm' && !event.repeat) toggle()
    }
    addEventListener('keydown', press)
    return () => removeEventListener('keydown', press)
  }, [game, send, toggle])

  if (!game) return <Message title="Opening a lobby…" />
  return (
    <main className={`tv ${game.phase}`}>
      {(notice || !online) && <p className="notice" role="alert">{online ? notice : 'Lost the game server. Reconnecting…'}</p>}
      {game.phase === 'lobby' && <Lobby game={game} send={send} sound={sound} />}
      {(game.phase === 'round' || game.phase === 'reveal') && <Play game={game} send={send} sound={sound} />}
      {game.phase === 'final' && <Final game={game} send={send} sound={sound} />}
    </main>
  )
}

function Lobby({ game, send, sound }: { game: Game; send: Send; sound: Sound }) {
  const { settings, players } = game
  const [demo, setDemo] = useState(false)
  const set = (values: Partial<Settings>) => send('settings', { values })
  return (
    <>
      <section className="invite">
        <Wordmark />
        <img className="qr" src={`/api/qr/${game.code}?ticket=${game.ticket}&to=${encodeURIComponent(game.joinUrl ?? '')}`} alt={`QR code for ${game.joinUrl}`} />
        <p><JoinLink url={game.joinUrl ?? ''} label="Scan to join, or go to" /></p>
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
          {!game.general && (
            <label>Pictures
              <select value={settings.own ? 'own' : 'all'} onChange={e => set({ own: e.target.value === 'own' })}>
                <option value="all">All</option>
                <option value="own">Only ours</option>
              </select>
            </label>
          )}
          <label>Rounds<Pick value={settings.rounds} options={[3, 5, 8, 10, 12, 15]} onPick={rounds => set({ rounds })} /></label>
          <label>Seconds<Pick value={settings.seconds} options={[30, 45, 60, 90]} onPick={seconds => set({ seconds })} /></label>
          {!game.general && <label>Bonus rounds<Pick value={settings.bonus} options={[0, 1, 2, 3, 5]} onPick={bonus => set({ bonus })} /></label>}
          <label>Teams of<Pick value={settings.teams ? settings.team_size : 1} options={[1, 2, 3, 4]} onPick={n => set(n === 1 ? { teams: false } : { teams: true, team_size: n })} /></label>
          <MusicPick sound={sound} />
          {settings.teams && <button onClick={() => send('shuffle')}>Shuffle teams</button>}
          <button onClick={() => setDemo(true)}>How to play</button>
          <NewLobby game={game} send={send} />
          <button className="solid" disabled={!players.length || !game.deck} onClick={() => send('start')}>Start game</button>
        </div>
        <p className="small">
          {game.deck ? `${game.deck} ${settings.own ? 'of our own ' : ''}${game.deck === 1 ? 'picture' : 'pictures'} ${game.general ? 'in the general deck' : 'ready'}`
            : settings.own ? 'None of our own pictures are approved yet' : 'No pictures approved yet'}
          {settings.bonus > 0 && `, ${game.bonusReady} guest ${game.bonusReady === 1 ? 'prompt' : 'prompts'} painted`}. F for full screen, space to pause, → to skip, M for music.
          {(sound.music.lobby || sound.music.game) && <> Music by <a href="https://incompetech.com" target="_blank" rel="noreferrer">Kevin MacLeod</a>, <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a>.</>}
        </p>
      </section>
      {demo && <Demo teams={settings.teams} bonus={settings.bonus > 0} onDone={() => setDemo(false)} />}
    </>
  )
}

/** Clicking or highlighting the address copies the whole link. */
function JoinLink({ url, label }: { url: string; label: string }) {
  const [said, setSaid] = useState('')
  const text = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!said) return
    const timer = setTimeout(() => setSaid(''), 2500)
    return () => clearTimeout(timer)
  }, [said])
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url)
      setSaid('Link copied:')
    } catch { // the browser said no, so leave it highlighted
      if (text.current) getSelection()?.selectAllChildren(text.current)
      setSaid('Press Ctrl+C to copy:')
    }
  }
  return (
    <>
      <span role="status">{said || label}</span>{' '}
      <button ref={text} className="joinlink" title="Copy the link"
        onPointerDown={event => event.button === 0 && addEventListener('pointerup', copy, { once: true })} // highlighting often ends outside the link
        onDragStart={event => event.preventDefault()}
        onClick={event => event.detail === 0 && copy()}>{/* from the keyboard */}
        {url.replace(/^https?:\/\//, '')}
      </button>
    </>
  )
}

/** Closes this lobby for everyone, and the page opens a fresh one. "Play again" keeps the players. */
function NewLobby({ game, send }: { game: Game; send: Send }) {
  const ask = `Open a new lobby? ${game.count === 1 ? 'The player here has' : `All ${game.count} players here have`} to join again with the new code.`
  return <button onClick={() => (!game.count || confirm(ask)) && send('close')}>New lobby</button>
}

/** This screen only, so it's remembered here and not in the lobby's settings. */
function MusicPick({ sound: { music, blocked, change } }: { sound: Sound }) {
  const value = music.lobby ? (music.game ? 'on' : 'lobby') : music.game ? 'game' : 'off'
  return (
    <label>{blocked ? 'Click for music' : 'Music'}
      <select value={value} onChange={({ target: { value: v } }) => change({ lobby: v === 'on' || v === 'lobby', game: v === 'on' || v === 'game' })}>
        <option value="on">On</option>
        <option value="lobby">Lobby only</option>
        <option value="game">Game only</option>
        <option value="off">Off</option>
      </select>
    </label>
  )
}

function Mute({ sound: { on, toggle } }: { sound: Sound }) {
  const label = on ? 'Turn the music off' : 'Turn the music on'
  return (
    <button className="mute" aria-label={label} title={`${label} (M)`} onClick={toggle}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <polygon points="3,9 7,9 12,5 12,19 7,15 3,15" />
        <path d={on ? 'M16 9a4.5 4.5 0 0 1 0 6M18.5 6a9 9 0 0 1 0 12' : 'M16 9.5l5 5M21 9.5l-5 5'} />
      </svg>
    </button>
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

function Play({ game, send, sound }: { game: Game; send: Send; sound: Sound }) {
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
          <span>{round.bonus ? 'Bonus round' : `Round ${round.number} of ${round.total}`}{!game.paused && <Mute sound={sound} />}</span>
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
          <span><JoinLink url={game.joinUrl ?? ''} label="Join at" /></span>
          <button onClick={() => send('pause', { on: !game.paused })}>{game.paused ? 'Resume' : 'Pause'}</button>
          <button onClick={() => send('skip')}>{reveal ? 'Next' : 'End round'}</button>
        </footer>
      </section>
    </>
  )
}

function Final({ game, send, sound }: { game: Game; send: Send; sound: Sound }) {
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
        <footer><button className="solid" onClick={() => send('again')}>Play again</button><NewLobby game={game} send={send} /><Mute sound={sound} /></footer>
      </section>
    </>
  )
}
