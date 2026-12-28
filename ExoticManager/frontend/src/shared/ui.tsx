import { ChevronLeft, ChevronRight, Xmark } from '@gravity-ui/icons'
import { useId, useLayoutEffect, useRef, type ReactNode } from 'react'
import type { Page } from './api'

export function ErrorMessage({ error }: { error: unknown }) {
  const notice = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = notice.current
    if (!element?.closest('form')) return
    const bounds = element.getBoundingClientRect()
    if (bounds.top < 80 || bounds.bottom > window.innerHeight) {
      element.focus({ preventScroll: true })
      element.scrollIntoView({ block: 'center' })
    }
  }, [error])
  return <div ref={notice} tabIndex={-1} className="notice error" role="alert">{error instanceof Error ? error.message : 'Ocurrió un error.'}</div>
}

export function DetailDialog({ title, subtitle, children, onClose }: {
  title: string; subtitle?: string; children: ReactNode; onClose: () => void
}) {
  const titleId = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    const element = dialog.current
    if (!element) return
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    element.showModal()
    closeButton.current?.focus({ preventScroll: true })
    return () => {
      element.close()
      if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true })
      else document.getElementById('workspace-content')?.focus({ preventScroll: true })
    }
  }, [])

  return <dialog ref={dialog} className="detail-dialog" aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); onClose() }}>
    <header className="detail-dialog-header">
      <div><h2 id={titleId}>{title}</h2>{subtitle && <p className="muted">{subtitle}</p>}</div>
      <button ref={closeButton} className="icon-button" type="button" aria-label="Cerrar detalle" onClick={onClose}><Xmark aria-hidden="true"/></button>
    </header>
    <div className="detail-dialog-body" tabIndex={0} role="region" aria-label="Contenido del detalle">{children}</div>
  </dialog>
}

export function Loading() {
  return <div className="panel loading" role="status"><span className="spinner" /> Cargando información…</div>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}

export function Pager({ data, page, setPage }: { data: Page<unknown>; page: number; setPage: (page: number) => void }) {
  return <div className="pager">
    <span>{data.count} {data.count === 1 ? 'registro' : 'registros'}</span>
    <div className="flex items-center gap-2">
      <button className="icon-button" aria-label="Página anterior" disabled={!data.previous} onClick={() => setPage(page - 1)}><ChevronLeft /></button>
      <span className="tabular-nums">Página {page}</span>
      <button className="icon-button" aria-label="Página siguiente" disabled={!data.next} onClick={() => setPage(page + 1)}><ChevronRight /></button>
    </div>
  </div>
}
