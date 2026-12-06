import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  MapContainer,
  TileLayer,
  Marker,
  Popup,
  ImageOverlay,
  useMap,
  useMapEvents,
} from 'react-leaflet'
import L from 'leaflet'
import {
  Layers,
  ZoomIn,
  ZoomOut,
  Maximize2,
  MapPinned,
  CircleDot,
  Activity,
  Check,
  X,
} from 'lucide-react'
import { useMapStore } from '../stores/mapStore'
import {
  getCell,
  getDeposits,
  getModels,
  getScoresMapPngUrl,
} from '../services/api'
import markerIcon from 'leaflet/dist/images/marker-icon.png'
import markerIcon2x from 'leaflet/dist/images/marker-icon-2x.png'
import markerShadow from 'leaflet/dist/images/marker-shadow.png'
import 'leaflet/dist/leaflet.css'
import '../styles/MapPage.css'

// Иконка маркера – отдельным L.Icon, а не через Icon.Default:
// дефолтная иконка Leaflet дописывает свой imagePath к заданному URL,
// и под Vite получается двойной путь вида
// /node_modules/leaflet/dist/images//node_modules/leaflet/dist/images/marker-icon.png.
// У обычного L.Icon такого дописывания нет.
const depositIcon = new L.Icon({
  iconUrl: markerIcon,
  iconRetinaUrl: markerIcon2x,
  shadowUrl: markerShadow,
  iconSize: [25, 41],
  iconAnchor: [12, 41],
  popupAnchor: [1, -34],
  shadowSize: [41, 41],
})

const DEFAULT_BOUNDS_PADDING = [40, 40]
const MAX_FIT_ZOOM = 12

// Границы картинки с оценками: охват центров ячеек площади.
// Сетка задана в метрах (EPSG:32646), так что это обзорная карта,
// а не геопривязанный растр.
const SCORES_BOUNDS = [
  [58.5, 92.3],
  [60.6, 95.0],
]

function isValidPosition(position) {
  return (
    Array.isArray(position) &&
    position.length >= 2 &&
    typeof position[0] === 'number' &&
    typeof position[1] === 'number' &&
    Number.isFinite(position[0]) &&
    Number.isFinite(position[1]) &&
    position[0] >= -90 &&
    position[0] <= 90 &&
    position[1] >= -180 &&
    position[1] <= 180
  )
}

function MapViewport({ allPositions }) {
  const map = useMap()

  useEffect(() => {
    if (!allPositions || allPositions.length === 0) return

    map.fitBounds(allPositions, {
      padding: DEFAULT_BOUNDS_PADDING,
      maxZoom: MAX_FIT_ZOOM,
    })
  }, [map, allPositions])

  return null
}

// Клик по карточке месторождения в сайдбаре: долететь до маркера.
function MapFlyTo({ target }) {
  const map = useMap()

  useEffect(() => {
    if (!target || !isValidPosition([target.latitude, target.longitude])) {
      return
    }

    map.flyTo([target.latitude, target.longitude], Math.max(map.getZoom(), 9))
  }, [map, target])

  return null
}

// Щелчок по карте: запрос оценки для ближайшей ячейки.
function MapClickHandler({ onPickCell }) {
  useMapEvents({
    click(event) {
      onPickCell(event.latlng.lat, event.latlng.lng)
    },
  })

  return null
}

