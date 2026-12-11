import { Brain, Cpu, CheckCircle } from 'lucide-react'
import { useModelCatalog } from '../components/ModelSelect'
import '../styles/PlaceholderPage.css'

export default function ModelsPage() {
  const { models, error } = useModelCatalog()

  return (
    <div className="placeholder-page">
      <div className="page-header"><h1>Модели машинного обучения</h1></div>
      {error && <p role="alert">{error}</p>}
      {!models && !error && <p role="status">Загрузка моделей…</p>}
      <div className="models-grid">
        {models?.map((model) => (
          <div key={model.id} className="model-card">
            <Brain size={32} className="model-icon" />
            <h3>{model.label}</h3>
            <div className={`model-status status-${model.available ? 'trained' : 'inactive'}`}>
              {model.available ? <><CheckCircle size={16} />Доступна</> : <><Cpu size={16} />Недоступна</>}
            </div>
            {model.version && <p className="model-accuracy">Версия {model.version}</p>}
            {model.explanation && <p>{model.explanation}</p>}
          </div>
        ))}
      </div>
    </div>
  )
}