import { ArrowRight, ChevronLeft, Magnifier, Plus } from '@gravity-ui/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, businessApi, businessPath, formatDecimal, type Module, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { DocumentCustomFields, DocumentFieldDisplay, useCustomDocumentValues } from './custom-fields'
import { DocumentHeader, DocumentFooter, DocumentPDFLink, DocumentEmailPanel, PresentationEditor, usePresentation } from './document-preferences'
import { RelationControl } from './catalogs'

type Transfer = components['schemas']['Transfer']
type Reconciliation = components['schemas']['Reconciliation']
type BankMovement = components['schemas']['ReconciliationMovement']
type Bank = components['schemas']['BankAccount']
type TreasuryDocument = Transfer | Reconciliation
const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Bogota' })
const isTransfer = (doc: TreasuryDocument): doc is Transfer => 'from_bank_id' in doc
const amount = (value: string, currency?: string) =>
  `${formatDecimal(value)}${currency ? ` ${currency}` : ''}`
const status = (doc: TreasuryDocument) =>
  ({
    draft: 'Borrador',
    posted: isTransfer(doc) ? 'Contabilizada' : 'Conciliada',
    reversed: 'Revertida',
    issued: 'Emitida',
    cancelled: 'Cancelada',
  })[doc.status]
const dateOf = (doc: TreasuryDocument) => (isTransfer(doc) ? doc.document_date : doc.statement_date)

export function BankWorkspace({
  business,
  module,
  modules,
  record,
}: {
  business: string
  module: Module
  modules: Module[]
  record?: string
}) {
  const canEdit = module.can_edit && modules.some((m) => m.code === 'bank_and_cash_accounts')
  if (!record) return <BankList business={business} module={module} canEdit={canEdit} />
  if (record === 'new')
    return canEdit ? (
      <BankForm business={business} module={module} />
    ) : (
      <Empty>No tienes permiso para crear documentos.</Empty>
    )
  return (
    <BankDetail
      business={business}
      module={module}
      record={record}
      canEdit={canEdit}
      ledger={modules.some((m) => m.code === 'ledger')}
      modules={modules}
    />
  )
}