function MapControls({ allPositions, baseLayer, onToggleBaseLayer }) {
  const map = useMap()
  const { setMapZoom } = useMapStore()

  const handleZoomIn = () => {
    map.zoomIn()
    setMapZoom(map.getZoom() + 1)
  }

  const handleZoomOut = () => {
    map.zoomOut()
    setMapZoom(Math.max(0, map.getZoom() - 1))
  }

  const handleFitBounds = () => {
    if (allPositions.length > 0) {
      map.fitBounds(allPositions, {
        padding: DEFAULT_BOUNDS_PADDING,
        maxZoom: MAX_FIT_ZOOM,
      })
    }
  }

  return (
    <div className="map-controls">
      <button
        type="button"
        className="control-btn"
        onClick={handleZoomIn}
        title="Приблизить"
        aria-label="Приблизить карту"
      >
        <ZoomIn size={19} />
      </button>

      <button
        type="button"
        className="control-btn"
        onClick={handleZoomOut}
        title="Отдалить"
        aria-label="Отдалить карту"
      >
        <ZoomOut size={19} />
      </button>

      <button
        type="button"
        className="control-btn"
        onClick={handleFitBounds}
        title="Показать все объекты"
        aria-label="Показать все объекты"
      >
        <Maximize2 size={18} />
      </button>

      <div className="map-controls-divider" />

      <button
        type="button"
        className={`control-btn ${
          baseLayer === 'humanitarian' ? 'active' : ''
        }`}
        onClick={onToggleBaseLayer}
        title="Изменить подложку карты"
        aria-label="Изменить подложку карты"
      >
        <Layers size={19} />
      </button>
    </div>
  )
}

function LayerToggle({
  checked,
  onChange,
  icon: Icon,
  title,
  description,
  count,
  color,
}) {
  return (
    <label className={`map-layer ${checked ? 'is-enabled' : ''}`}>
      <span
        className="layer-symbol"
        style={{ '--layer-color': color }}
        aria-hidden="true"
      >
        <Icon size={17} />
      </span>

      <span className="layer-copy">
        <span className="layer-title">{title}</span>
        <span className="layer-description">{description}</span>
      </span>

      {Number.isFinite(count) && (
        <span className="layer-count">{count}</span>
      )}

      <input
        className="layer-checkbox"
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        aria-label={title}
      />

      <span className="layer-switch" aria-hidden="true">
        <span />
      </span>
    </label>
  )
}

const FEATURE_NAMES = {
  elevation: { title: 'Высота над уровнем моря', unit: 'м' },
  magnetic: { title: 'Магнитное поле', unit: 'нТл' },
  gravity: { title: 'Гравитационное поле', unit: 'мГал' },
  lithology_group: { title: 'Тип горных пород', unit: '' },
  dist_fault_km: { title: 'Расстояние до ближайшего разлома', unit: 'км' },
  dist_contact_km: { title: 'Расстояние до границы разных пород', unit: 'км' },
}

const LITHOLOGY_NAMES = {
  terrigenous_metaterrigenous: 'терригенные и метатерригенные породы',
  mixed_terrigenous_carbonate: 'смешанные терригенно-карбонатные породы',
  high_grade_metamorphic: 'породы высокой степени метаморфизма',
  mafic_ultramafic: 'основные и ультраосновные породы',
  felsic_intrusive: 'кислые интрузивные породы',
  carbonate_metacarbonate: 'карбонатные и метакарбонатные породы',
  other_bedrock: 'прочие коренные породы',
  cover: 'рыхлые отложения чехла',
  unknown: 'тип не определён',
}

const MODEL_TEXT = {
  woe: {
    label: 'Веса доказательств',
    hint: 'Оценка складывается из весов, которые получает каждый класс признака.',
  },
  xgboost: {
    label: 'Градиентный бустинг',
    hint: 'Ансамбль решающих деревьев, вклад признаков рассчитан по Шепли.',
  },
  blend: {
    label: 'Совместная оценка',
    hint: 'Среднее положение участка в рейтингах двух методов: весов доказательств и градиентного бустинга.',
  },
}

function agreementOf(difference) {
  if (difference < 0.1) return { text: 'Методы согласуются', color: '#15803d' }
  if (difference < 0.3) return { text: 'Методы расходятся умеренно', color: '#ca8a04' }
  return { text: 'Методы расходятся сильно', color: '#b91c1c' }
}

function formatFeatureValue(feature, value) {
  if (value === null || value === undefined) return 'нет данных'
  if (feature === 'lithology_group') {
    return LITHOLOGY_NAMES[value] || String(value).replace(/_/g, ' ')
  }
  const unit = FEATURE_NAMES[feature]?.unit
  const number = typeof value === 'number' ? Number(value.toFixed(2)) : value
  return unit ? `${number} ${unit}` : String(number)
}

