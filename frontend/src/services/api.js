import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  headers: {
    'Content-Type': 'application/json',
  },
})

// GeoLens API: бэкенд FastAPI, прокси Vite /api -> localhost:8000.
// Эндпоинты: /api/health, /api/deposits, /api/cell, /api/stats,
// /api/scores.png, /api/scores.csv (Р-5).

export async function getHealth() {
  const { data } = await api.get('/health')
  return data
}

export async function getDeposits() {
  const { data } = await api.get('/deposits')
  return data
}

export async function getModels() {
  const { data } = await api.get('/models')
  return data
}

export async function getModelsAnalytics() {
  const { data } = await api.get('/models/analytics')
  return data
}

// model: 'woe' | 'xgboost' (по умолчанию woe — как раньше)
export async function getCell(latitude, longitude, model = 'woe') {
  const { data } = await api.get('/cell', {
    params: { latitude, longitude, model },
  })
  return data
}

export async function getStats() {
  const { data } = await api.get('/stats')
  return data
}

export async function getModelAnalysis(model, signal) {
  const { data } = await api.get(`/models/${encodeURIComponent(model)}/analysis`, { signal })
  return data
}

export function apiError(error) {
  const detail = error.response?.data?.detail
  if (typeof detail === 'string') return detail
  return error.response ? 'Сервер вернул ошибку. Повторите запрос.' : 'Нет связи с GeoLens API.'
}

export function getScoresPngUrl(model = 'woe') {
  return `/api/scores.png?model=${model}`
}

// Голый растр для оверлея на карте: пиксели ровно по границам площади.
// scores.png для этого не годится — у него заголовок, оси и шкала.
export function getScoresMapPngUrl(model = 'woe') {
  return `/api/scores-map.png?model=${model}`
}

export function getScoresCsvUrl(model = 'woe') {
  return `/api/scores.csv?model=${model}`
}

export default api