function BankList({ business, module, canEdit }: { business: string; module: Module; canEdit: boolean }) {
  const [term, setTerm] = useState(''),
    [reference, setReference] = useState(''),
    [filter, setFilter] = useState(''),
    [page, setPage] = useState(1)
  const transfer = module.code === 'inter_account_transfers'
  const query = useQuery({
    queryKey: ['business', business, module.code, reference, filter, page],
    queryFn: () =>
      api<Page<TreasuryDocument>>(
        businessApi(
          business,
          module.code +
            '/?' +
            new URLSearchParams({
              page: String(page),
              ...(reference ? { reference } : {}),
              ...(filter ? { status: filter } : {}),
            }),
        ),
      ),
  })
  return (
    <>
      <div className="page-heading">
        <div>
          <p className="section-label">Tesorería</p>
          <h1>{module.label}</h1>
        </div>
        {canEdit && (
          <Link className="button primary" to={businessPath(business, module.code + '/new')}>
            <Plus />
            {transfer ? 'Nueva transferencia' : 'Nueva conciliación'}
          </Link>
        )}
      </div>
      <section className="panel">
        <form
          className="table-toolbar"
          onSubmit={(e) => {
            e.preventDefault()
            setReference(term)
            setPage(1)
          }}
        >
          <label className="field search-field">
            <span>Referencia exacta</span>
            <div className="input-icon">
              <Magnifier />
              <input value={term} onChange={(e) => setTerm(e.target.value)} />
            </div>
          </label>
          <label className="field">
            <span>Estado</span>
            <select
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value)
                setPage(1)
              }}
            >
              <option value="">Todos</option>
              <option value="draft">Borrador</option>
              <option value="posted">{transfer ? 'Contabilizada' : 'Conciliada'}</option>
              <option value="reversed">Revertida</option>
            </select>
          </label>
          <button className="button secondary">Buscar</button>
          {reference && (
            <button
              type="button"
              className="button plain"
              onClick={() => {
                setReference('')
                setTerm('')
                setPage(1)
              }}
            >
              Limpiar
            </button>
          )}
        </form>
        {query.isPending ? (
          <Loading />
        ) : query.isError ? (
          <ErrorMessage error={query.error} />
        ) : (
          <>
            <div className="table-scroll" tabIndex={0} role="region" aria-label={module.label}>
              <table>
                <thead>
                  <tr>
                    <th>Referencia</th>
                    <th>Fecha</th>
                    <th>{transfer ? 'Origen → destino' : 'Cuenta bancaria'}</th>
                    <th className="numeric">{transfer ? 'Importe enviado' : 'Saldo del extracto'}</th>
                    {!transfer && <th className="numeric">Diferencia</th>}
                    <th>Estado</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((doc) => (
                    <tr key={doc.id}>
                      <td>
                        <Link className="record-link" to={businessPath(business, module.code + '/' + doc.id)}>
                          {doc.reference || 'Sin referencia'}
                        </Link>
                      </td>
                      <td>{dateOf(doc)}</td>
                      <td>
                        {isTransfer(doc)
                          ? `${doc.from_bank_name} → ${doc.to_bank_name}`
                          : doc.bank_account_name}
                      </td>
                      <td className="numeric">
                        {isTransfer(doc)
                          ? amount(doc.sent_amount, doc.from_currency)
                          : amount(doc.statement_balance, doc.currency_code)}
                      </td>
                      {!isTransfer(doc) && (
                        <td className="numeric">{amount(doc.totals.difference, doc.currency_code)}</td>
                      )}
                      <td>
                        <span
                          className={`status-tag ${doc.status === 'posted' ? 'active' : doc.status === 'draft' ? 'partial' : ''}`}
                        >
                          {status(doc)}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!query.data.results.length && <Empty>No se encontraron documentos.</Empty>}
            <Pager data={query.data} page={page} setPage={setPage} />
          </>
        )}
      </section>
    </>
  )
}

