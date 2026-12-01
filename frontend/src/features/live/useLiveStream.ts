import { useEffect, useReducer } from 'react'
import type { LiveEvent } from '../../types'
import { reduceLive } from './liveLogic'
import type { LiveState } from './liveLogic'

/** Snapshot then events over /api/live/stream, reconnecting with backoff. */
export function useLiveStream(enabled: boolean): LiveState {
  const [state, dispatch] = useReducer(reduceLive, { snapshot: null, link: 'connecting' })

  useEffect(() => {
    if (!enabled) return
    let socket: WebSocket | null = null
    let retry = 0
    let timer: number | undefined
    let stopped = false

    const connect = () => {
      dispatch({ type: 'link', link: 'connecting' })
      const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
      socket = new WebSocket(`${scheme}://${window.location.host}/api/live/stream`)
      socket.onopen = () => {
        retry = 0
        dispatch({ type: 'link', link: 'open' })
      }
      socket.onmessage = (message) => {
        try {
          dispatch({ type: 'event', event: JSON.parse(message.data) as LiveEvent })
        } catch {
          // A malformed frame is dropped; the next snapshot repairs the view.
        }
      }
      socket.onclose = () => {
        dispatch({ type: 'link', link: 'closed' })
        if (stopped) return
        retry = Math.min(retry + 1, 5)
        timer = window.setTimeout(connect, 1000 * 2 ** retry)
      }
    }
    connect()
    return () => {
      stopped = true
      window.clearTimeout(timer)
      socket?.close()
    }
  }, [enabled])

  return state
}
