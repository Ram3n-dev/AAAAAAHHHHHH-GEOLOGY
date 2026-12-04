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

// Границы растра scores-map.png: bbox центров ячеек площади PoC (Р-5).
// Сетка в метрах EPSG:32646, поэтому растр – диагностическая карта,
// а не геопривязанный GeoTIFF.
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

// Клик по карте: запрашиваем оценку ячейки у бэкенда.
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
  gravity: { title: 'Сила тяжести (гравитационное поле)', unit: 'мГал' },
  lithology_group: { title: 'Тип горных пород', unit: '' },
  dist_fault_km: { title: 'Расстояние до ближайшего разлома', unit: 'км' },
  dist_contact_km: { title: 'Расстояние до границы между разными породами', unit: 'км' },
}

const LITHOLOGY_NAMES = {
  terrigenous_metaterrigenous: 'осадочные и слабо изменённые осадочные породы',
  mixed_terrigenous_carbonate: 'смешанные осадочные породы (песчаники, сланцы с известняками)',
  high_grade_metamorphic: 'сильно изменённые (метаморфические) породы',
  mafic_ultramafic: 'основные и ультраосновные породы (богаты железом и магнием)',
  felsic_intrusive: 'кислые интрузивные породы (граниты и подобные)',
  carbonate_metacarbonate: 'известняки, доломиты и мраморы',
  other_bedrock: 'прочие коренные породы',
  cover: 'рыхлые отложения, закрывающие коренные породы',
  unknown: 'тип пород не определён',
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
  if (ratio >= 0.6) return 'сильно'
  if (ratio >= 0.25) return 'заметно'
  return 'слегка'
}

