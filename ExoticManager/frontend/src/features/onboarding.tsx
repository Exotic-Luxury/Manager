import { ChevronLeft, ChevronRight, CircleCheck, Compass, Xmark } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createContext, useContext, useEffect, useLayoutEffect, useRef, useState,
  type CSSProperties, type KeyboardEvent, type ReactNode,
} from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { api, ApiError, businessApi, businessPath, type Business, type Module } from '../shared/api'
import type { components } from '../shared/generated'
import { ErrorMessage } from '../shared/ui'
import { guideSteps, welcomeStep, type GuideStep, type GuideStepId } from './onboarding-steps'

type Progress = components['schemas']['GuideProgressOutput']
type ProgressInput = components['schemas']['GuideProgressInput']
type TourView = { step: GuideStepId; businessId: string }
type TourControl = { open: () => void; pending: boolean }
const GuideContext = createContext<TourControl | null>(null)

export function GuideButton() {
  const guide = useContext(GuideContext)
  return <button type="button" className="button secondary guide-button" data-guide="help"
    aria-label="Guía de inicio" disabled={!guide || guide.pending} onClick={() => guide?.open()}>
    <Compass aria-hidden="true" /><span>Guía</span>
  </button>
}

export function GuideProvider({ businesses, userId, children }: {
  businesses: Business[]; userId: string; children: ReactNode
}) {
  const queryClient = useQueryClient(), navigate = useNavigate(), location = useLocation()
  const key = ['onboarding', userId]
  const progress = useQuery({ queryKey: key, queryFn: () => api<Progress>('auth/onboarding/') })
  const [view, setView] = useState<TourView | null>(null)
  const [error, setError] = useState<unknown>()
  const [saving, setSaving] = useState(false)
  const initialized = useRef(false)
  const routeBusiness = location.pathname.match(/^\/businesses\/([^/]+)/)?.[1] ?? ''
  const hasBusiness = (id: string | null) => !!id && businesses.some(business => business.id === id)

  function initialView(state?: Progress): TourView {
    const resumable = state?.status === 'paused' || state?.status === 'in_progress'
    if (resumable && state && hasBusiness(state.business_id)) {
      return { step: state.step, businessId: state.business_id! }
    }
    return {
      step: 'welcome',
      businessId: hasBusiness(routeBusiness) ? routeBusiness : businesses[0]?.id ?? '',
    }
  }

  useEffect(() => {
    if (initialized.current || !progress.data) return
    initialized.current = true
    if (progress.data.status === 'pending' || progress.data.status === 'in_progress') {
      setView(initialView(progress.data))
    }
  // Initialize once per authenticated user. Subsequent changes are made explicitly.
  }, [progress.data])

  const selectedBusiness = businesses.find(business => business.id === view?.businessId)
  const modules = useQuery({
    queryKey: ['business', selectedBusiness?.id, 'modules'],
    queryFn: () => api<Module[]>(businessApi(selectedBusiness!.id, 'modules/')),
    enabled: !!view && !!selectedBusiness,
  })
  const steps = guideSteps(selectedBusiness && modules.isSuccess ? modules.data : [])
  const current = steps.find(step => step.id === view?.step)
  const step = current ?? welcomeStep
  const index = steps.findIndex(candidate => candidate.id === step.id)
  const preparing = !!view && view.step !== 'welcome' && !!selectedBusiness && modules.isPending

  useEffect(() => {
    if (!view || view.step === 'welcome') return
    if (!selectedBusiness || (modules.isSuccess && steps.length === 1)) {
      setView({ step: 'welcome', businessId: businesses[0]?.id ?? '' })
      return
    }
    if (!modules.isSuccess) return
    if (!current) {
      setView({ ...view, step: steps.length > 1 ? 'workspace' : 'welcome' })
      return
    }
    if (current.resource) {
      const target = businessPath(selectedBusiness.id, current.resource)
      if (location.pathname !== target || location.search) navigate(target, { replace: true })
    }
  }, [view, selectedBusiness, modules.isSuccess, current?.id, current?.resource, steps.length, location.pathname, location.search, navigate, businesses])

  function open() {
    initialized.current = true
    setError(undefined)
    setView(initialView(progress.data))
    if (progress.isError) void progress.refetch()
  }

  async function persist(status: ProgressInput['status'], next: GuideStepId, close: boolean) {
    if (saving || !view) return
    if (!progress.data) {
      setError(progress.error ?? new Error('El progreso todavía no está disponible.'))
      return
    }
    setSaving(true); setError(undefined)
    try {
      const businessId = selectedBusiness?.id ?? null
      const safeStep = businessId ? next : 'welcome'
      const updated = await api<Progress>('auth/onboarding/', {
        method: 'PUT',
        headers: { 'If-Match': '"' + progress.data.version + '"' },
        body: JSON.stringify({ status, step: safeStep, business_id: businessId } satisfies ProgressInput),
      })
      queryClient.setQueryData(key, updated)
      if (close) setView(null)
      else {
        if (safeStep === 'welcome' && view.step !== 'welcome') navigate('/', { replace: true })
        setView({ step: safeStep, businessId: businessId ?? '' })
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 412) {
        await progress.refetch()
        setError(new Error('El progreso cambió en otra sesión. Intenta guardar de nuevo.'))
      } else setError(err)
    } finally {
      setSaving(false)
    }
  }

  function pause() {
    if (view?.step === 'welcome' && ['completed', 'skipped'].includes(progress.data?.status ?? '')) {
      setView(null)
      return
    }
    void persist('paused', view?.step ?? 'welcome', true)
  }

  function move(offset: number) {
    const next = steps[index + offset]
    if (next) void persist('in_progress', next.id, false)
  }

  const canAdvance = !!selectedBusiness && modules.isSuccess && steps.length > 1 && !!progress.data && !saving
  const welcomeNote = !businesses.length
    ? 'Todavía no tienes empresas disponibles. Cuando tengas acceso a una, podrás retomar la guía.'
    : modules.isSuccess && steps.length === 1
      ? 'Esta empresa aún no tiene módulos disponibles para tu usuario. Puedes elegir otra empresa o continuar después.'
      : undefined

  return <GuideContext.Provider value={{ open, pending: progress.isPending }}>
    {children}
    {view && <GuideDialog step={step} index={index} total={steps.length} loading={preparing}
      businessId={view.businessId} businesses={businesses} selectBusiness={id => setView({ step: 'welcome', businessId: id })}
      note={welcomeNote} error={error ?? progress.error ?? (selectedBusiness ? modules.error : undefined)}
      busy={saving} canAdvance={canAdvance} companyLoading={!!selectedBusiness && modules.isPending}
      retry={progress.isError || modules.isError ? () => { void progress.refetch(); if (selectedBusiness) void modules.refetch() } : undefined}
      pause={pause} skip={() => void persist('skipped', view.step, true)}
      closeWithoutSaving={() => setView(null)} next={() => move(1)} previous={() => move(-1)}
      complete={() => void persist('completed', 'finish', true)} />}
  </GuideContext.Provider>
}

