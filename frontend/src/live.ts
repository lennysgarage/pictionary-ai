import { useCallback, useEffect, useRef, useState } from 'react'
import type { Game } from './types'

type Hello = { role: 'tv'; key: string } | { role: 'player'; name?: string }

const seatKey = (code: string) => `promptanary.seat.${code}`
export const savedSeat = (code: string) => localStorage.getItem(seatKey(code)) ?? ''

/** The host key arrives once in the link the launcher prints, then lives in this browser. */
export function hostKey(): string {
  const url = new URL(location.href)
  const key = url.searchParams.get('key')
  if (key) {
    localStorage.setItem('promptanary.key', key)
    url.searchParams.delete('key')
    history.replaceState(null, '', url)
  }
  return localStorage.getItem('promptanary.key') ?? ''
}

/** Stays connected to a room. The server sends the whole game every time, so catching up
    after a locked phone or a dropped connection is just reconnecting. */
export function useRoom(code: string, hello: Hello | null) {
  const [game, setGame] = useState<Game | null>(null)
  const [online, setOnline] = useState(false)
  const [notice, setNotice] = useState('')
  const [gone, setGone] = useState<string | null>(null)
  const socket = useRef<WebSocket | null>(null)
  const helloKey = hello ? JSON.stringify(hello) : ''

  useEffect(() => {
    if (!helloKey) return
    let closed = false
    let tries = 0
    let retry = 0

    const open = () => {
      clearTimeout(retry)
      const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`)
      socket.current = ws
      ws.onopen = () => ws.send(JSON.stringify({ ...JSON.parse(helloKey), code, token: savedSeat(code) }))
      ws.onmessage = event => {
        const message = JSON.parse(event.data)
        if (message.type === 'state') {
          tries = 0
          setOnline(true)
          setGame({ ...message, endsAt: performance.now() + message.remaining })
        } else if (message.type === 'welcome') {
          localStorage.setItem(seatKey(code), message.token)
        } else if (message.type === 'refused') {
          setNotice(message.message)
        } else if (message.type === 'gone') {
          closed = true
          localStorage.removeItem(seatKey(code))
          setGone(message.message)
        }
      }
      ws.onclose = () => {
        if (closed || socket.current !== ws) return
        setOnline(false)
        retry = window.setTimeout(open, Math.min(4000, 300 * 2 ** tries++))
      }
    }
    // Phones freeze sockets while locked. Reconnect the moment someone looks again.
    const wake = () => {
      if (document.visibilityState === 'visible' && !closed && socket.current && socket.current.readyState > WebSocket.OPEN) {
        tries = 0
        open()
      }
    }
    open()
    document.addEventListener('visibilitychange', wake)
    return () => {
      closed = true
      clearTimeout(retry)
      document.removeEventListener('visibilitychange', wake)
      socket.current?.close()
    }
  }, [code, helloKey])

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(''), 4000)
    return () => clearTimeout(timer)
  }, [notice])

  const send = useCallback((type: string, extra: object = {}) => {
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify({ type, ...extra }))
  }, [])

  return { game, online, notice, gone, send }
}