function CellPopupContent({ cell, modelLabel }) {
  if (!cell) return null

  if (cell.loading) {
    return (
      <div className="popup-content">
        <h4>Участок {cell.latitude.toFixed(3)}, {cell.longitude.toFixed(3)}</h4>
        <p>Считаю оценку…</p>
      </div>
    )
  }

  if (cell.error) {
    return (
      <div className="popup-content">
        <h4>Участок {cell.latitude.toFixed(3)}, {cell.longitude.toFixed(3)}</h4>
        <p>Не удалось получить оценку: {cell.error}</p>
      </div>
    )
  }

  const data = cell.data
  if (!data) return null

  const percent = Math.round(data.score * 100)
  const level = levelOf(data.score)
  const isShap = data.method === 'TreeSHAP'
  const contributions = [...(data.contributions || [])].sort(
    (a, b) => Math.abs(b.contribution) - Math.abs(a.contribution)
  )
  const maxAbs = Math.max(...contributions.map((c) => Math.abs(c.contribution)), 1e-9)

  return (
    <div className="popup-content cell-popup" style={{ maxWidth: 300 }}>
      <h4>{data.deposit_name || 'Участок 1×1 км'}</h4>

      <div style={{ margin: '6px 0 2px' }}>
        <div style={{ fontSize: 13, color: '#475569' }}>Перспективность участка</div>
        <div style={{ fontSize: 20, fontWeight: 700, color: level.color }}>{level.text}</div>
        <div style={{ fontSize: 13 }}>
          Выше, чем у <strong>{percent}%</strong> территории
        </div>
        <div style={{ height: 8, borderRadius: 4, background: '#e2e8f0', marginTop: 4 }}>
          <div style={{ height: 8, borderRadius: 4, width: `${percent}%`, background: level.color }} />
        </div>
      </div>

      <p className="cell-popup-hint" style={{ margin: '6px 0' }}>
        Это место в общем рейтинге, а не шанс найти золото. Решение принимает геолог.
      </p>

      {data.is_deposit && (
        <p style={{ margin: '6px 0', fontSize: 12 }}>
          <strong>Здесь известное месторождение.</strong> Система «видела» его при обучении,
          поэтому оценка для него завышена.
        </p>
      )}

      {contributions.length > 0 && (
        <>
          <p className="cell-popup-subheading" style={{ marginBottom: 2 }}>Почему такая оценка:</p>
          {contributions.map((item) => {
            const up = item.contribution >= 0
            const name = FEATURE_NAMES[item.feature]?.title || item.feature
            const ratio = Math.abs(item.contribution) / maxAbs
            return (
              <div key={item.feature} style={{ margin: '5px 0' }}>
                <div style={{ fontSize: 12 }}>
                  <strong>{name}:</strong> {formatFeatureValue(item.feature, item.value)}
                </div>
                <div style={{ fontSize: 12, color: up ? '#15803d' : '#b91c1c' }}>
                  {up ? '▲ повышает' : '▼ понижает'} оценку – {strengthOf(ratio)}
                </div>
                <div
                  style={{
                    height: 4,
                    borderRadius: 2,
                    width: `${Math.max(4, ratio * 100)}%`,
                    background: up ? '#22c55e' : '#ef4444',
                  }}
                />
              </div>
            )
          })}
        </>
      )}

      <details style={{ marginTop: 8, fontSize: 12 }}>
        <summary style={{ cursor: 'pointer' }}>Для специалистов</summary>
        <p style={{ margin: '4px 0' }}>Метод: {modelLabel}{isShap ? ' (вклады по SHAP)' : ' (вес признаков WoE)'}</p>
        <p style={{ margin: '4px 0' }}>
          {isShap ? 'Сырая оценка (лог-шансы)' : 'Сырая сумма весов'}: {data.score_raw.toFixed(3)}
        </p>
        {isShap && (
          <p style={{ margin: '4px 0' }}>
            База {data.base_value.toFixed(3)} + сумма вкладов = сырая оценка
          </p>
        )}
        <p style={{ margin: '4px 0' }}>Перцентиль: {data.score.toFixed(3)}; блок проверки (фолд): {data.fold_id}</p>
        {contributions.map((item) => (
          <p key={item.feature} style={{ margin: '2px 0' }}>
            {item.feature}: {item.contribution > 0 ? '+' : ''}{item.contribution.toFixed(2)}
          </p>
        ))}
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
    { id: 'woe', label: 'WoE', available: true },
    { id: 'xgboost', label: 'XGBoost + SHAP', available: false },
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
          ? `Бэкенд ответил ${error.response.status}`
          : 'Бэкенд недоступен. Проверьте, что API запущен на :8000.'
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
  const modelLabel = model === 'xgboost' ? 'XGBoost + SHAP' : 'WoE'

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
            ? 'Точка вне площади проекта.'
            : error?.response?.status === 503
              ? 'Модель недоступна на бэкенде.'
              : 'Бэкенд недоступен.',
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
                <h3>Модель</h3>
                <p>Чем считается карта и объяснение клика</p>
              </div>
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              {models.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  className={`clear-selection-btn ${model === m.id ? 'active' : ''}`}
                  style={{
                    flex: 1,
                    justifyContent: 'center',
                    opacity: m.available ? 1 : 0.45,
                    outline: model === m.id ? '2px solid #5eead4' : 'none',
                  }}
                  disabled={!m.available}
                  title={m.available ? m.explanation : `Недоступна: ${m.error || ''}`}
                  onClick={() => handleChangeModel(m.id)}
                >
                  {m.id === 'xgboost' ? 'XGBoost + SHAP' : 'WoE'}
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
                <p>Загрузка месторождений из GeoLens API…</p>
              </div>
            )}

            {depositsStatus === 'error' && (
              <div className="map-empty-state">
                <MapPinned size={22} />
                <p>Месторождения не загрузились: {depositsError}</p>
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
                    <p>Бэкенд не вернул месторождений.</p>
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
                              <span>Фолд</span>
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
                <p>Управление отображением</p>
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
                description={`Растр оценок: ${modelLabel}`}
                color="#5eead4"
              />

              <LayerToggle
                checked={showDeposits}
                onChange={setShowDeposits}
                icon={MapPinned}
                title="Месторождения"
                description="11 известных месторождений"
                count={deposits.length}
                color="#60a5fa"
              />

              <LayerToggle
                checked={showSeismicData}
                onChange={setShowSeismicData}
                icon={Activity}
                title="Сейсмические данные"
                description="Отдельный слой не подключён"
                color="#fbbf24"
              />
            </div>

            {showSeismicData && (
              <div className="layer-notice">
                <Activity size={16} />
                <p>
                  Сейсмический слой пока не подключён. Его переключатель
                  сохранён для будущего расширения.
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
                <span>Перспективность участка: от низкой (тёмный) до высокой (светлый)</span>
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
                Цвет показывает, как участок выглядит на фоне всей территории ({modelLabel}).
                Это не вероятность найти месторождение.
              </div>
            </div>
          </section>
        </div>

        <div className="map-sidebar-footer">
          <span className="map-status-dot" />
          <span>Данные: GeoLens API</span>
          <span className="map-footer-count">
            {deposits.length} мест.
          </span>
        </div>
      </aside>

      <main className="map-container">
        <div className="map-top-overlay">
          <div className="map-live-label">
            <span className="map-status-dot" />
            <span>
              {baseLayer === 'standard'
                ? 'OpenStreetMap'
                : 'Humanitarian'}
            </span>
          </div>

          <div className="map-object-summary">
            <span>
              <MapPinned size={14} />
              {deposits.length} месторождений
            </span>
            <span>
              <CircleDot size={14} />
              Клик по карте – оценка ячейки
            </span>
          </div>
        </div>

        <MapContainer
          center={mapCenter}
          zoom={mapZoom}
          zoomControl={false}
          style={{ height: '100%', width: '100%' }}
          scrollWheelZoom
        >
          {baseLayer === 'standard' ? (
            <TileLayer
              key="standard"
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
            />
          ) : (
            <TileLayer
              key="humanitarian"
              url="https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png"
              attribution="&copy; OpenStreetMap contributors, Tiles: HOT"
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
