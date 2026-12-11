import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  Brain,
  Database,
  GitBranch,
  Layers,
  Scale,
  Target,
  RefreshCw,
  ArrowUpRight,
} from 'lucide-react'
import { getModelsAnalytics } from '../services/api'
import '../styles/ModelsPage.css'

const modelInfo = {
  woe: {
    name: 'Весы доказательств (WoE)',
    Icon: Scale,
    description:
      'Метод сопоставляет, как часто значения геологических признаков встречаются в ячейках с известными месторождениями и на остальной территории. Для каждого диапазона признака или группы пород рассчитывается вес. Итоговая оценка ячейки считается как сумма весов шести признаков.',
  },
  xgboost: {
    name: 'XGBoost + SHAP',
    Icon: GitBranch,
    description:
      'Ансамбль деревьев решений выявляет сочетания геологических признаков, связанные с известными месторождениями. Метод SHAP помогает объяснить оценку отдельной ячейки: показывает, какие признаки повышают её, а какие понижают.',
  },
  blend: {
    name: 'Совместная оценка',
    Icon: Layers,
    description:
      'Метод объединяет результаты WoE и XGBoost. Оценки каждого метода переводятся в относительные ранги на территории, после чего ранги усредняются. Так формируется единый рейтинг, сочетающий два подхода.',
  },
}

const columns = [
  { key: 'top_1', label: 'Топ-1%' },
  { key: 'top_5', label: 'Топ-5%' },
  { key: 'top_10', label: 'Топ-10%' },
]

const fmt = (value, digits = 2) => {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—'
  return new Intl.NumberFormat('ru-RU', { maximumFractionDigits: digits }).format(value)
}

export default function ModelsPage() {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [expandedModel, setExpandedModel] = useState(null)

  useEffect(() => {
    let isMounted = true

    getModelsAnalytics()
      .then((result) => {
        if (isMounted) setData(result)
      })
      .catch((err) => {
        if (isMounted) {
          setError(err.response?.data?.detail || err.message || 'Не удалось загрузить данные')
        }
      })
      .finally(() => {
        if (isMounted) setLoading(false)
      })

    return () => {
      isMounted = false
    }
  }, [])

  if (loading) {
    return (
      <main className="models-page mp-state">
        <RefreshCw className="mp-spin" />
        <span>Загрузка данных…</span>
      </main>
    )
  }

  if (error) {
    return (
      <main className="models-page mp-state">
        <AlertTriangle />
        <h1>Не удалось загрузить данные</h1>
        <p>{error}</p>
      </main>
    )
  }

  if (!data) return null

  const project = data.project || {}
  const validation = data.validation || {}

  return (
    <main className="models-page">
      <header className="mp-header">
        <div>
          <h1>Методы оценки перспективности</h1>
          <p>
            Сравнение методов ранжирования участков Енисейского кряжа
            по совокупности геологических признаков.
          </p>
        </div>
      </header>

      <section className="mp-kpis">
        <article>
          <Brain />
          <strong>{data.models?.length ?? 3}</strong>
          <span>Метода оценки</span>
        </article>
        <article>
          <Database />
          <strong>{fmt(project.cells, 0)}</strong>
          <span>Ячеек размером 1 × 1 км</span>
        </article>
        <article>
          <Target />
          <strong>{fmt(project.deposits, 0)}</strong>
          <span>Известных месторождений</span>
        </article>
        <article>
          <Layers />
          <strong>{fmt(validation.folds, 0)}</strong>
          <span>Пространственных блоков проверки</span>
        </article>
      </section>

      <section className="mp-section">
        <div className="mp-heading">
          <div>
            <h2>Методы оценки</h2>
            <p>Каждый метод рассчитывает рейтинг перспективности для всех ячеек территории.</p>
          </div>
        </div>

        <div className="mp-models">
          {['woe', 'xgboost', 'blend'].map((id) => {
            const item = modelInfo[id]
            const Icon = item.Icon
            const isExpanded = expandedModel === id

            return (
              <article className={`mp-card ${isExpanded ? 'mp-expanded' : ''}`} key={id}>
                <div className="mp-card-title">
                  <span className="mp-method-icon"><Icon size={22} /></span>
                  <h3>{item.name}</h3>
                </div>
                <p className="mp-card-summary">
                  {id === 'woe' && 'Статистический метод, основанный на частоте сочетаний признаков у известных месторождений.'}
                  {id === 'xgboost' && 'Модель на основе деревьев решений, выявляющая сложные сочетания геологических признаков.'}
                  {id === 'blend' && 'Общий рейтинг, объединяющий результаты статистического метода и машинного обучения.'}
                </p>
                <button
                  type="button"
                  className="mp-text-button"
                  onClick={() => setExpandedModel(isExpanded ? null : id)}
                  aria-expanded={isExpanded}
                >
                  {isExpanded ? 'Скрыть подробности' : 'Подробнее'}
                  <ArrowUpRight size={14} />
                </button>
                {isExpanded && (
                  <div className="mp-card-details">
                    <p>{item.description}</p>
                  </div>
                )}
              </article>
            )
          })}
        </div>
      </section>

      <section className="mp-section">
        <div className="mp-heading">
          <div>
            <h2>Результаты пространственной проверки</h2>
            <p>
              Число известных месторождений, попавших в верхние доли рейтинга
              перспективности территории.
            </p>
          </div>
        </div>

        <div className="mp-table-wrap">
          <table className="mp-table">
            <thead>
              <tr>
                <th>Метод</th>
                {columns.map((column) => (
                  <th key={column.key}>{column.label} площади</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {['woe', 'xgboost', 'blend'].map((id) => (
                <tr key={id}>
                  <td>{modelInfo[id].name}</td>
                  {columns.map(({ key }) => {
                    const metric = validation.metrics?.[id]?.[key]
                    return (
                      <td key={key}>
                        {metric
                          ? `${fmt(metric.found_expected)} из ${fmt(metric.n_deposits, 0)}`
                          : 'Нет данных'}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="mp-baseline">
          <span>
            Для случайного выбора ожидаемые значения составляют:{' '}
            {columns
              .map(({ key, label }) => `${label} — ${fmt(validation.random_baseline?.[key])}`)
              .join('; ')}{' '}
            месторождения.
          </span>
        </div>

        <p className="mp-footnote">
          Результаты относятся к конкретному пространственному протоколу и ограниченному числу известных объектов.
        </p>
      </section>

      <section className="mp-section">
        <div className="mp-heading">
          <div>
            <h2>Что важно учитывать при интерпретации</h2>
          </div>
          <AlertTriangle />
        </div>
        <div className="mp-warnings">
          <article>
            <h3>Ограниченное число известных месторождений</h3>
            <p>
              Пространственная проверка выполнена на 11 известных месторождениях.
              При таком объёме данных результат может заметно меняться даже при
              изменении положения одного объекта в рейтинге. Поэтому показатели
              следует рассматривать как ориентир для выделения участков,
              требующих дальнейшего геологического изучения.
            </p>
          </article>
          <article>
            <h3>Рейтинг не равен вероятности</h3>
            <p>
              Высокое положение ячейки в рейтинге означает, что её сочетание
              признаков модель считает более сходным с условиями известных
              месторождений. Это не является численной вероятностью обнаружения
              месторождения и требует геологической проверки.
            </p>
          </article>
        </div>
      </section>
    </main>
  )
}
