import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, businessApi, businessPath, formatDecimal, type Module, type Page } from '../shared/api'
import type { components } from '../shared/generated'
import { Empty, ErrorMessage, Loading, Pager } from '../shared/ui'
import { RelationControl } from './catalogs'

type Schema = components['schemas']
type Note = Schema['CreditNote'] | Schema['DebitNote']
type Application = Schema['NoteApplicationOutput']
const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Bogota' })
const money = (value: string) => formatDecimal(value)

export function NoteCredit({
  business,
  module,
  modules,
  note,
}: {
  business: string
  module: Module
  modules: Module[]
  note: Note
}) {
  const [page, setPage] = useState(1)
  const [mode, setMode] = useState<'invoice' | 'bank' | null>(null)
  const [destination, setDestination] = useState(''),
    [currency, setCurrency] = useState('')
  const [date, setDate] = useState(today()),
    [amount, setAmount] = useState(''),
    [settlement, setSettlement] = useState('')
  const [description, setDescription] = useState(''),
    [error, setError] = useState<unknown>(),
    [busy, setBusy] = useState(false)
  const [reversal, setReversal] = useState<Application>(),
    [reason, setReason] = useState('')
  const invoiceResource = module.code === 'credit_notes' ? 'sales_invoices' : 'purchase_invoices'
  const access = (resource: string) => modules.some((item) => item.code === resource)
  const endpoint = `${module.code}/${note.id}/`
  const client = useQueryClient()
  const query = useQuery({
    queryKey: ['business', business, module.code, note.id, 'applications', page],
    queryFn: () => api<Page<Application>>(businessApi(business, endpoint + `applications/?page=${page}`)),
  })
  const canApply = module.can_edit && note.status === 'posted' && money(note.available_credit) !== '0'
  const sameCurrency = currency === note.currency_code && !!currency
  const clear = () => {
    setMode(null)
    setDestination('')
    setCurrency('')
    setAmount('')
    setSettlement('')
    setDescription('')
    setReversal(undefined)
    setReason('')
    setDate(today())
  }
  async function action(operation: string, data: object) {
    setBusy(true)
    setError(undefined)
    try {
      await api<Application>(businessApi(business, endpoint + operation + '/'), {
        method: 'POST',
        body: JSON.stringify(data),
        headers: { 'If-Match': `"${note.version}"` },
      })
      clear()
      await client.invalidateQueries({ queryKey: ['business', business] })
    } catch (error) {
      setError(error)
    } finally {
      setBusy(false)
    }
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    void action('apply_credit', {
      effective_date: date,
      amount,
      settlement_amount: sameCurrency ? amount : settlement,
      description,
      invoice_id: mode === 'invoice' ? destination : null,
      bank_account_id: mode === 'bank' ? destination : null,
    })
  }
  if (note.status === 'draft') return null
  return (
    <section className="panel form-panel mt-5 no-print" aria-labelledby="note-credit-title">
      <div className="document-section-heading">
        <div>
          <h2 id="note-credit-title">Aplicaciones del saldo a favor</h2>
          <p className="muted small">
            Disponible {money(note.available_credit)} {note.currency_code}
          </p>
        </div>
        {canApply && !mode && !reversal && (
          <div className="flex flex-wrap gap-2">
            {access(invoiceResource) && (
              <button className="button secondary" onClick={() => setMode('invoice')}>
                Aplicar a factura
              </button>
            )}
            {access('bank_and_cash_accounts') && (
              <button className="button secondary" onClick={() => setMode('bank')}>
                Devolución bancaria
              </button>
            )}
          </div>
        )}
      </div>
      {error != null && <ErrorMessage error={error} />}
      {mode && (
        <form className="note-credit-form" onSubmit={submit}>
          <fieldset disabled={busy} className="form-grid">
            <label className="field">
              <span>Fecha</span>
              <input type="date" value={date} required onChange={(event) => setDate(event.target.value)} />
            </label>
            <RelationControl
              business={business}
              endpoint={mode === 'invoice' ? invoiceResource : 'bank_and_cash_accounts'}
              label={mode === 'invoice' ? 'Factura pendiente' : 'Banco o caja'}
              value={destination}
              required
              filter={(row) =>
                mode === 'invoice'
                  ? row.status === 'posted' &&
                    row.party_id === note.party_id &&
                    money(String(row.outstanding ?? '0')) !== '0'
                  : row.is_active !== false
              }
              labelFor={(row) =>
                mode === 'invoice'
                  ? `${row.reference ?? row.id} · ${money(String(row.outstanding))} ${row.currency_code}`
                  : `${row.code} · ${row.name} · ${row.currency_code}`
              }
              onChange={(value, row) => {
                setDestination(value)
                setCurrency(String(row?.currency_code ?? ''))
              }}
            />
            <label className="field">
              <span>Saldo a aplicar {note.currency_code}</span>
              <input
                inputMode="decimal"
                required
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
              />
            </label>
            {!sameCurrency && (
              <label className="field">
                <span>Importe de destino {currency}</span>
                <input
                  inputMode="decimal"
                  required
                  value={settlement}
                  onChange={(event) => setSettlement(event.target.value)}
                />
              </label>
            )}
            <label className="field col-span-full">
              <span>Concepto</span>
              <input
                maxLength={255}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
              />
            </label>
          </fieldset>
          <div className="form-actions">
            <button className="button primary" disabled={busy}>
              {mode === 'invoice' ? 'Confirmar aplicación' : 'Registrar devolución'}
            </button>
            <button type="button" className="button secondary" onClick={clear} disabled={busy}>
              Cancelar
            </button>
          </div>
        </form>
      )}
      {reversal && (
        <form
          className="note-credit-form"
          onSubmit={(event) => {
            event.preventDefault()
            void action('reverse_application', { application_id: reversal.id, effective_date: date, reason })
          }}
        >
          <fieldset className="form-grid" disabled={busy}>
            <label className="field">
              <span>Fecha de reversión</span>
              <input type="date" required value={date} onChange={(event) => setDate(event.target.value)} />
            </label>
            <label className="field">
              <span>Motivo</span>
              <input
                required
                maxLength={255}
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
            </label>
          </fieldset>
          <div className="form-actions">
            <button className="button primary" disabled={busy}>
              Revertir aplicación
            </button>
            <button className="button secondary" type="button" onClick={clear} disabled={busy}>
              Cancelar
            </button>
          </div>
        </form>
      )}
      {query.isPending ? (
        <Loading />
      ) : query.isError ? (
        <ErrorMessage error={query.error} />
      ) : query.data.results.length ? (
        <>
          <div className="table-scroll" role="region" aria-label="Movimientos de aplicación" tabIndex={0}>
            <table>
              <thead>
                <tr>
                  <th>Fecha</th>
                  <th>Destino</th>
                  <th className="numeric">Crédito utilizado</th>
                  <th>Estado</th>
                  <th>Asiento</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {query.data.results.map((row) => (
                  <tr key={row.id}>
                    <td>{row.effective_date}</td>
                    <td>
                      {row.invoice_id ? (
                        access(invoiceResource) ? (
                          <Link
                            className="record-link"
                            to={businessPath(business, invoiceResource + '/' + row.invoice_id)}
                          >
                            {row.invoice_reference ?? 'Factura'}
                          </Link>
                        ) : (
                          (row.invoice_reference ?? 'Factura')
                        )
                      ) : (
                        (row.bank_account_name ?? 'Devolución bancaria')
                      )}
                    </td>
                    <td className="numeric">
                      {money(row.amount)} {note.currency_code}
                    </td>
                    <td>
                      <span className={`status-tag ${row.reversal_date ? '' : 'active'}`}>
                        {row.reversal_date ? 'Revertida' : 'Confirmada'}
                      </span>
                    </td>
                    <td>
                      {row.posting_id && access('ledger') ? (
                        <Link
                          className="record-link"
                          to={businessPath(business, 'ledger/' + row.posting_id) + '?tab=postings'}
                        >
                          Ver asiento
                        </Link>
                      ) : row.posting_id ? (
                        'Contabilizada'
                      ) : (
                        'Compensación de saldos'
                      )}
                      {row.reversal_id && access('ledger') && (
                        <div>
                          <Link
                            className="record-link"
                            to={businessPath(business, 'ledger/' + row.reversal_id) + '?tab=postings'}
                          >
                            Ver reverso
                          </Link>
                        </div>
                      )}
                    </td>
                    <td>
                      {module.can_edit &&
                        note.status === 'posted' &&
                        !row.reversal_date &&
                        !mode &&
                        !reversal && (
                          <button
                            className="button plain"
                            disabled={busy}
                            onClick={() => {
                              setDate(today())
                              setReversal(row)
                            }}
                          >
                            Revertir
                          </button>
                        )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager data={query.data} page={page} setPage={setPage} />
        </>
      ) : (
        <Empty>Sin aplicaciones posteriores a la emisión de la nota.</Empty>
      )}
    </section>
  )
}