type Rect = { left: number; top: number; width: number; height: number }
type Geometry = { target: Rect | null; width: number; height: number }

function useGeometry(selector: string | undefined, stepId: string): Geometry {
  const [geometry, setGeometry] = useState<Geometry>(() => ({
    target: null, width: window.innerWidth, height: window.innerHeight,
  }))
  useLayoutEffect(() => {
    let frame = 0
    let observed: Element | undefined
    const resize = new ResizeObserver(schedule)
    const root = document.getElementById('root')

    function measure() {
      const target = selector ? Array.from(document.querySelectorAll(selector)).find(element => {
        const rect = element.getBoundingClientRect()
        return getComputedStyle(element).visibility !== 'hidden' && rect.width > 0 && rect.height > 0
          && rect.bottom > 0 && rect.right > 0 && rect.top < window.innerHeight && rect.left < window.innerWidth
      }) : undefined
      if (observed !== target) {
        resize.disconnect()
        if (target) resize.observe(target)
        observed = target
      }
      const bounds = target?.getBoundingClientRect()
      const width = window.innerWidth, height = window.innerHeight
      const left = bounds ? Math.max(4, bounds.left - 6) : 0
      const top = bounds ? Math.max(4, bounds.top - 6) : 0
      const rect = bounds ? {
        left, top, width: Math.min(width - 4, bounds.right + 6) - left,
        height: Math.min(height - 4, bounds.bottom + 6) - top,
      } : null
      const next = { target: rect, width, height }
      setGeometry(previous => JSON.stringify(previous) === JSON.stringify(next) ? previous : next)
    }
    function schedule() {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(measure)
    }
    const mutations = new MutationObserver(schedule)
    if (root) mutations.observe(root, { childList: true, subtree: true })
    window.addEventListener('resize', schedule)
    document.addEventListener('scroll', schedule, true)
    measure()
    return () => {
      cancelAnimationFrame(frame)
      resize.disconnect()
      mutations.disconnect()
      window.removeEventListener('resize', schedule)
      document.removeEventListener('scroll', schedule, true)
    }
  }, [selector, stepId])
  return geometry
}

