import { ArrowRight, ArrowRightFromSquare, Bars, Box, Briefcase, ChartColumn, Clock, Comments, Folder, Link as LinkIcon, FileText, House, Magnifier, Paperclip, Persons, Receipt, ShoppingCart, ChevronRight, Plus, TagDollar, Xmark } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { lazy, Suspense, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { Link, NavLink, Navigate, Route, Routes, useNavigate, useParams, useLocation } from 'react-router-dom'
import { api, businessApi, businessPath, type Business, type Metric, type Module, type Session } from './shared/api'
import { Empty, ErrorMessage, Loading } from './shared/ui'
import { useBusinessEvents } from './shared/realtime'
import { RecordDetail, RecordList } from './features/records'
import { SearchPage } from './features/search'
import { FinanceWorkspace, financeResources } from './features/finance'
import { AttachmentsWorkspace } from './features/attachments'
import { tradeResources } from './features/trade-config'
import { stockResources } from './features/stock-config'
import { DashboardPanel, ReportsWorkspace } from './features/reports'
import { DocumentPreferences, EmailWorkspace } from './features/document-preferences'
import { IntegrationsWorkspace } from './features/integrations'
import { GuideButton, GuideProvider } from './features/onboarding'

const TradeWorkspace = lazy(() => import('./features/trade').then(module => ({default:module.TradeWorkspace})))
const KitWorkspace = lazy(() => import('./features/kits').then(module => ({default:module.KitWorkspace})))
const AdministrativeWorkspace = lazy(() => import('./features/administrative').then(module => ({default:module.AdministrativeWorkspace})))
const CustomerPortalPublic = lazy(() => import('./features/administrative').then(module => ({default:module.CustomerPortalPublic})))
const ProductionWorkspace = lazy(() => import('./features/specialized').then(module => ({default:module.ProductionWorkspace})))
const ChargesWorkspace = lazy(() => import('./features/specialized').then(module => ({default:module.ChargesWorkspace})))
const SubledgerWorkspace = lazy(() => import('./features/specialized').then(module => ({default:module.SubledgerWorkspace})))
const PayrollWorkspace = lazy(() => import('./features/specialized').then(module => ({default:module.PayrollWorkspace})))
const AssetsWorkspace = lazy(() => import('./features/specialized').then(module => ({default:module.AssetsWorkspace})))
const PeriodicAssetWorkspace = lazy(() => import('./features/specialized').then(module => ({default:module.PeriodicAssetWorkspace})))
const BankRulesWorkspace = lazy(() => import('./features/bank-rules').then(module => ({ default: module.BankRulesWorkspace })))
const BackupsWorkspace = lazy(() => import('./features/backups').then(module => ({ default: module.BackupsWorkspace })))
const BankWorkspace = lazy(() => import('./features/bank-workspace').then(module => ({ default: module.BankWorkspace })))
const StockWorkspace = lazy(() => import('./features/stock').then(module => ({ default: module.StockWorkspace })))

const icons = { summary: House, audit: Clock, folders: Folder, support: Comments, attachments: Paperclip, projects: Briefcase,
  late_payment_fees: TagDollar, billable_time: Clock, withholding_tax_receipts: FileText,
  backups: Box, bank_rules: Receipt, document_templates: FileText, emails: Receipt, customers: Persons, suppliers: Persons, sales_orders: ShoppingCart,
  purchase_orders: ShoppingCart, sales_quotes: FileText, purchase_quotes: FileText, sales_invoices: Receipt, purchase_invoices: FileText, credit_notes: Receipt, debit_notes: FileText,
  inventory_locations: Box, goods_receipts: Receipt, delivery_notes: FileText, inventory_transfers: Box, inventory_write_offs: Box, inventory_items: Box, inventory_kits: Box, production_orders: Box, non_inventory_items: Box, payments: FileText, receipts: Receipt, inter_account_transfers: ArrowRightFromSquare, bank_reconciliations: Receipt, reports: ChartColumn, integrations: LinkIcon }

function Brand() {
  return <div className="brand"><div className="brand-mark"><span>E</span></div><span>Exotic<span className="brand-strong">Manager</span></span></div>
}

function Login({ onLogin }: { onLogin: (session: Session) => void }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<unknown>()
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(undefined)
    try { onLogin(await api<Session>('auth/login/', { method: 'POST', body: JSON.stringify({ username, password }) })) }
    catch (err) { setError(err) } finally { setBusy(false) }
  }
  return <div className="login-layout">
    <div className="login-aside"><Brand /><div className="login-title"><h1>Tu empresa,<br />en un solo lugar</h1><p>Gestiona clientes, compras y ventas desde un espacio de trabajo compartido.</p></div></div>
    <main className="login-main"><form className="login-form" onSubmit={submit}>
      <h2>Iniciar sesión</h2><p className="muted">Accede a tu espacio de trabajo.</p>
      {error !== undefined && <ErrorMessage error={error} />}
      <label className="field"><span>Usuario</span><input autoComplete="username" required value={username} onChange={e => setUsername(e.target.value)} /></label>
      <label className="field"><span>Contraseña</span><input type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} /></label>
      <button className="button primary full" disabled={busy}>{busy ? 'Ingresando…' : 'Ingresar'}</button>
    </form></main>
  </div>
}

