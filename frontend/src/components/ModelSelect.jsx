import { useEffect, useState } from 'react'
import { apiError, getModels } from '../services/api'

export function useModelCatalog(analysisOnly = false) {
  const [models, setModels] = useState(null)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState('')

  useEffect(() => {
    let active = true
    getModels().then((entries) => {
      if (!active) return
      const catalog = analysisOnly ? entries.filter((entry) => entry.analysis) : entries
      setModels(catalog)
      setSelected(catalog.find((entry) => entry.available)?.id ?? '')
    }).catch((error) => active && setError(apiError(error)))
    return () => { active = false }
  }, [analysisOnly])

  return { models, error, selected, setSelected }
}

export default function ModelSelect({ models, selected, onChange, disabled }) {
  if (!models?.length) return null
  return (
    <label className="geolens-field">
      Модель перспективности
      <select className="input" value={selected} disabled={disabled}
        onChange={(event) => onChange(event.target.value)}>
        {!selected && <option value="">Выберите модель</option>}
        {models.map((model) => (
          <option key={model.id} value={model.id} disabled={!model.available}>
            {model.label}{!model.available && ' — недоступна'}
          </option>
        ))}
      </select>
    </label>
  )
}