function cardPosition(geometry: Geometry, cardHeight: number): CSSProperties {
  const { target, width, height } = geometry
  const cardWidth = Math.min(420, width - 32)
  const h = Math.min(cardHeight || 300, height - 32)
  const clamp = (n: number, low: number, high: number) => Math.max(low, Math.min(high, n))
  if (!target) return { left: (width - cardWidth) / 2, top: (height - h) / 2, width: cardWidth }
  if (width <= 680) return { left: 16, bottom: 16, width: cardWidth }
  const right = target.left + target.width, bottom = target.top + target.height
  if (right + 16 + cardWidth <= width - 16)
    return { left: right + 16, top: clamp(target.top, 16, height - h - 16), width: cardWidth }
  if (target.left - 16 - cardWidth >= 16)
    return { left: target.left - 16 - cardWidth, top: clamp(target.top, 16, height - h - 16), width: cardWidth }
  const left = clamp(target.left + target.width / 2 - cardWidth / 2, 16, width - cardWidth - 16)
  if (bottom + 16 + h <= height - 16) return { left, top: bottom + 16, width: cardWidth }
  if (target.top - h - 16 >= 16) return { left, top: target.top - h - 16, width: cardWidth }
  return { left: (width - cardWidth) / 2, bottom: 16, width: cardWidth }
}