function Businesses({ businesses, session, logout }: { businesses: Business[]; session: Session; logout: () => void }) {
  const [name, setName] = useState('')
  const [currency, setCurrency] = useState('COP')
  const [creating, setCreating] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<unknown>()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  async function create(event: FormEvent) {
    event.preventDefault()
    if (saving) return
    setSaving(true)
    setError(undefined)
    try {
      const business = await api<Business>('businesses/', { method: 'POST', body: JSON.stringify({ name, currency_code: currency }) })
      await queryClient.invalidateQueries({ queryKey: ['businesses'] })
      navigate(businessPath(business.id, 'summary'))
    } catch (err) { setError(err) } finally { setSaving(false) }
  }
  return <div className="company-screen">
    <header className="company-header"><Brand /><div className="company-header-actions"><GuideButton /><button className="button plain" onClick={logout}><ArrowRightFromSquare /> Cerrar sesión</button></div></header>
    <main className="company-main"><div className="page-heading"><div data-guide="companies"><h1>Empresas</h1><p className="muted">Selecciona una empresa para empezar a trabajar.</p></div>
      {session.user?.is_superuser && <button className="button primary" disabled={saving} aria-expanded={creating} onClick={() => setCreating(!creating)}><Plus /> {creating ? 'Cancelar' : 'Nueva empresa'}</button>}</div>
      {creating && <form className="panel form-panel mb-6" onSubmit={create}>{error !== undefined && <ErrorMessage error={error} />}<fieldset disabled={saving}><div className="form-grid"><label className="field"><span>Nombre de la empresa</span><input required maxLength={255} value={name} onChange={e => setName(e.target.value)} /></label><label className="field"><span>Moneda base</span><input required pattern="[A-Z]{3}" maxLength={3} value={currency} onChange={e => setCurrency(e.target.value.toUpperCase())} /></label></div><button className="button primary mt-4" disabled={saving}>{saving ? 'Creando…' : 'Crear empresa'}</button></fieldset></form>}
      <div className="company-grid">{businesses.map(company => <Link key={company.id} to={businessPath(company.id, 'summary')} className="company-card panel">
        <div className="company-avatar">{company.name.slice(0, 1).toUpperCase()}</div><div><h2>{company.name}</h2><p className="muted">{company.currency_code}</p></div><ChevronRight className="ml-auto" /></Link>)}</div>
      {!businesses.length && <Empty>No tienes empresas disponibles.</Empty>}
    </main>
  </div>
}

const pendingLabels: Record<string, string> = {
  sales_quotes: 'Cotizaciones de venta vigentes sin vincular',
  sales_orders: 'Órdenes de venta pendientes de facturar',
  purchase_quotes: 'Cotizaciones de compra vigentes sin vincular',
  purchase_orders: 'Órdenes de compra pendientes de facturar',
}

function CommercialWork({business}: {business:string}) {
  const query=useQuery({
    queryKey:['business',business,'commercial_work'],
    queryFn:()=>api<{resource:string;workflow:string;count:number}[]>(businessApi(business,'commercial_work/')),
  })
  if(query.isPending)return <Loading/>
  if(query.isError)return <ErrorMessage error={query.error}/>
  if(!query.data.length)return null
  return <section className="commercial-work" aria-labelledby="commercial-work-title">
    <div className="section-heading"><h2 id="commercial-work-title">Trabajo comercial pendiente</h2>
      <span className="muted small">Estado actual</span></div>
    <div className="panel work-queue">
      {query.data.map(row=><Link className="work-queue-row" key={row.resource} to={businessPath(business,row.resource)+'?workflow='+row.workflow}>
        <div><span className="work-queue-label">{pendingLabels[row.resource]??row.resource}</span></div>
        <strong className={row.count?'work-count active':'work-count'}>{row.count.toLocaleString('es-CO')}</strong><ChevronRight aria-hidden="true"/>
      </Link>)}
    </div>
  </section>
}