function levelOf(score) {
  if (score >= 0.9) return { text: 'Очень высокая', color: '#15803d' }
  if (score >= 0.7) return { text: 'Высокая', color: '#65a30d' }
  if (score >= 0.4) return { text: 'Средняя', color: '#ca8a04' }
  return { text: 'Низкая', color: '#b91c1c' }
}

function strengthOf(ratio) {
  if (ratio >= 0.6) return 'сильное'
  if (ratio >= 0.25) return 'умеренное'
  return 'слабое'
}


function FactorMark({ contribution, ratio }) {
  const up = contribution >= 0
  return (
    <span
      style={{ color: up ? '#15803d' : '#b91c1c', whiteSpace: 'nowrap' }}
      title={`${up ? 'Повышает' : 'Понижает'} оценку, влияние ${strengthOf(ratio)}`}
    >
      {(up ? '▲' : '▼').repeat(ratio >= 0.6 ? 3 : ratio >= 0.25 ? 2 : 1)}
    </span>
  )
}

function prepareFactors(items) {
  const sorted = [...(items || [])].sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution))
  const maxAbs = Math.max(...sorted.map((c) => Math.abs(c.contribution)), 1e-9)
  return sorted.map((item) => ({ ...item, ratio: Math.abs(item.contribution) / maxAbs }))
}

const CELL_STYLE = { padding: '2px 0', verticalAlign: 'top', fontSize: 12, lineHeight: 1.25 }

