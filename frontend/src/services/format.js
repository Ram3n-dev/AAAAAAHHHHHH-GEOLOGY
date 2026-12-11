const numberFormat = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 6 })

export function formatNumber(value) {
  return typeof value === 'number' ? numberFormat.format(value) : value
}