function Summary({ business, reports }: { business: Business; reports: boolean }) {
  const summary = useQuery({ queryKey: ['business', business.id, 'summary'], queryFn: () => api<Metric[]>(businessApi(business.id, 'summary/')) })
  return <><div className="page-heading"><div><p className="section-label">{business.name}</p><h1>Resumen</h1></div></div>
    <CommercialWork business={business.id}/>
    {reports&&<DashboardPanel business={business.id}/>}
    {summary.isPending ? <Loading /> : summary.isError ? <ErrorMessage error={summary.error} /> :
      <><h2 className="directory-title">Registros por módulo</h2><div className="metric-grid">{summary.data.map(metric => {
        const Icon = icons[metric.resource as keyof typeof icons] ?? Box
        return <Link className="panel metric" key={metric.resource} to={businessPath(business.id, metric.resource)}>
          <span className="metric-icon"><Icon /></span><span className="metric-label">{metric.label}</span><span className="metric-number">{metric.count.toLocaleString('es-CO')}</span><ChevronRight className="metric-arrow"/>
        </Link>
      })}</div>{!summary.data.length && <Empty>Los módulos habilitados aparecerán aquí.</Empty>}</>}
  </>
}

function Workspace({ businesses, session, logout }: { businesses: Business[]; session: Session; logout: () => void }) {
  const { businessId, resource = 'summary', recordId } = useParams()
  const business = businesses.find(item => item.id === businessId)
  if (!business) return <Navigate to="/" replace />
  return <WorkspaceContent key={business.id} business={business} businesses={businesses} resource={resource} recordId={recordId} session={session} logout={logout} />
}