function FactorTable({ items }) {
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse' }}>
      <tbody>
        {prepareFactors(items).map((item) => (
          <tr key={item.feature}>
            <td style={CELL_STYLE}>
              {FEATURE_NAMES[item.feature]?.title || item.feature}
              <div style={{ color: '#64748b' }}>{formatFeatureValue(item.feature, item.value)}</div>
            </td>
            <td style={{ ...CELL_STYLE, textAlign: 'right', paddingLeft: 8 }}>
              <FactorMark contribution={item.contribution} ratio={item.ratio} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function BlendFactorTable({ woe, xgboost }) {
  const woeRows = prepareFactors(woe)
  const xgbByName = Object.fromEntries(prepareFactors(xgboost).map((item) => [item.feature, item]))
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse' }}>
      <thead>
        <tr style={{ fontSize: 11, color: '#64748b', textAlign: 'right' }}>
          <th style={{ fontWeight: 400, textAlign: 'left' }}>Фактор</th>
          <th style={{ fontWeight: 400, paddingLeft: 6 }}>Веса</th>
          <th style={{ fontWeight: 400, paddingLeft: 6 }}>Бустинг</th>
        </tr>
      </thead>
      <tbody>
        {woeRows.map((item) => {
          const other = xgbByName[item.feature]
          return (
            <tr key={item.feature}>
              <td style={CELL_STYLE}>
                {FEATURE_NAMES[item.feature]?.title || item.feature}
                <div style={{ color: '#64748b' }}>{formatFeatureValue(item.feature, item.value)}</div>
              </td>
              <td style={{ ...CELL_STYLE, textAlign: 'right', paddingLeft: 6 }}>
                <FactorMark contribution={item.contribution} ratio={item.ratio} />
              </td>
              <td style={{ ...CELL_STYLE, textAlign: 'right', paddingLeft: 6 }}>
                {other ? <FactorMark contribution={other.contribution} ratio={other.ratio} /> : '—'}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function CellPopupContent({ cell, modelLabel }) {
  if (!cell) return null

  if (cell.loading) {
    return (
      <div className="popup-content">
        <h4>Участок {cell.latitude.toFixed(3)}, {cell.longitude.toFixed(3)}</h4>
        <p>Выполняется расчёт…</p>
      </div>
    )
  }

  if (cell.error) {
    return (
      <div className="popup-content">
        <h4>Участок {cell.latitude.toFixed(3)}, {cell.longitude.toFixed(3)}</h4>
        <p>Расчёт не выполнен: {cell.error}</p>
      </div>
    )
  }

  const data = cell.data
  if (!data) return null

  const percent = Math.round(data.score * 100)
  const level = levelOf(data.score)
  const isShap = data.method === 'TreeSHAP'
  const isBlend = data.method === 'blend' && data.components
  const agreement = isBlend ? agreementOf(data.components.difference) : null
  const small = { margin: '4px 0', fontSize: 12, lineHeight: 1.3 }

  return (
    <div
      className="popup-content cell-popup"
      style={{ width: isBlend ? 270 : 240, maxHeight: '55vh', overflowY: 'auto', paddingRight: 2, fontSize: 12, lineHeight: 1.3 }}
    >
      <h4 style={{ margin: '0 0 4px', fontSize: 14 }}>{data.deposit_name || 'Участок 1 × 1 км'}</h4>

      <div style={{ fontSize: 17, fontWeight: 700, color: level.color }}>{level.text}</div>
      <div style={{ fontSize: 12 }}>Выше, чем на <strong>{percent} %</strong> площади</div>
      <div style={{ height: 6, borderRadius: 3, background: '#e2e8f0', margin: '4px 0 6px' }}>
        <div style={{ height: 6, borderRadius: 3, width: `${percent}%`, background: level.color }} />
      </div>

      {isBlend && (
        <div style={small}>
          Веса доказательств: <strong>{Math.round(data.components.woe.score * 100)} %</strong>
          {' · '}
          Бустинг: <strong>{Math.round(data.components.xgboost.score * 100)} %</strong>
          <div style={{ color: agreement.color }}>{agreement.text}</div>
        </div>
      )}

      {data.is_deposit && (
        <p style={small}>
          <strong>Здесь находится известное месторождение.</strong> Оно участвовало в построении
          модели, поэтому оценка завышена.
        </p>
      )}

      <p className="cell-popup-subheading" style={{ margin: '6px 0 2px', fontSize: 12 }}>
        Что повлияло на оценку
      </p>
      <p style={{ margin: '0 0 2px', fontSize: 11, color: '#64748b' }}>
        ▲ повышает, ▼ понижает; число стрелок — сила влияния
      </p>
      {isBlend ? (
        <BlendFactorTable woe={data.components.woe.contributions} xgboost={data.components.xgboost.contributions} />
      ) : (
        <FactorTable items={data.contributions} />
      )}

      <p style={{ ...small, color: '#64748b', marginTop: 6 }}>
        Это положение участка в рейтинге, а не вероятность найти золото.
      </p>

      <details style={{ fontSize: 12 }}>
        <summary style={{ cursor: 'pointer' }}>Расчётные величины</summary>
        <p style={small}>Метод: {modelLabel}</p>
        {isBlend ? (
          <>
            <p style={small}>Среднее положение в двух рейтингах: {data.score_raw.toFixed(3)}</p>
            <p style={small}>
              Веса доказательств, сумма: {data.components.woe.score_raw.toFixed(2)}. Бустинг, сумма:{' '}
              {data.components.xgboost.score_raw.toFixed(2)}, базовое значение{' '}
              {data.components.xgboost.base_value.toFixed(2)}.
            </p>
          </>
        ) : (
          <>
            <p style={small}>Исходная оценка модели: {data.score_raw.toFixed(3)}</p>
            {isShap && <p style={small}>Базовое значение: {data.base_value.toFixed(3)}</p>}
          </>
        )}
        <p style={small}>
          Положение в ранжировании: {data.score.toFixed(3)}. Блок пространственной проверки: {data.fold_id}.
        </p>
      </details>
    </div>
  )
}

function MapPage() {
  const {
    selectedArea,
    setSelectedArea,
    mapCenter,
    mapZoom,
  } = useMapStore()

  const [deposits, setDeposits] = useState([])
  const [depositsStatus, setDepositsStatus] = useState('loading')
  const [depositsError, setDepositsError] = useState('')
  const [showDeposits, setShowDeposits] = useState(true)
  const [showScores, setShowScores] = useState(true)
  const [showSeismicData, setShowSeismicData] = useState(false)
  const [baseLayer, setBaseLayer] = useState('standard')
  const [clickedCell, setClickedCell] = useState(null)
  const [model, setModel] = useState('woe')
  const [models, setModels] = useState([
    { id: 'woe', available: true },
    { id: 'xgboost', available: false },
    { id: 'blend', available: false },
  ])

  const loadDeposits = useCallback(async () => {
    setDepositsStatus('loading')
    setDepositsError('')
    try {
      const data = await getDeposits()
      setDeposits(Array.isArray(data) ? data : [])
      setDepositsStatus('ready')
    } catch (error) {
      setDepositsStatus('error')
      setDepositsError(
        error?.response?.status
          ? `сервер вернул ошибку ${error.response.status}`
          : 'сервер данных недоступен'
      )
    }
  }, [])

  useEffect(() => {
    loadDeposits()
  }, [loadDeposits])

  useEffect(() => {
    getModels()
      .then((list) => Array.isArray(list) && setModels(list))
      .catch(() => {})
  }, [])

  const modelInfo = models.find((m) => m.id === model)
  const modelLabel = MODEL_TEXT[model]?.label || model

  const depositPositions = useMemo(
    () =>
      deposits
        .map((deposit) => [deposit.latitude, deposit.longitude])
        .filter((position) => isValidPosition(position)),
    [deposits]
  )

  const allPositions = useMemo(
    () => [...depositPositions],
    [depositPositions]
  )

  const handlePickCell = useCallback(async (latitude, longitude, pickModel = model) => {
    setClickedCell({ latitude, longitude, loading: true, data: null, error: '' })
    try {
      const data = await getCell(latitude, longitude, pickModel)
      setClickedCell({ latitude, longitude, loading: false, data, error: '' })
    } catch (error) {
      setClickedCell({
        latitude,
        longitude,
        loading: false,
        data: null,
        error:
          error?.response?.status === 404
            ? 'Точка находится за пределами площади.'
            : error?.response?.status === 503
              ? 'Выбранный метод сейчас недоступен.'
              : 'Сервер данных недоступен.',
      })
    }
  }, [model])


  const handleChangeModel = (nextModel) => {
    if (nextModel === model) return
    setModel(nextModel)
    if (clickedCell) {
      handlePickCell(clickedCell.latitude, clickedCell.longitude, nextModel)
    }
  }

  const handleToggleBaseLayer = () => {
    setBaseLayer((current) =>
      current === 'standard' ? 'humanitarian' : 'standard'
    )
  }

  const handleSelectDeposit = (deposit) => {
    const isSelected = selectedArea?.name === deposit.name
    setSelectedArea(isSelected ? null : deposit)
    if (!isSelected) {
      handlePickCell(deposit.latitude, deposit.longitude)
    }
  }

  const handleClearSelection = () => {
    setSelectedArea(null)
    setClickedCell(null)
  }

  const enabledLayersCount = [
    showDeposits,
    showScores,
    showSeismicData,
  ].filter(Boolean).length

  return (
    <div className="map-page">
      <aside className="map-sidebar">
        <div className="map-sidebar-heading">
          <div className="map-heading-icon">
            <MapPinned size={21} />
          </div>
          <div>
            <h2>Геокарта</h2>
            <p>Енисейский кряж – перспективность золота</p>
          </div>
        </div>

        <div className="map-sidebar-content">
          <section className="sidebar-section">
            <div className="section-heading">
              <div>
                <h3>Метод расчёта</h3>
                <p>Определяет карту и пояснения к оценке</p>
              </div>
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {models.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  className={`clear-selection-btn ${model === m.id ? 'active' : ''}`}
                  style={{
                    flex: '1 1 40%',
                    justifyContent: 'center',
                    opacity: m.available ? 1 : 0.45,
                    outline: model === m.id ? '2px solid #5eead4' : 'none',
                  }}
                  disabled={!m.available}
                  title={m.available ? MODEL_TEXT[m.id]?.hint : 'Метод сейчас недоступен'}
                  onClick={() => handleChangeModel(m.id)}
                >
                  {MODEL_TEXT[m.id]?.label || m.id}
                </button>
              ))}
            </div>
          </section>

          <section className="sidebar-section">
            <div className="section-heading">
              <div>
                <h3>Месторождения</h3>
                <p>Выберите месторождение для приближения</p>
              </div>
              <span className="section-count">{deposits.length}</span>
            </div>

            {depositsStatus === 'loading' && (
              <div className="map-empty-state">
                <MapPinned size={22} />
                <p>Загрузка списка месторождений…</p>
              </div>
            )}

            {depositsStatus === 'error' && (
              <div className="map-empty-state">
                <MapPinned size={22} />
                <p>Не удалось загрузить месторождения: {depositsError}</p>
                <button
                  type="button"
                  className="clear-selection-btn"
                  onClick={loadDeposits}
                >
                  Повторить
                </button>
              </div>
            )}

            {depositsStatus === 'ready' && (
              <div className="areas-list">
                {deposits.length === 0 ? (
                  <div className="map-empty-state">
                    <MapPinned size={22} />
                    <p>Список месторождений пуст.</p>
                  </div>
                ) : (
                  deposits.map((deposit) => {
                    const isSelected = selectedArea?.name === deposit.name

                    return (
                      <button
                        type="button"
                        key={deposit.name}
                        className={`area-card ${
                          isSelected ? 'active' : ''
                        }`}
                        onClick={() => handleSelectDeposit(deposit)}
                        aria-pressed={isSelected}
                      >
                        <span
                          className="area-color-indicator"
                          style={{ backgroundColor: '#5eead4' }}
                        />

                        <span className="area-card-content">
                          <span className="area-header">
                            <span className="area-name">{deposit.name}</span>
                          </span>

                          <span className="area-details">
                            <span className="area-detail">
                              <span>Блок проверки</span>
                              <strong>{deposit.fold_id}</strong>
                            </span>
                            <span className="area-detail">
                              <span>Координаты</span>
                              <strong>
                                {deposit.latitude.toFixed(3)},{' '}
                                {deposit.longitude.toFixed(3)}
                              </strong>
                            </span>
                          </span>
                        </span>

                        {isSelected && (
                          <span className="area-selected-icon">
                            <Check size={15} />
                          </span>
                        )}
                      </button>
                    )
                  })
                )}
              </div>
            )}

            {selectedArea && (
              <button
                type="button"
                className="clear-selection-btn"
                onClick={handleClearSelection}
              >
                <X size={15} />
                Снять выделение
              </button>
            )}
          </section>

          <section className="sidebar-section layers-section">
            <div className="section-heading">
              <div>
                <h3>Слои карты</h3>
                <p>Отображение данных на карте</p>
              </div>
              <span className="section-count">
                {enabledLayersCount}/3
              </span>
            </div>

            <div className="layers-list">
              <LayerToggle
                checked={showScores}
                onChange={setShowScores}
                icon={Layers}
                title="Карта перспективности"
                description={`Метод: ${modelLabel}`}
                color="#5eead4"
              />

              <LayerToggle
                checked={showDeposits}
                onChange={setShowDeposits}
                icon={MapPinned}
                title="Месторождения"
                description="Известные месторождения"
                count={deposits.length}
                color="#60a5fa"
              />

              <LayerToggle
                checked={showSeismicData}
                onChange={setShowSeismicData}
                icon={Activity}
                title="Сейсмические данные"
                description="Данные отсутствуют"
                color="#fbbf24"
              />
            </div>

            {showSeismicData && (
              <div className="layer-notice">
                <Activity size={16} />
                <p>
                  Сейсмические данные по площади пока не загружены.
                </p>
              </div>
            )}
          </section>

          <section className="sidebar-section legend-section">
            <div className="section-heading">
              <div>
                <h3>Легенда</h3>
                <p>Обозначения на карте</p>
              </div>
              <CircleDot size={18} className="legend-heading-icon" />
            </div>

            <div className="legend-list">
              <div className="legend-item legend-gradient-row">
                <span className="legend-gradient" aria-hidden="true" />
                <span>Перспективность участка от низкой к высокой</span>
              </div>
              <div className="legend-gradient-scale" aria-hidden="true">
                <span>низкая</span>
                <span>средняя</span>
                <span>высокая</span>
              </div>
              <div className="legend-item">
                <span className="legend-point legend-deposit" />
                <span>Месторождение</span>
              </div>
              <div className="legend-note">
                Цвет отражает положение участка в ранжировании всей площади, метод расчёта: {modelLabel}.
                Значение не является вероятностью обнаружения месторождения.
              </div>
            </div>
          </section>
        </div>

        <div className="map-sidebar-footer">
          <span className="map-status-dot" />
          <span>Источник: сервер GeoLens</span>
          <span className="map-footer-count">
            {deposits.length} объектов
          </span>
        </div>
      </aside>

      <main className="map-container">
        <div className="map-top-overlay">
          <div className="map-object-summary">
            <span>
              <MapPinned size={14} />
              {deposits.length} месторождений
            </span>
            <span>
              <CircleDot size={14} />
              Щелчок по карте показывает оценку участка
            </span>
          </div>
        </div>

        <div
          style={{
            position: 'absolute',
            right: 6,
            bottom: 4,
            zIndex: 1000,
            fontSize: 10,
            lineHeight: 1.2,
            padding: '1px 5px',
            borderRadius: 3,
            background: 'rgba(255,255,255,0.55)',
            color: 'rgba(30,41,59,0.6)',
            pointerEvents: 'auto',
          }}
        >
          <a
            href="https://www.openstreetmap.org/copyright"
            target="_blank"
            rel="noreferrer"
            style={{ color: 'inherit', textDecoration: 'none' }}
          >
            © OpenStreetMap
          </a>
          {baseLayer === 'humanitarian' ? ', HOT' : ''}
        </div>

        <MapContainer
          center={mapCenter}
          zoom={mapZoom}
          zoomControl={false}
          attributionControl={false}
          style={{ height: '100%', width: '100%' }}
          scrollWheelZoom
        >
          {baseLayer === 'standard' ? (
            <TileLayer
              key="standard"
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />
          ) : (
            <TileLayer
              key="humanitarian"
              url="https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png"
            />
          )}

          <MapViewport allPositions={allPositions} />

          <MapFlyTo target={selectedArea} />

          <MapClickHandler onPickCell={handlePickCell} />

          {showScores && (
            <ImageOverlay
              key={model}
              url={getScoresMapPngUrl(model)}
              bounds={SCORES_BOUNDS}
              opacity={0.6}
              zIndex={10}
            />
          )}

          {showDeposits &&
            deposits.map((deposit) => (
              <Marker
                key={deposit.name}
                icon={depositIcon}
                position={[deposit.latitude, deposit.longitude]}
                eventHandlers={{
                  click: () =>
                    handlePickCell(deposit.latitude, deposit.longitude),
                }}
              />
            ))}

          {clickedCell && (
            <Popup
              position={[clickedCell.latitude, clickedCell.longitude]}
              minWidth={240}
              maxWidth={280}
              eventHandlers={{
                remove: () => setClickedCell(null),
              }}
            >
              <CellPopupContent cell={clickedCell} modelLabel={modelLabel} />
            </Popup>
          )}

          <MapControls
            allPositions={allPositions}
            baseLayer={baseLayer}
            onToggleBaseLayer={handleToggleBaseLayer}
          />
        </MapContainer>
      </main>
    </div>
  )
}

export default MapPage
