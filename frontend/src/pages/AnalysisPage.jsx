import { useEffect, useState } from 'react'
import ModelSelect, { useModelCatalog } from '../components/ModelSelect'
import { apiError, getModelAnalysis } from '../services/api'
import { formatNumber } from '../services/format'
import '../styles/AnalysisPage.css'

function Contributions({ data }) {
  const min = data.ticks.at(0)
  const max = data.ticks.at(-1)
  const position = (value) => max === min ? 0 : (value - min) / (max - min) * 100
  const zero = position(0)

  return (
    <section className="geolens-panel">
      <h2>Вклад признаков</h2>
      <p className="contribution-axis-title">{data.axis}</p>
      <div className="contribution-chart" role="list" aria-label="Вклад по признакам">
        {data.contributions.map(({ id, label, value }) => (
          <div key={id} className="contribution-row" role="listitem">
            <span>{label}</span>
            <div className="contribution-track" aria-hidden="true" style={{ '--zero': `${zero}%` }}>
              <span className={value < 0 ? 'bar-negative' : 'bar-positive'} style={{
                left: `${Math.min(zero, position(value))}%`,
                width: `${Math.abs(position(value) - zero)}%`,
              }} />
            </div>
            <strong>{formatNumber(value)}</strong>
          </div>
        ))}
      </div>
      <div className="contribution-row" aria-hidden="true">
        <span />
        <div className="contribution-axis">
          {data.ticks.map((tick) => (
            <span key={tick} style={{ left: `${position(tick)}%` }}>{formatNumber(tick)}</span>
          ))}
        </div>
      </div>
    </section>
  )
}

export default function AnalysisPage() {
  const { models, selected, setSelected, error: catalogError } = useModelCatalog(true)
  const [analysis, setAnalysis] = useState(null)
  const [failure, setFailure] = useState(null)
  const data = analysis?.model.id === selected ? analysis : null
  const error = catalogError || (failure?.model === selected ? failure.message : '')

  useEffect(() => {
    if (!selected) return
    const request = new AbortController()
    setAnalysis(null)
    setFailure(null)
    getModelAnalysis(selected, request.signal).then(setAnalysis).catch((error) => {
      if (!request.signal.aborted) setFailure({ model: selected, message: apiError(error) })
    })
    return () => request.abort()
  }, [selected])

  return (
    <div className="analysis-page">
      <div className="page-header"><h1>Анализ</h1></div>
      <ModelSelect models={models} selected={selected} onChange={setSelected} />
      {models?.filter((model) => !model.available && model.error).map((model) => (
        <p className="model-note" key={model.id}>{model.label} — {model.error}</p>
      ))}
      {error && <p role="alert">{error}</p>}
      {!error && (!models || (selected && !data)) && <p role="status">Загрузка анализа…</p>}
      {data && (
        <div className="analysis-grid">
          <section className="geolens-panel">
            <h2>Обучение модели</h2>
            <dl className="training-stats">
              {data.training.map(({ label, value }) => (
                <div key={label}><dt>{label}</dt><dd>{formatNumber(value)}</dd></div>
              ))}
            </dl>
            {data.note && <p className="model-note">{data.note}</p>}
          </section>
          {data.contributions.length > 0 && <Contributions data={data} />}
        </div>
      )}
    </div>
  )
}