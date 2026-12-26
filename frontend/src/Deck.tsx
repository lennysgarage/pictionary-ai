import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { hostKey } from './live'
import { Message } from './parts'

interface Card { id: string; prompt: string; custom: boolean; status: string; seed: number; has_image: boolean }
interface DeckState { cards: Card[]; online: boolean; waiting: number; error: string }

const TABS = [
  ['review', 'To check'], ['approved', 'In the game'], ['custom', 'Yours'], ['other', 'Not painted'], ['rejected', 'Left out'],
] as const
type Tab = (typeof TABS)[number][0]

const inTab = (card: Card, tab: Tab) =>
  tab === 'custom' ? card.custom : tab === 'other' ? ['new', 'failed', 'painting'].includes(card.status) : card.status === tab

export default function Deck() {
  const [key] = useState(hostKey)
  const [deck, setDeck] = useState<DeckState | null>(null)
  const [problem, setProblem] = useState('')
  const [tab, setTab] = useState<Tab | null>(null)
  const [text, setText] = useState('')

  const call = useCallback(async (path = '', method = 'GET', body?: object) => {
    try {
      const reply = await fetch(`/api/deck${path}`, { method, headers: { 'X-Host-Key': key, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
      if (!reply.ok) return setProblem(reply.status === 403 ? 'Open the deck link that the launcher printed. It has the host key in it.' : `The server said no (${reply.status}).`)
      setDeck(await reply.json())
      setProblem('')
    } catch {
      setProblem("Can't reach the game server.")
    }
  }, [key])

  useEffect(() => {
    call()
    const timer = setInterval(call, 2500)
    return () => clearInterval(timer)
  }, [call])

  if (!deck) return <Message title={problem ? "Can't open the deck" : 'Opening the deck…'}>{problem && <p>{problem}</p>}</Message>

  const count = (t: Tab) => deck.cards.filter(c => inTab(c, t)).length
  const current = tab ?? (count('review') ? 'review' : 'approved')
  const cards = deck.cards.filter(c => inTab(c, current))
  const add = (event: FormEvent) => {
    event.preventDefault()
    const prompts = text.split('\n').map(p => p.trim()).filter(Boolean)
    if (!prompts.length) return
    call('', 'POST', { prompts })
    setText('')
    setTab('custom')
  }

  return (
    <main className="deck">
      <header>
        <h1>The deck</h1>
        <p>{deck.waiting ? `Painting, ${deck.waiting} to go` : deck.online ? 'The image model is ready' : "The image model isn't running, so nothing new can be painted"}{deck.error && `. Last problem: ${deck.error}`}</p>
        {problem && <p className="problem" role="alert">{problem}</p>}
      </header>
      <form onSubmit={add}>
        <label htmlFor="prompts">Add your inside jokes, one per line. They stay on this computer.</label>
        <textarea id="prompts" rows={4} value={text} onChange={e => setText(e.target.value)} placeholder={'a goose stealing a birthday cake\ntwo raccoons arguing over a parking spot'} />
        <div className="row">
          <button className="solid" disabled={!text.trim()}>Add and paint</button>
          {count('other') > 0 && <button type="button" onClick={() => call('/paint-missing', 'POST')}>Paint {count('other')} missing</button>}
        </div>
      </form>
      <nav>{TABS.map(([id, label]) => <button key={id} aria-pressed={current === id} onClick={() => setTab(id)}>{label} {count(id)}</button>)}</nav>
      {!cards.length && <p>Nothing here.</p>}
      <ul>
        {cards.map(card => (
          <li key={card.id}>
            {card.has_image ? <img loading="lazy" src={`/api/deck/${card.id}/picture?key=${encodeURIComponent(key)}&v=${card.seed}`} alt="" className={card.status === 'painting' ? 'busy' : ''} /> : <div className="blank">{card.status === 'painting' ? 'Painting…' : card.status === 'failed' ? "Didn't paint" : 'Not painted yet'}</div>}
            <p>{card.prompt}</p>
            <div className="row">
              {card.has_image && card.status !== 'approved' && <button className="solid" onClick={() => call(`/${card.id}`, 'PUT', { status: 'approved' })}>Use it</button>}
              <button onClick={() => call(`/${card.id}/repaint`, 'POST')} disabled={card.status === 'painting'}>{card.has_image ? 'Repaint' : 'Paint'}</button>
              {card.custom ? <button onClick={() => call(`/${card.id}`, 'DELETE')}>Delete</button>
                : card.status !== 'rejected' && <button onClick={() => call(`/${card.id}`, 'PUT', { status: 'rejected' })}>Leave out</button>}
            </div>
          </li>
        ))}
      </ul>
    </main>
  )
}