function WorkspaceContent({ business, businesses, resource, recordId, session, logout }: {
  business: Business; businesses: Business[]; resource: string; recordId?: string; session: Session; logout: () => void
}) {
  const navigate = useNavigate()
  const location = useLocation()
  const [navOpen, setNavOpen] = useState(false)
  const [mobile, setMobile] = useState(() => window.matchMedia('(max-width: 820px)').matches)
  const sidebarRef = useRef<HTMLElement>(null)
  const menuButton = useRef<HTMLButtonElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const contentRef = useRef<HTMLElement>(null)
  const currentView = location.pathname + '?' + (new URLSearchParams(location.search).get('tab') ?? '')
  const previousPath = useRef(currentView)
  const drawerOpen = mobile && navOpen
  useEffect(() => {
    const query = window.matchMedia('(max-width: 820px)')
    const change = () => {
      setMobile(query.matches)
      if (!query.matches) setNavOpen(false)
    }
    query.addEventListener('change', change)
    return () => query.removeEventListener('change', change)
  }, [])
  useEffect(() => {
    if (drawerOpen) closeButton.current?.focus()
  }, [drawerOpen])
  useEffect(() => {
    if (previousPath.current !== currentView) {
      previousPath.current = currentView
      window.scrollTo({ top: 0, left: 0 })
      contentRef.current?.focus({ preventScroll: true })
    }
  }, [currentView])
  function closeMenu(restoreFocus = true) {
    setNavOpen(false)
    if (restoreFocus) requestAnimationFrame(() => menuButton.current?.focus())
  }
  function drawerKeys(event: KeyboardEvent<HTMLElement>) {
    if (!drawerOpen) return
    if (event.key === 'Escape') {
      event.preventDefault()
      closeMenu()
      return
    }
    if (event.key !== 'Tab') return
    const focusable = Array.from(sidebarRef.current?.querySelectorAll<HTMLElement>(
      'a[href],button:not([disabled]),select:not([disabled]),input:not([disabled]),[tabindex="0"]'
    ) ?? []).filter(element => element.getClientRects().length > 0)
    const first = focusable[0], last = focusable.at(-1)
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault()
      last?.focus()
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault()
      first?.focus()
    }
  }
  const [term, setTerm] = useState('')
  const connected = useBusinessEvents(business.id)
  const modulesQuery = useQuery({ queryKey: ['business', business.id, 'modules'], queryFn: () => api<Module[]>(businessApi(business.id, 'modules/')) })
  const modules = modulesQuery.data ?? []
  const current = modules.find(module => module.code === resource)
  function search(event: FormEvent) {
    event.preventDefault()
    if (term.trim()) navigate(businessPath(business.id, 'search') + '?' + new URLSearchParams({ q: term }))
  }
  return <div className="workspace">
    <a className="skip-link" href="#workspace-content" tabIndex={drawerOpen ? -1 : undefined} aria-hidden={drawerOpen || undefined}
      onClick={event => { event.preventDefault(); contentRef.current?.focus(); contentRef.current?.scrollIntoView({ block: 'start' }) }}>Saltar al contenido</a>
    <aside ref={sidebarRef} id="workspace-sidebar" className={'sidebar ' + (navOpen ? 'nav-open' : '')}
      role={drawerOpen ? 'dialog' : undefined} aria-modal={drawerOpen || undefined} aria-label={drawerOpen ? 'Menú de navegación' : undefined}
      onKeyDown={drawerKeys}>
      <button ref={closeButton} type="button" className="icon-button mobile-close" aria-label="Cerrar menú" onClick={() => closeMenu()}><Xmark /></button>
      <Link to="/" className="brand-link" onClick={() => closeMenu(false)}><Brand /></Link>
      <div className="business-picker"><label htmlFor="workspace-company">Empresa</label><select id="workspace-company" value={business.id} onChange={e => { closeMenu(false); navigate(businessPath(e.target.value, 'summary')) }}>{businesses.map(company => <option value={company.id} key={company.id}>{company.name}</option>)}</select></div>
      <nav aria-label="Menú principal" data-guide="navigation">{[...new Set(modules.map(module => module.group))].map(group => <div className="nav-group" key={group}><div className="nav-label">{group}</div>
        {modules.filter(module => module.group === group).map(module => { const Icon = icons[module.code as keyof typeof icons] ?? Box; return <NavLink key={module.code} onClick={() => closeMenu(false)} className={({ isActive }) => 'nav-item ' + (isActive ? 'selected' : '')} to={businessPath(business.id, module.code)}><Icon /><span>{module.label}</span></NavLink> })}</div>)}</nav>
      <div className="sidebar-footer"><div className="account-avatar">{session.user?.username?.slice(0, 1).toUpperCase()}</div><span title={session.user?.username}>{session.user?.username}</span><button className="icon-button ml-auto" aria-label="Cerrar sesión" onClick={logout}><ArrowRightFromSquare /></button></div>
    </aside>
    {drawerOpen && <div aria-hidden="true" className="nav-backdrop" onClick={() => closeMenu()} />}
    <div className="workspace-main" inert={drawerOpen}>
      <header className="topbar"><button ref={menuButton} className="icon-button mobile-menu" data-guide="mobile-menu" aria-label="Abrir menú" aria-controls="workspace-sidebar" aria-expanded={drawerOpen} onClick={() => setNavOpen(true)}><Bars /></button>
        <form className="global-search" data-guide="global-search" onSubmit={search}>
          <Magnifier aria-hidden="true" />
          <input aria-label="Búsqueda global" placeholder={mobile ? 'Buscar' : 'Buscar por código o referencia'} value={term} onChange={e => setTerm(e.target.value)} maxLength={255} />
          <button type="submit" className="search-submit" aria-label="Buscar">{mobile ? <ArrowRight aria-hidden="true" /> : 'Buscar'}</button>
        </form>
        <GuideButton /><span className="live-status" role="status"><span className={connected ? 'dot connected' : 'dot'} />{connected ? 'En vivo' : 'Sin conexión en vivo'}</span>
      </header>
      <main ref={contentRef} id="workspace-content" tabIndex={-1} className="content" key={location.pathname}>
        {modulesQuery.isPending ? <Loading /> : modulesQuery.isError ? <ErrorMessage error={modulesQuery.error} /> : resource === 'search' ?
          <SearchPage key={location.search} business={business.id} modules={modules} /> : !current ? <Empty>Este módulo no está disponible para tu usuario.</Empty> :
          resource === 'summary' ? <Summary business={business} reports={modules.some(m=>m.code==='reports')}/> : resource === 'reports' ? <ReportsWorkspace business={business.id} module={current}/> : resource === 'attachments' ? <AttachmentsWorkspace business={business.id} modules={modules}/> : resource === 'production_orders' ? <Suspense fallback={<Loading/>}><ProductionWorkspace business={business.id} module={current} modules={modules} record={recordId}/></Suspense> : resource === 'inventory_kits' ? <Suspense fallback={<Loading/>}><KitWorkspace business={business.id} module={current} record={recordId}/></Suspense> : ['folders','support','extensions','customer_portals','recurring_transactions'].includes(resource) ? <Suspense fallback={<Loading/>}><AdministrativeWorkspace key={resource+String(recordId??'')} business={business.id} module={current} modules={modules} record={recordId}/></Suspense> : ['late_payment_fees','billable_time','withholding_tax_receipts'].includes(resource) ? <Suspense fallback={<Loading/>}><ChargesWorkspace business={business.id} module={current} modules={modules} record={recordId}/></Suspense> : ['investments','capital_accounts','special_accounts'].includes(resource) ? <Suspense fallback={<Loading/>}><SubledgerWorkspace business={business.id} module={current} modules={modules} record={recordId}/></Suspense> : ['employees','payslips','expense_claims'].includes(resource) ? <Suspense fallback={<Loading/>}><PayrollWorkspace business={business.id} module={current} modules={modules} record={recordId}/></Suspense> : ['fixed_assets','intangible_assets'].includes(resource) ? <Suspense fallback={<Loading/>}><AssetsWorkspace business={business.id} module={current} modules={modules} record={recordId}/></Suspense> : ['depreciation_entries','amortization_entries'].includes(resource) ? <Suspense fallback={<Loading/>}><PeriodicAssetWorkspace business={business.id} module={current} modules={modules} record={recordId}/></Suspense> : resource === 'bank_rules' ? <Suspense fallback={<Loading/>}><BankRulesWorkspace business={business.id} module={current} modules={modules} record={recordId}/></Suspense> : resource === 'document_templates' ? <DocumentPreferences business={business.id} module={current} record={recordId}/> : resource === 'emails' ? <EmailWorkspace business={business.id} module={current} record={recordId}/> : resource === 'backups' ? <Suspense fallback={<Loading/>}><BackupsWorkspace business={business.id} module={current}/></Suspense> : resource === 'integrations' ? <IntegrationsWorkspace business={business.id} module={current} record={recordId}/> : ['inter_account_transfers','bank_reconciliations'].includes(resource) ? <Suspense fallback={<Loading />}><BankWorkspace key={resource+':'+String(recordId??'')} business={business.id} module={current} modules={modules} record={recordId}/></Suspense> : stockResources.has(resource) ? <Suspense fallback={<Loading />}><StockWorkspace key={resource+':'+String(recordId??'')} business={business.id} module={current} modules={modules} record={recordId}/></Suspense> : tradeResources.has(resource) ? <Suspense fallback={<Loading/>}><TradeWorkspace key={resource+":"+String(recordId??"")} business={business.id} businessName={business.name} module={current} modules={modules} record={recordId}/></Suspense> : financeResources.has(resource) ? <FinanceWorkspace business={business.id} module={current} modules={modules} record={recordId}/> : recordId ? <RecordDetail business={business.id} module={current} modules={modules} record={recordId} /> : <RecordList key={resource} business={business.id} module={current} />}
      </main>
    </div>
  </div>
}

