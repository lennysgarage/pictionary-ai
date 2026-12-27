import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { hostKey } from './live'
import { Message } from './parts'

interface Card { id: string; played: number; prompt: string; custom: boolean; status: string; seed: number; has_image: boolean; photo: boolean; change: string }
interface Guest { id: string; prompt: string; author: string; at: number; played: number; in_deck: boolean }
interface DeckState { cards: Card[]; guests: Guest[]; online: boolean; waiting: number; error: string }

const TABS = [
  ['review', 'To check'], ['approved', 'In the game'], ['custom', 'Yours'], ['other', 'Not painted'], ['rejected', 'Left out'],
] as const
type Tab = (typeof TABS)[number][0]
type Call = (path?: string, method?: string, body?: object) => Promise<boolean>

const inTab = (card: Card, tab: Tab) =>
  tab === 'custom' ? card.custom : tab === 'other' ? ['new', 'failed', 'painting'].includes(card.status) : card.status === tab

const OFFLINE = "Can't reach the game server."

export default function Deck() {
  const [key] = useState(hostKey)
  const [deck, setDeck] = useState<DeckState | null>(null)
  const [problem, setProblem] = useState('')
  const [tab, setTab] = useState<Tab | 'guests' | null>(null)
  const [text, setText] = useState('')

  const call = useCallback(async (path = '', method = 'GET', body?: object) => {
    try {
      const reply = await fetch(`/api/deck${path}`, { method, headers: { 'X-Host-Key': key, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
      const answer = await reply.json()
      if (reply.ok) {
        setDeck(answer)
        if (method !== 'GET') setProblem('')
        return true
      }
      setProblem(reply.status === 403 ? 'Open the deck link that the launcher printed. It has the host key in it.' : typeof answer.detail === 'string' ? answer.detail : `The server said no (${reply.status}).`)
    } catch {
      setProblem(OFFLINE)
    }
    return false
  }, [key])

  useEffect(() => {
    const refresh = async () => { if (await call()) setProblem(now => (now === OFFLINE ? '' : now)) }
    refresh()
    const timer = setInterval(refresh, 2500)
    return () => clearInterval(timer)
  }, [call])

  if (!deck) return <Message title={problem ? "Can't open the deck" : 'Opening the deck…'}>{problem && <p>{problem}</p>}</Message>

  const count = (t: Tab) => deck.cards.filter(c => inTab(c, t)).length
  const current = tab ?? (count('review') ? 'review' : 'approved')
  const cards = current === 'guests' ? [] : deck.cards.filter(c => inTab(c, current))
  const add = (event: FormEvent) => {
    event.preventDefault()
    const prompts = text.split('\n').map(p => p.trim()).filter(Boolean)
    if (!prompts.length) return
    call('', 'POST', { prompts })
    setText('')
    setTab('custom')
  }

  const played = deck.cards.filter(card => card.played).length

  return (
    <main className="deck">
      <header>
        <h1>The deck</h1>
        <p>{deck.waiting ? `Painting, ${deck.waiting} to go` : deck.online ? 'The image model is ready' : "The image model isn't running, so nothing new can be painted"}{deck.error && `. Last problem: ${deck.error}`}</p>
        {problem && <p className="problem" role="alert">{problem}</p>}
      </header>
      <div className="adders">
      <form onSubmit={add}>
        <label htmlFor="prompts">Add your inside jokes, one per line. They stay on this computer.</label>
        <textarea id="prompts" rows={4} value={text} onChange={e => setText(e.target.value)} placeholder={'a goose stealing a birthday cake\ntwo raccoons arguing over a parking spot'} />
        <div className="row">
          <button className="solid" disabled={!text.trim()}>Add and paint</button>
          {count('other') > 0 && <button type="button" onClick={() => call('/paint-missing', 'POST')}>Paint {count('other')} missing</button>}
        </div>
      </form>
      <PhotoForm call={call} onAdded={() => setTab('custom')} />
      </div>
      <nav>{TABS.map(([id, label]) => <button key={id} aria-pressed={current === id} onClick={() => setTab(id)}>{label} {count(id)}</button>)}
        <button aria-pressed={current === 'guests'} onClick={() => setTab('guests')}>Guest pictures {deck.guests.length}</button>
        {played > 0 && <button className="reset" onClick={() => confirm(`Count the ${played} played pictures as unplayed? Nothing gets deleted.`) && call('/reset-played', 'POST')}>Reset {played} played</button>}
      </nav>
      {current === 'guests' ? <Guests guests={deck.guests} hostKey={key} call={call} /> : !cards.length && <p>Nothing here.</p>}
      <ul>
        {cards.map(card => (
          <li key={card.id}>
            {card.has_image ? <img loading="lazy" src={`/api/deck/${card.id}/picture?key=${encodeURIComponent(key)}&v=${card.seed}`} alt="" className={card.status === 'painting' ? 'busy' : ''} /> : <div className="blank">{card.status === 'painting' ? 'Painting…' : card.status === 'failed' ? "Didn't paint" : 'Not painted yet'}</div>}
            {card.photo ? <Change card={card} call={call} /> : <p>{card.prompt}</p>}
            <div className="row">
              {card.has_image && card.status !== 'approved' && <button className="solid" onClick={() => call(`/${card.id}`, 'PUT', { status: 'approved' })}>Use it</button>}
              {!card.photo && <button onClick={() => call(`/${card.id}/repaint`, 'POST')} disabled={card.status === 'painting'}>{card.has_image ? 'Repaint' : 'Paint'}</button>}
              {card.custom ? <button onClick={() => (!card.photo || confirm('Delete this photo for good?')) && call(`/${card.id}`, 'DELETE')}>Delete</button>
                : card.status !== 'rejected' && <button onClick={() => call(`/${card.id}`, 'PUT', { status: 'rejected' })}>Leave out</button>}
            </div>
          </li>
        ))}
      </ul>
    </main>
  )
}

/** Shrinks a photo in the browser, which also turns iPhone photos into JPGs where the browser can open them. */
async function shrink(file: Blob): Promise<string> {
  const image = await createImageBitmap(file)
  const scale = Math.min(1, 1600 / Math.max(image.width, image.height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(image.width * scale)
  canvas.height = Math.round(image.height * scale)
  canvas.getContext('2d')!.drawImage(image, 0, 0, canvas.width, canvas.height)
  return canvas.toDataURL('image/jpeg', 0.92)
}

const canDrop = (data: DataTransfer) => data.types.includes('Files') || data.types.includes('text/uri-list')

/** What was dragged here: a file, or the address of a picture on another site. */
function dropped(data: DataTransfer): File | string {
  if (data.files[0]) return data.files[0]
  const page = new DOMParser().parseFromString(data.getData('text/html'), 'text/html')
  return page.querySelector('img')?.getAttribute('src') || data.getData('text/uri-list').split(/\r?\n/).find(line => line && !line.startsWith('#')) || ''
}

/** An instruction is optional, but a letter or two isn't one. */
const tooShort = (change: string) => change.trim().length > 0 && change.trim().length < 3

/** The model can't work out an edit from the caption alone, so it gets its own instruction. */
function PhotoForm({ call, onAdded }: { call: Call; onAdded: () => void }) {
  const [photo, setPhoto] = useState('')
  const [added, setAdded] = useState(0) // a new file box after each photo
  const [caption, setCaption] = useState('')
  const [change, setChange] = useState('')
  const [problem, setProblem] = useState('')
  const [over, setOver] = useState(false)
  const pick = useCallback(async (file?: File) => {
    if (!file) return
    setProblem('')
    try {
      setPhoto(await shrink(file))
    } catch {
      setPhoto('')
      setProblem("This browser can't open that photo. Save it as a JPG or PNG first.")
    }
  }, [])
  const fetchPhoto = useCallback(async (url: string) => {
    setProblem('')
    try {
      const reply = await fetch(url, { credentials: 'omit', referrerPolicy: 'no-referrer' })
      if (!reply.ok) throw new Error(`${reply.status}`)
      setPhoto(await shrink(await reply.blob()))
    } catch {
      setPhoto('')
      setProblem("That site didn't hand over the photo. Open the photo so it fills the page and drag it again, or right-click it, choose Copy image, and press Ctrl+V here.")
    }
  }, [])
  // The whole page takes drops, so a near miss doesn't open the photo in place of the deck.
  useEffect(() => {
    const listening = new AbortController()
    const on = <K extends keyof WindowEventMap>(name: K, act: (event: WindowEventMap[K]) => void) =>
      window.addEventListener(name, act, { signal: listening.signal })
    let ours = false // one of the deck's own pictures is being dragged
    on('dragstart', () => { ours = true })
    on('dragend', () => { ours = false })
    on('dragover', event => {
      if (ours || !event.dataTransfer || !canDrop(event.dataTransfer)) return
      event.preventDefault()
      setOver(true)
    })
    on('dragleave', event => { if (!event.relatedTarget) setOver(false) })
    on('drop', event => {
      setOver(false)
      if (ours || !event.dataTransfer || !canDrop(event.dataTransfer)) return
      event.preventDefault()
      const found = dropped(event.dataTransfer)
      if (typeof found === 'string') fetchPhoto(found)
      else pick(found)
    })
    on('paste', event => {
      const file = event.clipboardData?.files[0]
      if (!file || event.clipboardData?.types.includes('text/plain')) return
      event.preventDefault()
      pick(file)
    })
    return () => listening.abort()
  }, [pick, fetchPhoto])
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!(await call('/photos', 'POST', { caption, change, photo: photo.split(',')[1] }))) return
    setAdded(n => n + 1)
    setPhoto('')
    setCaption('')
    setChange('')
    onAdded()
  }
  return (
    <form onSubmit={submit}>
      <label htmlFor="photo">Or add a photo or a finished picture. It stays on this computer too.</label>
      <div className={over ? 'photo over' : 'photo'}>
        {photo && <img src={photo} alt="The photo you picked" />}
        <div>
          <input key={added} id="photo" type="file" accept="image/*" onChange={e => pick(e.target.files?.[0])} />
          <small>Or drag one here from a folder or another tab, like Google Photos. Pasting a copied image works too.</small>
        </div>
      </div>
      {problem && <p className="problem" role="alert">{problem}</p>}
      {photo && (
        <>
          <label htmlFor="caption">What people have to guess</label>
          <input id="caption" value={caption} onChange={e => setCaption(e.target.value)} maxLength={90} placeholder="the boys playing mahjong" autoComplete="off" />
          <label htmlFor="change">What the AI should change (optional)</label>
          <input id="change" value={change} onChange={e => setChange(e.target.value)} maxLength={300} placeholder="Replace the poker table and chips with a mahjong table covered in tiles" autoComplete="off" />
          <small>Leave this empty to use the picture as it is. Otherwise, say exactly what to swap. It doesn't know anyone by name, so to change one person, use a photo of just them.</small>
          <div className="row"><button className="solid" disabled={caption.trim().length < 3 || tooShort(change)}>{change.trim() ? 'Add and paint' : 'Add to the game'}</button></div>
        </>
      )}
    </form>
  )
}

function Change({ card, call }: { card: Card; call: Call }) {
  const [caption, setCaption] = useState(card.prompt)
  const [change, setChange] = useState(card.change)
  const short = caption.trim().length < 3 || tooShort(change)
  const edited = caption.trim() !== card.prompt || change.trim() !== card.change
  const save = () => call(`/${card.id}/words`, 'PUT', { caption, change })
  // The old id still works after a new caption, so the repaint can follow the save.
  const repaint = async () => { if (!edited || (await save())) call(`/${card.id}/repaint`, 'POST') }
  return (
    <form onSubmit={event => { event.preventDefault(); save() }}>
      <label htmlFor={`caption-${card.id}`}>What people have to guess</label>
      <input id={`caption-${card.id}`} value={caption} onChange={e => setCaption(e.target.value)} maxLength={90} autoComplete="off" />
      <label htmlFor={`change-${card.id}`}>What the AI should change</label>
      <textarea id={`change-${card.id}`} rows={2} value={change} onChange={e => setChange(e.target.value)} maxLength={300} />
      <div className="row">
        <button disabled={short || !edited}>Save</button>
        <button type="button" onClick={repaint} disabled={short || !change.trim() || card.status === 'painting'}>{card.change ? 'Paint again' : 'Paint'}</button>
      </div>
    </form>
  )
}

/** What guests wrote for the bonus rounds. The host plays too, so anything that hasn't
    been played stays covered until they ask to see it. */
function Guests({ guests, hostKey, call }: { guests: Guest[]; hostKey: string; call: Call }) {
  const [peeked, setPeeked] = useState<string[]>([])
  if (!guests.length) return <p>When guests write bonus prompts, their pictures show up here.</p>
  return (
    <ul>
      {guests.map(guest => {
        const src = `/api/deck/${guest.id}/picture?key=${encodeURIComponent(hostKey)}`
        const by = [guest.author && `By ${guest.author}`, new Date(guest.at * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })].filter(Boolean).join(', ')
        if (!guest.played && !peeked.includes(guest.id)) {
          return (
            <li key={guest.id}>
              <div className="blank">Not played yet</div>
              <p>Hidden so it doesn't spoil the bonus round<small>{by}</small></p>
              <div className="row"><button onClick={() => setPeeked(ids => [...ids, guest.id])}>Show it anyway</button></div>
            </li>
          )
        }
        return (
          <li key={guest.id}>
            <a href={src} target="_blank" rel="noreferrer" title="Open full size"><img loading="lazy" src={src} alt={guest.prompt || 'A guest picture'} /></a>
            <p>{guest.prompt || 'The prompt for this one wasn\'t saved'}<small>{by}</small></p>
            <div className="row">
              {guest.in_deck ? <button disabled>In the deck</button> : guest.prompt && <button className="solid" onClick={() => call(`/guests/${guest.id}/keep`, 'POST')}>Add to the deck</button>}
              <button onClick={() => confirm('Delete this picture for good?') && call(`/guests/${guest.id}`, 'DELETE')}>Delete</button>
            </div>
          </li>
        )
      })}
    </ul>
  )
}