function BankForm({
  business,
  module,
  doc,
  cancel,
}: {
  business: string
  module: Module
  doc?: TreasuryDocument
  cancel?: () => void
}) {
  const transfer = module.code === 'inter_account_transfers'
  const [reference, setReference] = useState(doc?.reference ?? ''),
    [description, setDescription] = useState(doc?.description ?? ''),
    [day, setDay] = useState(doc ? dateOf(doc) : today())
  const [from, setFrom] = useState(
    doc && isTransfer(doc) ? doc.from_bank_id : doc && !isTransfer(doc) ? doc.bank_account_id : '',
  )
  const [to, setTo] = useState(doc && isTransfer(doc) ? doc.to_bank_id : ''),
    [sent, setSent] = useState(
      doc && isTransfer(doc)
        ? formatDecimal(doc.sent_amount)
        : doc && !isTransfer(doc)
          ? formatDecimal(doc.statement_balance)
          : '',
    )
  const [received, setReceived] = useState(doc && isTransfer(doc) ? formatDecimal(doc.received_amount) : '')
  const [busy, setBusy] = useState(false),
    [error, setError] = useState<unknown>()
  const client = useQueryClient(),
    navigate = useNavigate()
  const creation = useRef<{ key: string; body: string } | null>(null)
  const fromBank = useQuery({
    queryKey: ['business', business, 'bank_and_cash_accounts', from],
    enabled: !!from,
    queryFn: () => api<Bank>(businessApi(business, `bank_and_cash_accounts/${from}/`)),
  })
  const toBank = useQuery({
    queryKey: ['business', business, 'bank_and_cash_accounts', to],
    enabled: !!to,
    queryFn: () => api<Bank>(businessApi(business, `bank_and_cash_accounts/${to}/`)),
  })
  const sameCurrency =
    !!fromBank.data && !!toBank.data && fromBank.data.currency_code === toBank.data.currency_code
  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(undefined)
    const data = transfer
      ? {
          reference,
          description,
          document_date: day,
          from_bank_id: from,
          to_bank_id: to,
          sent_amount: sent,
          received_amount: sameCurrency ? sent : received,
        }
      : { reference, description, statement_date: day, bank_account_id: from, statement_balance: sent }
    try {
      const body = JSON.stringify(data)
      if (!doc && creation.current?.body !== body) creation.current = { body, key: crypto.randomUUID() }
      const saved = await api<TreasuryDocument>(
        businessApi(business, module.code + '/' + (doc ? doc.id + '/' : '')),
        {
          method: doc ? 'PUT' : 'POST',
          body,
          headers: doc ? { 'If-Match': `"${doc.version}"` } : { 'Idempotency-Key': creation.current!.key },
        },
      )
      await client.invalidateQueries({ queryKey: ['business', business] })
      navigate(businessPath(business, module.code + '/' + saved.id))
      cancel?.()
    } catch (error) {
      setError(error)
    } finally {
      setBusy(false)
    }
  }
  const back = businessPath(business, module.code)
  return (
    <>
      <Link className="back-link" to={back}>
        <ChevronLeft /> {module.label}
      </Link>
      <div className="page-heading">
        <h1>{doc ? 'Editar borrador' : transfer ? 'Nueva transferencia' : 'Nueva conciliación'}</h1>
      </div>
      <form className="panel form-panel" onSubmit={save}>
        {error != null && <ErrorMessage error={error} />}
        <fieldset disabled={busy} className="form-grid">
          <label className="field">
            <span>Referencia {transfer && <small className="muted">(automática si se omite)</small>}</span>
            <input
              maxLength={255}
              required={!transfer}
              value={reference}
              onChange={(e) => setReference(e.target.value)}
            />
          </label>
          <label className="field">
            <span>{transfer ? 'Fecha de transferencia' : 'Fecha de corte del extracto'}</span>
            <input type="date" required value={day} onChange={(e) => setDay(e.target.value)} />
          </label>
          <RelationControl
            business={business}
            endpoint="bank_and_cash_accounts"
            label={transfer ? 'Cuenta de origen' : 'Cuenta bancaria'}
            value={from}
            onChange={setFrom}
            required
            filter={(row) => !transfer || row.is_active !== false}
          />
          {transfer && (
            <RelationControl
              business={business}
              endpoint="bank_and_cash_accounts"
              label="Cuenta de destino"
              value={to}
              onChange={setTo}
              required
              filter={(row) => row.is_active !== false && row.id !== from}
            />
          )}
          <label className="field">
            <span>
              {transfer ? 'Importe enviado' : 'Saldo final según extracto'} {fromBank.data?.currency_code}
            </span>
            <input inputMode="decimal" required value={sent} onChange={(e) => setSent(e.target.value)} />
          </label>
          {transfer && (
            <label className="field">
              <span>Importe recibido {toBank.data?.currency_code}</span>
              <input
                inputMode="decimal"
                required
                readOnly={sameCurrency}
                value={sameCurrency ? sent : received}
                onChange={(e) => setReceived(e.target.value)}
              />
            </label>
          )}
          <label className="field col-span-full">
            <span>Descripción</span>
            <input maxLength={255} value={description} onChange={(e) => setDescription(e.target.value)} />
          </label>
        </fieldset>
        {transfer && !sameCurrency && from && to && (
          <p className="muted">
            La transferencia utilizará las tasas contables vigentes en la fecha indicada. Las diferencias en
            moneda base se registran en la cuenta de diferencias de cambio configurada.
          </p>
        )}
        {!transfer && (
          <p className="muted">
            Guarda el saldo del extracto y marca los movimientos que el banco haya confirmado hasta la fecha
            de corte.
          </p>
        )}
        <div className="form-actions">
          <button className="button primary" disabled={busy || (!!transfer && from === to)}>
            Guardar borrador
          </button>
          {doc ? (
            <button type="button" onClick={cancel} className="button secondary" disabled={busy}>
              Cancelar
            </button>
          ) : (
            <Link className="button secondary" to={back}>
              Cancelar
            </Link>
          )}
        </div>
      </form>
    </>
  )
}

