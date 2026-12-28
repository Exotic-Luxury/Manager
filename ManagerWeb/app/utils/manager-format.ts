import type { Money } from '#shared/types/manager'

export function businessPath(business: string, suffix = '') {
  return `/businesses/${encodeURIComponent(business)}${suffix}`
}

export function formatMoney(amount: Money | null | undefined) {
  if (!amount) return '—'
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(amount.value)
  if (!match) return `${amount.value}${amount.currency ? ` ${amount.currency}` : ''}`
  const [, sign, integer, fraction = ''] = match
  const grouped = BigInt(integer!).toLocaleString('es-CO')
  const decimals = fraction.padEnd(2, '0')
  return `${sign}${grouped},${decimals}${amount.currency ? ` ${amount.currency}` : ''}`
}

export function formatDate(value: string | null | undefined) {
  if (!value) return '—'
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value)
  return match ? `${match[3]}/${match[2]}/${match[1]}` : value
}

const statuses: Record<string, { label: string, color: 'success' | 'error' | 'warning' | 'neutral' }> = {
  paidinfull: { label: 'Pagado', color: 'success' },
  paid: { label: 'Pagado', color: 'success' },
  overdue: { label: 'Vencida', color: 'error' },
  unpaid: { label: 'Pendiente', color: 'warning' },
  overpaid: { label: 'Saldo a favor', color: 'warning' },
  draft: { label: 'Borrador', color: 'neutral' },
  inactive: { label: 'Inactivo', color: 'neutral' }
}

export function managerStatus(value: string | null | undefined) {
  return statuses[value?.replaceAll(' ', '').toLowerCase() ?? ''] ?? { label: value || 'Sin estado', color: 'neutral' as const }
}