export default function App() {
  const location=useLocation()
  const portal=location.pathname.match(/^\/portal\/([0-9a-f-]{36})\/?$/i)
  if(portal)return <Suspense fallback={<Loading/>}><CustomerPortalPublic portalId={portal[1]}/></Suspense>
  return <AuthenticatedApp/>
}

function AuthenticatedApp() {
  const client = useQueryClient()
  const navigate = useNavigate()
  const session = useQuery({ queryKey: ['session'], queryFn: () => api<Session>('auth/session/'), retry: false })
  const companies = useQuery({ queryKey: ['businesses'], queryFn: () => api<Business[]>('businesses/'), enabled: !!session.data?.authenticated, retry: false })
  async function logout() {
    await api('auth/logout/', { method: 'POST' })
    client.clear()
    client.setQueryData(['session'], { authenticated: false, user: null })
    navigate('/')
  }
  if (session.isPending) return <Loading />
  if (session.isError) return <ErrorMessage error={session.error} />
  if (!session.data.authenticated) return <Login onLogin={data => { client.clear(); client.setQueryData(['session'], data); navigate('/') }} />
  if (companies.isPending) return <Loading />
  if (companies.isError) return <ErrorMessage error={companies.error} />
  return <GuideProvider key={session.data.user!.id} userId={session.data.user!.id} businesses={companies.data}><Routes>
    <Route path="/" element={<Businesses businesses={companies.data} session={session.data} logout={logout} />} />
    <Route path="/businesses/:businessId/:resource?/:recordId?" element={<Workspace businesses={companies.data} session={session.data} logout={logout} />} />
    <Route path="*" element={<Navigate to="/" replace />} />
  </Routes></GuideProvider>
}