function BankDetail({
  business,
  module,
  record,
  canEdit,
  ledger,
  modules,
}: {
  business: string
  module: Module
  record: string
  canEdit: boolean
  ledger: boolean
  modules: Module[]
}) {
  const presentation=usePresentation(business,module.code,record)
  const custom=useCustomDocumentValues(business,module.code,record)
  const client = useQueryClient(),
    navigate = useNavigate()
  const [editing, setEditing] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState<unknown>()
  const [reverse, setReverse] = useState(false),
    [reverseDate, setReverseDate] = useState(today()),
    [reason, setReason] = useState('')
  const key = ['business', business, module.code, 'detail', record]
  const query = useQuery({
    queryKey: key,
    queryFn: () => api<TreasuryDocument>(businessApi(business, module.code + '/' + record + '/')),
  })
  if (query.isPending) return <Loading />
  if (query.isError) return <ErrorMessage error={query.error} />
  const doc = query.data,
    transfer = isTransfer(doc),
    draft = doc.status === 'draft'
  if (editing)
    return <BankForm business={business} module={module} doc={doc} cancel={() => setEditing(false)} />
  const action = async (action: string, body: object = {}, remove = false) => {
    setBusy(true)
    setError(undefined)
    try {
      const updated = await api<TreasuryDocument>(
        businessApi(business, module.code + '/' + record + '/' + (remove ? '' : action + '/')),
        {
          method: remove ? 'DELETE' : 'POST',
          body: remove ? undefined : JSON.stringify(body),
          headers: { 'If-Match': `"${doc.version}"` },
        },
      )
      if (updated) client.setQueryData(key, updated)
      await client.invalidateQueries({ queryKey: ['business', business] })
      setReverse(false)
      if (remove) navigate(businessPath(business, module.code))
    } catch (error) {
      setError(error)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <Link className="back-link" to={businessPath(business, module.code)}>
        <ChevronLeft /> {module.label}
      </Link>
      <div className="page-heading">
        <div>
          <h1>{doc.reference || 'Transferencia sin referencia'}</h1>
          <p className="muted">
            {dateOf(doc)} · {status(doc)}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {transfer&&<DocumentPDFLink business={business} resource={module.code} id={record}/>}
          {canEdit && draft && (
            <>
              <button className="button secondary" onClick={() => setEditing(true)} disabled={busy}>
                Editar borrador
              </button>
              <button
                className="button primary"
                disabled={busy || (!transfer && formatDecimal(doc.totals.difference) !== '0')}
                onClick={() => {
                  if (
                    window.confirm(
                      transfer
                        ? '¿Contabilizar la transferencia entre estas cuentas?'
                        : '¿Confirmar el extracto conciliado y cerrar los movimientos hasta esta fecha?',
                    )
                  )
                    void action(transfer ? 'post' : 'confirm')
                }}
              >
                {transfer ? 'Contabilizar' : 'Confirmar conciliación'}
              </button>
              <button
                className="button plain"
                disabled={busy}
                onClick={() => {
                  if (window.confirm('¿Eliminar este borrador?')) void action('', {}, true)
                }}
              >
                Eliminar
              </button>
            </>
          )}
          {canEdit && doc.status === 'posted' && (
            <button disabled={busy} className="button secondary" onClick={() => setReverse(true)}>
              Revertir
            </button>
          )}
        </div>
      </div>
      {error != null && <ErrorMessage error={error} />}
      {reverse && (
        <form
          className="panel form-panel mb-4"
          onSubmit={(e) => {
            e.preventDefault()
            void action('reverse', transfer ? { effective_date: reverseDate, reason } : { reason })
          }}
        >
          <div className="form-grid">
            {transfer && (
              <label className="field">
                <span>Fecha de reversión</span>
                <input
                  type="date"
                  required
                  value={reverseDate}
                  onChange={(e) => setReverseDate(e.target.value)}
                />
              </label>
            )}
            <label className="field">
              <span>Motivo</span>
              <input required maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
          </div>
          <div className="form-actions">
            <button className="button primary" disabled={busy}>
              Confirmar reversión
            </button>
            <button type="button" className="button secondary" onClick={() => setReverse(false)}>
              Cancelar
            </button>
          </div>
        </form>
      )}
      {transfer ? (
        <section className="panel form-panel">
          <DocumentHeader presentation={presentation.data}/><DocumentFieldDisplay data={custom.data?.header} top/>
          <div className="treasury-transfer-flow">
            <div className="treasury-transfer-account">
              <span>Cuenta de origen</span>
              <h2>{doc.from_bank_name}</h2>
              <strong>{amount(doc.sent_amount, doc.from_currency)}</strong>
            </div>
            <ArrowRight className="treasury-transfer-arrow" aria-hidden="true" />
            <div className="treasury-transfer-account destination">
              <span>Cuenta de destino</span>
              <h2>{doc.to_bank_name}</h2>
              <strong>{amount(doc.received_amount, doc.to_currency)}</strong>
            </div>
          </div>
          {!draft &&
            (doc.from_currency !== doc.to_currency ||
              amount(doc.sent_base) !== amount(doc.sent_amount) ||
              amount(doc.received_base) !== amount(doc.received_amount)) && (
              <dl className="treasury-transfer-base">
                <div>
                  <dt>Crédito de origen en moneda base</dt>
                  <dd>{amount(doc.sent_base)}</dd>
                </div>
                <div>
                  <dt>Débito de destino en moneda base</dt>
                  <dd>{amount(doc.received_base)}</dd>
                </div>
              </dl>
            )}
          {doc.description && <p>{doc.description}</p>}
          {ledger && doc.posting_id && (
            <Link
              className="record-link"
              to={businessPath(business, 'ledger/' + doc.posting_id) + '?tab=postings'}
            >
              Ver asiento contable
            </Link>
          )}
          {ledger && doc.reversal_id && (
            <Link
              className="record-link ml-4"
              to={businessPath(business, 'ledger/' + doc.reversal_id) + '?tab=postings'}
            >
              Ver asiento de reversión
            </Link>
          )}
          <DocumentFieldDisplay data={custom.data?.header}/><DocumentFooter presentation={presentation.data}/>
        </section>
      ) : (
        <ReconciliationDetail
          business={business}
          doc={doc}
          canEdit={canEdit && draft}
          ledger={ledger}
          busy={busy}
          action={action}
        />
      )}
      <DocumentCustomFields business={business} resource={module.code} record={record} writable={module.can_edit} data={custom.data}/>
      {transfer&&presentation.data&&canEdit&&modules.some(item=>item.code==='document_templates'&&item.can_edit)&&<PresentationEditor business={business} resource={module.code} id={record} presentation={presentation.data}/>}
      {transfer&&modules.some(item=>item.code==='emails')&&<DocumentEmailPanel business={business} resource={module.code} id={record} canSend={doc.status==='posted'&&canEdit&&modules.some(item=>item.code==='emails'&&item.can_edit)}/>}
    </>
  )
}

function ReconciliationDetail({
  business,
  doc,
  canEdit,
  ledger,
  busy,
  action,
}: {
  business: string
  doc: Reconciliation
  canEdit: boolean
  ledger: boolean
  busy: boolean
  action: (name: string, body: object) => Promise<void>
}) {
  const [page, setPage] = useState(1)
  const query = useQuery({
    queryKey: ['business', business, 'bank_reconciliations', doc.id, 'movements', page],
    queryFn: () =>
      api<Page<BankMovement>>(
        businessApi(business, `bank_reconciliations/${doc.id}/movements/?page=${page}`),
      ),
  })
  const zero = formatDecimal(doc.totals.difference) === '0'
  const metrics = [
    ['Saldo del extracto', doc.statement_balance],
    ['Saldo conciliado', doc.totals.cleared_balance],
    ['Diferencia', doc.totals.difference],
  ]
  const ledgerMetrics = [
    ['Saldo contable', doc.totals.book_balance],
    ['Depósitos pendientes', doc.totals.pending_deposits],
    ['Retiros pendientes', doc.totals.pending_withdrawals],
  ]
  const update = (ids: string[], checked: boolean) =>
    action('selection', { posting_line_ids: ids, is_cleared: checked })
  const selectable = query.data?.results.filter((row) => !row.previously_cleared) ?? []
  return (
    <section className="panel">
      <div className="form-panel">
        <h2>{doc.bank_account_name}</h2>
        {doc.description && <p>{doc.description}</p>}
      </div>
      <div className="statement-metrics treasury-reconciliation">
        {metrics.map(([label, value]) => (
          <div
            key={label}
            className={
              label === 'Diferencia' ? (zero ? 'reconciliation-balanced' : 'reconciliation-difference') : ''
            }
          >
            <span>{label}</span>
            <strong>{amount(value, doc.currency_code)}</strong>
          </div>
        ))}
      </div>
      <dl className="treasury-ledger-metrics">
        {ledgerMetrics.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{amount(value, doc.currency_code)}</dd>
          </div>
        ))}
      </dl>
      <div className="treasury-reconciliation-note">
        <div role="status" className="muted">
          {busy && canEdit
            ? 'Guardando cambios…'
            : zero
              ? 'El saldo del extracto coincide con los movimientos conciliados.'
              : 'Marca los movimientos que aparecen en tu extracto. La diferencia debe quedar en cero.'}
        </div>
      </div>
      {query.isPending ? (
        <Loading />
      ) : query.isError ? (
        <ErrorMessage error={query.error} />
      ) : (
        <>
          {canEdit && (
            <div className="table-toolbar">
              <button
                className="button secondary"
                disabled={busy || !selectable.some((row) => !row.is_cleared)}
                onClick={() =>
                  void update(
                    selectable.filter((row) => !row.is_cleared).map((row) => row.id),
                    true,
                  )
                }
              >
                Marcar página
              </button>
              <button
                className="button plain"
                disabled={busy || !selectable.some((row) => row.is_cleared)}
                onClick={() =>
                  void update(
                    selectable.filter((row) => row.is_cleared).map((row) => row.id),
                    false,
                  )
                }
              >
                Desmarcar página
              </button>
            </div>
          )}
          <div className="table-scroll" tabIndex={0} role="region" aria-label="Movimientos para conciliar">
            <table>
              <thead>
                <tr>
                  <th>Conciliado</th>
                  <th>Fecha</th>
                  <th>Asiento</th>
                  <th>Concepto</th>
                  <th className="numeric">Ingreso</th>
                  <th className="numeric">Egreso</th>
                </tr>
              </thead>
              <tbody>
                {query.data.results.map((row) => (
                  <tr key={row.id}>
                    <td>
                      {canEdit ? (
                        <label className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            aria-label={`Conciliar movimiento ${row.reference} ${row.description}`}
                            checked={row.is_cleared}
                            disabled={busy || row.previously_cleared}
                            onChange={(e) => void update([row.id], e.target.checked)}
                          />
                          {row.previously_cleared ? 'Anterior' : row.is_cleared ? 'Sí' : 'Pendiente'}
                        </label>
                      ) : (
                        <span className={`status-tag ${row.is_cleared ? 'active' : 'partial'}`}>
                          {row.is_cleared ? 'Sí' : 'Pendiente'}
                        </span>
                      )}
                    </td>
                    <td>{row.effective_date}</td>
                    <td>
                      {ledger ? (
                        <Link
                          className="record-link"
                          to={businessPath(business, 'ledger/' + row.posting_id) + '?tab=postings'}
                        >
                          {row.reference}
                        </Link>
                      ) : (
                        row.reference
                      )}
                    </td>
                    <td>{row.description}</td>
                    <td className="numeric">{amount(row.debit)}</td>
                    <td className="numeric">{amount(row.credit)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!query.data.results.length && <Empty>No hay movimientos hasta la fecha de corte.</Empty>}
          <Pager data={query.data} page={page} setPage={setPage} />
        </>
      )}
    </section>
  )
}
