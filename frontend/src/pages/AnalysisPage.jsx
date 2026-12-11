
import { useEffect, useState } from 'react'
import ModelSelect, { useModelCatalog } from '../components/ModelSelect'
import { apiError, getModelAnalysis } from '../services/api'
import { formatNumber } from '../services/format'
import '../styles/AnalysisPage.css'

// Перевод названий моделей
function getModelLabel(model) {
  const id = String(model.id ?? '').toLowerCase()
  const label = String(model.label ?? '').toLowerCase()

  if (
    id === 'woe' ||
    id.includes('weight_of_evidence') ||
    label.includes('weight of evidence') ||
    label.includes('весы доказательств')
  ) {
    return 'Метод весов доказательств'
  }

  return model.label
}

// Перевод названий параметров обучения
const TRAINING_LABELS = {
  'n_estimators': 'Количество деревьев',
  'learning_rate': 'Скорость обучения',
  'max_depth': 'Максимальная глубина дерева',
  'min_child_weight': 'Минимальный вес дочернего узла',
  'subsample': 'Доля обучающих объектов',
  'colsample_bytree': 'Доля признаков для дерева',
  'reg_lambda': 'L2-регуляризация',
  'gamma': 'Минимальное снижение ошибки для разделения',
  'seed': 'Начальное значение генератора случайных чисел',
  'oof': 'Проверка качества (OOF)',
  'проверка качества': 'Проверка качества',
  'месторождений': 'Месторождений',
  'ячеек': 'Ячеек',
  'признаков': 'Признаков',
}

function getTrainingLabel(label) {
  const key = String(label).trim().toLowerCase()
  return TRAINING_LABELS[key] ?? label
}

function Contributions({ data }) {
  const min = data.ticks.at(0)
  const max = data.ticks.at(-1)

  const position = (value) =>
    max === min ? 0 : (value - min) / (max - min) * 100

  const zero = position(0)

  return (
    <section className="geolens-panel">
      <h2>Вклад признаков</h2>
      <p className="contribution-axis-title">{data.axis}</p>

      <div
        className="contribution-chart"
        role="list"
        aria-label="Вклад по признакам"
      >
        {data.contributions.map(({ id, label, value }) => (
          <div key={id} className="contribution-row" role="listitem">
            <span>{label}</span>

            <div
              className="contribution-track"
              aria-hidden="true"
              style={{ '--zero': `${zero}%` }}
            >
              <span
                className={value < 0 ? 'bar-negative' : 'bar-positive'}
                style={{
                  left: `${Math.min(zero, position(value))}%`,
                  width: `${Math.abs(position(value) - zero)}%`,
                }}
              />
            </div>

            <strong>{formatNumber(value)}</strong>
          </div>
        ))}
      </div>

      <div className="contribution-row" aria-hidden="true">
        <span />

        <div className="contribution-axis">
          {data.ticks.map((tick) => (
            <span
              key={tick}
              style={{ left: `${position(tick)}%` }}
            >
              {formatNumber(tick)}
            </span>
          ))}
        </div>
      </div>
    </section>
  )
}

export default function AnalysisPage() {
  const {
    models,
    selected,
    setSelected,
    error: catalogError,
  } = useModelCatalog(true)

  const [analysis, setAnalysis] = useState(null)
  const [failure, setFailure] = useState(null)

  // Меняем только отображаемые названия, ID моделей остаются прежними
  const displayModels = models?.map((model) => ({
    ...model,
    label: getModelLabel(model),
  }))

  const data = analysis?.model.id === selected ? analysis : null

  const error =
    catalogError ||
    (failure?.model === selected ? failure.message : '')

  useEffect(() => {
    if (!selected) return

    const request = new AbortController()

    setAnalysis(null)
    setFailure(null)

    getModelAnalysis(selected, request.signal)
      .then(setAnalysis)
      .catch((error) => {
        if (!request.signal.aborted) {
          setFailure({
            model: selected,
            message: apiError(error),
          })
        }
      })

    return () => request.abort()
  }, [selected])

  return (
    <div className="analysis-page">
      <div className="page-header">
        <h1>Анализ</h1>
      </div>

      <ModelSelect
        models={displayModels}
        selected={selected}
        onChange={setSelected}
      />

      {displayModels
        ?.filter((model) => !model.available && model.error)
        .map((model) => (
          <p className="model-note" key={model.id}>
            {model.label} — {model.error}
          </p>
        ))}

      {error && <p role="alert">{error}</p>}

      {!error && (!models || (selected && !data)) && (
        <p role="status">Загрузка анализа…</p>
      )}

      {data && (
        <div className="analysis-grid">
          <section className="geolens-panel">
            <h2>Обучение модели</h2>

            <dl className="training-stats">
              {data.training.map(({ label, value }) => (
                <div key={label}>
                  <dt>{getTrainingLabel(label)}</dt>
                  <dd>{formatNumber(value)}</dd>
                </div>
              ))}
            </dl>

            {data.note && (
              <p className="model-note">{data.note}</p>
            )}
          </section>

          {data.contributions.length > 0 && (
            <Contributions data={data} />
          )}
        </div>
      )}
    </div>
  )
}
