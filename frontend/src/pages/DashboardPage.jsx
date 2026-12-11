
import { useEffect, useState } from 'react'
import { MapPin, Grid, Brain, Mountain } from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { apiError, getStats } from '../services/api'
import { formatNumber } from '../services/format'
import '../styles/DashboardPage.css'

function formatModelName(model) {
  if (!model) return '—'

  const normalized = String(model).trim().toLowerCase()

  if (
    normalized === 'weights of evidence' ||
    normalized === 'woe' ||
    normalized === 'weights_of_evidence'
  ) {
    return 'Метод весов доказательств'
  }

  return model
}

export default function DashboardPage() {
  const [stats, setStats] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true

    getStats()
      .then((data) => active && setStats(data))
      .catch((error) => active && setError(apiError(error)))

    return () => {
      active = false
    }
  }, [])

  const cards = stats && [
    ['Территория', stats.territory, MapPin],
    ['Ячеек территории', formatNumber(stats.cells), Grid],
    ['Моделей ML', formatNumber(stats.model_count), Brain],
    ['Известных месторождений', formatNumber(stats.deposits), Mountain],
  ]

  const histogram = stats?.histogram

  const bins = histogram?.bins?.map((bin) => ({
    ...bin,
    label: `${formatNumber(bin.lower)} … ${formatNumber(bin.upper)}`,
  }))

  return (
    <main className="dashboard-page">
      <header className="page-header">
        <h1>DASHBOURD</h1>
        <p>Общая информация</p>
      </header>

      {error && (
        <p className="dashboard-error" role="alert">
          {error}
        </p>
      )}

      {!stats && !error && (
        <p className="dashboard-loading" role="status">
          Загрузка статистики…
        </p>
      )}

      {cards && (
        <section className="summary-grid" aria-label="Основные показатели">
          {cards.map(([label, value, Icon]) => (
            <article className="geolens-panel summary-card" key={label}>
              <Icon size={21} aria-hidden="true" />

              <div className="summary-card-content">
                <p>{label}</p>
                <strong>{value}</strong>
              </div>
            </article>
          ))}
        </section>
      )}

      {bins?.length > 0 && (
        <section className="geolens-panel score-histogram">
          <div className="histogram-header">
            <div>
              <h2>Распределение оценок перспективности</h2>
              <p>
                Метод оценки: {formatModelName(histogram.model)}.
                По вертикали число ячеек.
              </p>
            </div>
          </div>

          <div className="histogram-chart">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={bins}
                barCategoryGap={0}
                margin={{ top: 12, left: 10, right: 24, bottom: 24 }}
              >
                <CartesianGrid
                  vertical={false}
                  stroke="var(--border)"
                  strokeDasharray="3 3"
                />

                <XAxis
                  dataKey="lower"
                  tickFormatter={formatNumber}
                  stroke="var(--text-secondary)"
                  tick={{ fill: 'var(--text-secondary)', fontSize: 11 }}
                  label={{
                    value: 'Нижняя граница интервала оценки',
                    position: 'bottom',
                    fill: 'var(--text-secondary)',
                    fontSize: 12,
                  }}
                />

                <YAxis
                  ticks={histogram.ticks}
                  domain={histogram.ticks}
                  tickFormatter={formatNumber}
                  stroke="var(--text-secondary)"
                  tick={{ fill: 'var(--text-secondary)', fontSize: 11 }}
                  width={55}
                />

                <Tooltip
                  labelFormatter={(_, items) => items[0]?.payload.label}
                  formatter={(count) => [formatNumber(count), 'Ячеек']}
                  cursor={{ fill: 'var(--accent-soft)' }}
                  contentStyle={{
                    background: 'var(--bg-main)',
                    borderColor: 'var(--border)',
                    borderRadius: 0,
                    color: 'var(--text-primary)',
                  }}
                  itemStyle={{ color: 'var(--text-primary)' }}
                  labelStyle={{ color: 'var(--text-primary)' }}
                />

                <Bar
                  dataKey="count"
                  fill="var(--accent)"
                  stroke="var(--bg-main)"
                  isAnimationActive={false}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>

          <details className="histogram-values">
            <summary>Значения по интервалам</summary>

            <dl>
              {bins.map((bin) => (
                <div key={bin.lower}>
                  <dt>{bin.label}</dt>
                  <dd>{formatNumber(bin.count)}</dd>
                </div>
              ))}
            </dl>
          </details>
        </section>
      )}
    </main>
  )
}