function GuideDialog({ step, index, total, loading, businessId, businesses, selectBusiness, note, error,
  busy, canAdvance, companyLoading, retry, pause, skip, closeWithoutSaving, next, previous, complete }: {
  step: GuideStep; index: number; total: number; loading: boolean; businessId: string; businesses: Business[];
  selectBusiness: (id: string) => void; note?: string; error?: unknown; busy: boolean; canAdvance: boolean;
  companyLoading: boolean; retry?: () => void; pause: () => void; skip: () => void; closeWithoutSaving: () => void;
  next: () => void; previous: () => void; complete: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null), heading = useRef<HTMLHeadingElement>(null)
  const card = useRef<HTMLDivElement>(null)
  const restore = useRef<HTMLElement | null>(null)
  const [cardHeight, setCardHeight] = useState(0)
  const geometry = useGeometry(loading ? undefined : step.anchor, step.id)
  useLayoutEffect(() => {
    const element = dialog.current
    if (!element) return
    restore.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    element.showModal()
    return () => {
      element.close()
      if (restore.current?.isConnected) restore.current.focus({ preventScroll: true })
      else document.querySelector<HTMLElement>('[data-guide="help"]')?.focus({ preventScroll: true })
    }
  }, [])
  useEffect(() => { heading.current?.focus({ preventScroll: true }) }, [step.id, loading])
  useLayoutEffect(() => {
    if (!card.current) return
    const observer = new ResizeObserver(entry => setCardHeight(entry[0].borderBoxSize?.[0]?.blockSize ?? entry[0].target.getBoundingClientRect().height))
    observer.observe(card.current)
    setCardHeight(card.current.getBoundingClientRect().height)
    return () => observer.disconnect()
  }, [])
  const welcome = step.id === 'welcome'
  const finished = step.id === 'finish'
  const title = loading ? 'Preparando el recorrido' : step.title
  function keepFocus(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key !== 'Tab') return
    const controls = Array.from(event.currentTarget.querySelectorAll<HTMLElement>(
      'button:not([disabled]),select:not([disabled]),input:not([disabled]),a[href],[tabindex="0"]'
    )).filter(element => element.getClientRects().length > 0)
    const first = controls[0], last = controls.at(-1)
    const active = document.activeElement
    if (!first || !last) {
      event.preventDefault()
      heading.current?.focus()
    } else if (event.shiftKey && active === first) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && active === last) {
      event.preventDefault()
      first.focus()
    }
  }
  return <dialog ref={dialog} className="guide-dialog" aria-modal="true" aria-labelledby="guide-title" aria-describedby="guide-description"
    onKeyDown={keepFocus} onCancel={event => { event.preventDefault(); if (!busy) pause() }}>
    {geometry.target ? <div className="guide-highlight" style={geometry.target} aria-hidden="true" /> : <div className="guide-shade" aria-hidden="true" />}
    <div ref={card} className="guide-card" style={cardPosition(geometry, cardHeight)}>
      <div className="guide-top">
        <div className="guide-mark">{finished ? <CircleCheck aria-hidden="true" /> : <Compass aria-hidden="true" />}</div>
        <button type="button" className="icon-button" onClick={pause} disabled={busy} aria-label="Pausar guía"><Xmark aria-hidden="true" /></button>
      </div>
      <div className="guide-progress">
        <span>Guía de inicio{total > 1 ? ' · Paso ' + (index + 1) + ' de ' + total : ''}</span>
        {total > 1 && <progress aria-label="Progreso de la guía" max={total} value={index + 1} />}
      </div>
      <h2 id="guide-title" ref={heading} tabIndex={-1}>{title}</h2>
      <p id="guide-description">{loading ? 'Estamos verificando los módulos disponibles para tu empresa.' : step.description}</p>
      {welcome && businesses.length > 0 && !loading && <label className="field guide-company">
        <span>Empresa para el recorrido</span>
        <select value={businessId} onChange={event => selectBusiness(event.target.value)} disabled={busy}>
          {businesses.map(company => <option key={company.id} value={company.id}>{company.name}</option>)}
        </select>
      </label>}
      {welcome && companyLoading && <p className="small muted" role="status">Verificando módulos disponibles…</p>}
      {note && welcome && <p className="guide-note">{note}</p>}
      {error !== undefined && error !== null && <><ErrorMessage error={error} />
        <div className="guide-recovery">{retry && <button type="button" className="button secondary" onClick={retry}>Reintentar</button>}
          <button type="button" className="button plain" onClick={closeWithoutSaving}>Cerrar sin guardar</button></div></>}
      <div className="guide-actions">
        {welcome ? <button type="button" className="button plain" disabled={busy} onClick={skip}>Omitir guía</button>
          : <button type="button" className="button secondary" disabled={busy || loading || index === 0} onClick={previous}><ChevronLeft aria-hidden="true" /> Atrás</button>}
        <button type="button" className="button primary" disabled={!canAdvance || busy || loading}
          onClick={finished ? complete : next}>
          {busy ? 'Guardando…' : welcome ? 'Comenzar recorrido' : finished ? 'Finalizar guía' : 'Siguiente'}
          {!finished && <ChevronRight aria-hidden="true" />}
        </button>
      </div>
      <button type="button" className="button plain guide-pause" onClick={pause} disabled={busy}>Continuar después</button>
    </div>
  </dialog>
}
