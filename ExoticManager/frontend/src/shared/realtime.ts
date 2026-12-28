import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

export function useBusinessEvents(business: string): boolean {
  const queryClient = useQueryClient()
  const [connected, setConnected] = useState(false)
  useEffect(() => {
    let disposed = false
    let socket: WebSocket | undefined
    let retry: ReturnType<typeof setTimeout> | undefined
    let heartbeat: ReturnType<typeof setInterval> | undefined
    let attempts = 0
    let lastPong = 0
    const seen = new Set<string>()
    const businessKey = ['business', business]
    const connect = () => {
      if (disposed) return
      const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
      const current = new WebSocket(`${protocol}//${location.host}/ws/businesses/${business}/events/`)
      socket = current
      current.onopen = () => {
        if (disposed || current !== socket) return
        setConnected(true)
        attempts = 0
        lastPong = Date.now()
        // Reconnect always resynchronizes even if Redis missed notifications while disconnected.
        void queryClient.invalidateQueries({ queryKey: businessKey })
        heartbeat = setInterval(() => {
          if (current.readyState !== WebSocket.OPEN) return
          if (Date.now() - lastPong > 60000) {
            current.close(4000, 'heartbeat timeout')
            return
          }
          current.send('{"type":"ping"}')
        }, 25000)
      }
      current.onmessage = (event) => {
        if (disposed || current !== socket) return
        try {
          const message = JSON.parse(event.data) as { type?: string; resource?: string; event_id?: string }
          if (message.type === 'pong') {
            lastPong = Date.now()
            return
          }
          if (message.type === 'permissions_changed') {
            void queryClient.resetQueries({ queryKey: businessKey })
            return
          }
          if (!message.resource) return
          if (message.event_id) {
            if (seen.has(message.event_id)) return
            seen.add(message.event_id)
            if (seen.size > 500) {
              const oldest=seen.values().next().value
              if (oldest) seen.delete(oldest)
            }
          }
          void queryClient.invalidateQueries({ queryKey: businessKey })
        } catch { /* A malformed notification is ignored; REST remains authoritative. */ }
      }
      current.onclose = (event) => {
        if (current !== socket) return
        clearInterval(heartbeat)
        if (disposed) return
        setConnected(false)
        if (event.code === 4403) {
          void queryClient.resetQueries({ queryKey: businessKey })
          void queryClient.invalidateQueries({ queryKey: ['session'] })
          void queryClient.invalidateQueries({ queryKey: ['businesses'] })
          return
        }
        retry = setTimeout(connect, Math.min(30000, 1000 * 2 ** attempts++) * (0.8 + Math.random() * 0.4))
      }
    }
    connect()
    return () => {
      disposed = true
      clearInterval(heartbeat)
      clearTimeout(retry)
      socket?.close()
      setConnected(false)
    }
  }, [business, queryClient])
  return connected
}
