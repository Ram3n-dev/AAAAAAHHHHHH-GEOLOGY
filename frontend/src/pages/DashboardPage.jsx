import { useEffect, useState } from 'react'
import { MapPin, Grid, Brain, Mountain } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { apiError, getStats } from '../services/api'
import { formatNumber } from '../services/format'
import '../styles/DashboardPage.css'

export default function DashboardPage() {
  const [stats, setStats] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    getStats().then((data) => active && setStats(data))
      .catch((error) => active && setError(apiError(error)))
    return () => { active = false }
  }, [])

  const cards = stats && [
    ['Территория', stats.territory, MapPin],
    ['Ячеек территории', formatNumber(stats.cells), Grid],
    ['Моделей ML', formatNumber(stats.model_count), Brain],
    ['Известных месторождений', formatNumber(stats.deposits), Mountain],
  ]
  const histogram = stats?.histogram
  const bins = histogram?.bins.map((bin) => ({
    ...bin,
    label: `${formatNumber(bin.lower)} … ${formatNumber(bin.upper)}`,
  }))

  return (
    <div className="dashboard-page">
      <div className="page-header"><h1>Dashboard</h1></div>
      {error && <p role="alert">{error}</p>}
      {!stats && !error && <p role="status">Загрузка статистики…</p>}
      {cards && (
        <div className="summary-grid">
          {cards.map(([label, value, Icon]) => (
            <article className="geolens-panel summary-card" key={label}>
              <Icon size={20} aria-hidden="true" />
              <div><p>{label}</p><strong>{value}</strong></div>
            </article>
          ))}
        </div>
      )}
      {bins?.length > 0 && (
        <section className="geolens-panel score-histogram">
          <h2>Распределение оценок перспективности</h2>
          <p>Сырые оценки — {histogram.model}. По вертикали — число ячеек.</p>
          <div className="histogram-chart">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={bins} barCategoryGap={0} margin={{ left: 10, right: 24, bottom: 20 }}>
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="lower" tickFormatter={formatNumber} stroke="var(--text-secondary)"
                  label={{ value: 'Нижняя граница интервала оценки', position: 'bottom', fill: 'var(--text-secondary)' }} />
                <YAxis ticks={histogram.ticks} domain={histogram.ticks} tickFormatter={formatNumber}
                  stroke="var(--text-secondary)" />
                <Tooltip
                  labelFormatter={(_, items) => items[0]?.payload.label}
                  formatter={(count) => [formatNumber(count), 'Ячеек']}
                  cursor={{ fill: 'var(--accent-soft)' }}
                  contentStyle={{ background: 'var(--bg-main)', borderColor: 'var(--border)' }}
                  itemStyle={{ color: 'var(--text-primary)' }}
                />
                <Bar dataKey="count" fill="var(--accent)" stroke="var(--bg-main)" isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <details className="histogram-values">
            <summary>Значения по интервалам</summary>
            <dl>{bins.map((bin) => (
              <div key={bin.lower}><dt>{bin.label}</dt><dd>{formatNumber(bin.count)}</dd></div>
            ))}</dl>
          </details>
        </section>
      )}
    </div>
  )
}
