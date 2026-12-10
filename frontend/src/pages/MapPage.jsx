
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'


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

// --------------------------------------------------
// НАСТРОЙКИ КАРТЫ
// --------------------------------------------------

const DEFAULT_BOUNDS_PADDING = [40, 40]
const MAX_FIT_ZOOM = 12

const MIN_ZOOM = 2
const MAX_ZOOM = 19

// Область расчётных данных.
// Важно: это географические границы изображения,
// а не точная геопривязка исходного растра.

const SCORES_BOUNDS = [
  [58.5, 92.3],
  [60.6, 95.0],
]

// --------------------------------------------------
// ИКОНКА МЕСТОРОЖДЕНИЯ
// --------------------------------------------------

const depositIcon = new L.Icon({
  iconUrl: markerIcon,
  iconRetinaUrl: markerIcon2x,
  shadowUrl: markerShadow,
  iconSize: [25, 41],
  iconAnchor: [12, 41],
  popupAnchor: [1, -34],
  shadowSize: [41, 41],
})

// --------------------------------------------------
// ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
// --------------------------------------------------

function isValidCoordinate(value, min, max) {
  return (
    typeof value === 'number' &&
    Number.isFinite(value) &&
    value >= min &&
    value <= max
  )
}

function isValidPosition(position) {
  return (
    Array.isArray(position) &&
    position.length >= 2 &&
    isValidCoordinate(position[0], -90, 90) &&
    isValidCoordinate(position[1], -180, 180)
  )
}

function isValidDeposit(deposit) {
  return (
    deposit &&
    isValidPosition([
      deposit.latitude,
      deposit.longitude,
    ])
  )
}

function safeNumber(value, fallback = 0) {
  const number = Number(value)

  return Number.isFinite(number)
    ? number
    : fallback
}

function formatNumber(value, digits = 2) {
  const number = Number(value)

  if (!Number.isFinite(number)) {
    return 'нет данных'
  }

  return number.toFixed(digits)
}

function getErrorMessage(error) {
  if (error?.response?.status === 404) {
    return 'Запрашиваемая точка находится за пределами области расчёта.'
  }

  if (error?.response?.status === 503) {
    return 'Выбранный метод расчёта сейчас недоступен.'
  }

  if (error?.response?.status === 401) {
    return 'Необходима повторная авторизация.'
  }

  if (!error?.response) {
    return 'Сервер данных недоступен. Проверьте подключение.'
  }

  return `Ошибка сервера: ${error.response.status}`
}

// --------------------------------------------------
// СИНХРОНИЗАЦИЯ LEAFLET И ZUSTAND
// --------------------------------------------------

function MapViewSync() {
  const map = useMap()

  // Подписываемся только на необходимые части Zustand.
  const mapCenter = useMapStore((state) => state.mapCenter)
  const mapZoom = useMapStore((state) => state.mapZoom)
  const setMapCenter = useMapStore((state) => state.setMapCenter)
  const setMapZoom = useMapStore((state) => state.setMapZoom)

  // Zustand -> Leaflet.
  useEffect(() => {
    if (!Array.isArray(mapCenter) || mapCenter.length !== 2) {
      return
    }

    const currentCenter = map.getCenter()
    const currentZoom = map.getZoom()

    const centerChanged =
      Math.abs(currentCenter.lat - mapCenter[0]) > 0.00001 ||
      Math.abs(currentCenter.lng - mapCenter[1]) > 0.00001

    const zoomChanged = currentZoom !== mapZoom

    // Не вызываем setView, если карта уже находится в нужном положении.
    if (centerChanged || zoomChanged) {
      map.setView(mapCenter, mapZoom, {
        animate: false,
      })
    }
  }, [map, mapCenter, mapZoom])

  // Leaflet -> Zustand.
  useEffect(() => {
    const handleMoveEnd = () => {
      const center = map.getCenter()
      const zoom = map.getZoom()

      const nextCenter = [
        center.lat,
        center.lng,
      ]

      const currentCenter = useMapStore.getState().mapCenter
      const currentZoom = useMapStore.getState().mapZoom

      const centerChanged =
        Math.abs(currentCenter[0] - nextCenter[0]) > 0.00001 ||
        Math.abs(currentCenter[1] - nextCenter[1]) > 0.00001

      const zoomChanged = currentZoom !== zoom

      if (centerChanged) {
        setMapCenter(nextCenter)
      }

      if (zoomChanged) {
        setMapZoom(zoom)
      }
    }

    map.on('moveend', handleMoveEnd)
    map.on('zoomend', handleMoveEnd)

    return () => {
      map.off('moveend', handleMoveEnd)
      map.off('zoomend', handleMoveEnd)
    }
  }, [map, setMapCenter, setMapZoom])

  return null
}

// --------------------------------------------------
// ПЕРВОНАЧАЛЬНОЕ ПОЗИЦИОНИРОВАНИЕ
// --------------------------------------------------

function MapViewport({ allPositions }) {
  const map = useMap()
  const hasFitted = useRef(false)

  useEffect(() => {
    if (
      hasFitted.current ||
      !allPositions ||
      allPositions.length === 0
    ) {
      return
    }

    const validPositions = allPositions.filter(
      isValidPosition
    )

    if (validPositions.length === 0) {
      return
    }

    hasFitted.current = true

    if (validPositions.length === 1) {
      map.setView(
        validPositions[0],
        Math.max(map.getZoom(), 9)
      )

      return
    }

    map.fitBounds(validPositions, {
      padding: DEFAULT_BOUNDS_PADDING,
      maxZoom: MAX_FIT_ZOOM,
    })
  }, [map, allPositions])

  return null
}

// --------------------------------------------------
// ПЕРЕМЕЩЕНИЕ К ВЫБРАННОМУ МЕСТОРОЖДЕНИЮ
// --------------------------------------------------

function MapFlyTo({ target }) {
  const map = useMap()

  useEffect(() => {
    if (
      !target ||
      !isValidPosition([
        target.latitude,
        target.longitude,
      ])
    ) {
      return
    }

    map.flyTo(
      [
        target.latitude,
        target.longitude,
      ],
      Math.max(map.getZoom(), 9),
      {
        duration: 0.8,
      }
    )
  }, [map, target])

  return null
}

// --------------------------------------------------
// ОБРАБОТКА КЛИКОВ ПО КАРТЕ
// --------------------------------------------------

function MapClickHandler({ onPickCell }) {
  useMapEvents({
    click(event) {
      onPickCell(
        event.latlng.lat,
        event.latlng.lng
      )
    },
  })

  return null
}

// --------------------------------------------------
// КНОПКИ УПРАВЛЕНИЯ КАРТОЙ
// --------------------------------------------------

function MapControls({
  allPositions,
  baseLayer,
  onToggleBaseLayer,
}) {
  const map = useMap()
  const controlsRef = useRef(null)

  useEffect(() => {
    const node = controlsRef.current

    if (!node) {
      return
    }

    L.DomEvent.disableClickPropagation(node)
    L.DomEvent.disableScrollPropagation(node)

    return () => {
      L.DomEvent.off(node)
    }
  }, [])

  const handleZoomIn = () => {
    map.zoomIn()
  }

  const handleZoomOut = () => {
    map.zoomOut()
  }

  const handleFitBounds = () => {
    const positions = (allPositions || []).filter(
      isValidPosition
    )

    if (positions.length === 0) {
      return
    }

    if (positions.length === 1) {
      map.setView(
        positions[0],
        Math.max(map.getZoom(), 9)
      )

      return
    }

    map.fitBounds(positions, {
      padding: DEFAULT_BOUNDS_PADDING,
      maxZoom: MAX_FIT_ZOOM,
    })
  }

  return (
    <div
      ref={controlsRef}
      className="map-controls"
      role="group"
      aria-label="Управление картой"
    >
      <button
        type="button"
        className="control-btn"
        onClick={(event) => {
          event.stopPropagation()
          handleZoomIn()
        }}
        title="Приблизить"
        aria-label="Приблизить карту"
      >
        <ZoomIn size={19} />
      </button>

      <button
        type="button"
        className="control-btn"
        onClick={(event) => {
          event.stopPropagation()
          handleZoomOut()
        }}
        title="Отдалить"
        aria-label="Отдалить карту"
      >
        <ZoomOut size={19} />
      </button>

      <button
        type="button"
        className="control-btn"
        onClick={(event) => {
          event.stopPropagation()
          handleFitBounds()
        }}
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
        onClick={(event) => {
          event.stopPropagation()
          onToggleBaseLayer()
        }}
        title="Изменить подложку карты"
        aria-label="Изменить подложку карты"
      >
        <Layers size={19} />
      </button>
    </div>
  )
}

// --------------------------------------------------
// ПЕРЕКЛЮЧАТЕЛЬ СЛОЯ
// --------------------------------------------------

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
    <label
      className={`map-layer ${
        checked ? 'is-enabled' : ''
      }`}
    >
      <span
        className="layer-symbol"
        style={{
          '--layer-color': color,
        }}
        aria-hidden="true"
      >
        <Icon size={17} />
      </span>

      <span className="layer-copy">
        <span className="layer-title">
          {title}
        </span>

        <span className="layer-description">
          {description}
        </span>
      </span>

      {Number.isFinite(count) && (
        <span className="layer-count">
          {count}
        </span>
      )}

      <input
        className="layer-checkbox"
        type="checkbox"
        checked={checked}
        onChange={(event) => {
          onChange(event.target.checked)
        }}
        aria-label={title}
      />

      <span
        className="layer-switch"
        aria-hidden="true"
      >
        <span />
      </span>
    </label>
  )
}

// --------------------------------------------------
// НАЗВАНИЯ ГЕОЛОГИЧЕСКИХ ПРИЗНАКОВ
// --------------------------------------------------

const FEATURE_NAMES = {
  elevation: {
    title: 'Высота над уровнем моря',
    unit: 'м',
  },

  magnetic: {
    title: 'Магнитное поле',
    unit: 'нТл',
  },

  gravity: {
    title: 'Гравитационное поле',
    unit: 'мГал',
  },

  lithology_group: {
    title: 'Тип горных пород',
    unit: '',
  },

  dist_fault_km: {
    title: 'Расстояние до ближайшего разлома',
    unit: 'км',
  },

  dist_contact_km: {
    title: 'Расстояние до границы разных пород',
    unit: 'км',
  },
}

const LITHOLOGY_NAMES = {
  terrigenous_metaterrigenous:
    'терригенные и метатерригенные породы',

  mixed_terrigenous_carbonate:
    'смешанные терригенно-карбонатные породы',

  high_grade_metamorphic:
    'породы высокой степени метаморфизма',

  mafic_ultramafic:
    'основные и ультраосновные породы',

  felsic_intrusive:
    'кислые интрузивные породы',

  carbonate_metacarbonate:
    'карбонатные и метакарбонатные породы',

  other_bedrock:
    'прочие коренные породы',

  cover:
    'рыхлые отложения чехла',

  unknown:
    'тип не определён',
}

// --------------------------------------------------
// МЕТОДЫ РАСЧЁТА
// --------------------------------------------------

const MODEL_TEXT = {
  woe: {
    label: 'Веса доказательств',

    hint:
      'Оценка складывается из весов, которые получает каждый класс признака.',
  },

  xgboost: {
    label: 'Градиентный бустинг',

    hint:
      'Ансамбль решающих деревьев, вклад признаков рассчитан по Шепли.',
  },

  blend: {
    label: 'Совместная оценка',

    hint:
      'Среднее положение участка в рейтингах двух методов: весов доказательств и градиентного бустинга.',
  },
}

// --------------------------------------------------
// ИНТЕРПРЕТАЦИЯ ОЦЕНОК
// --------------------------------------------------

function agreementOf(difference) {
  const value = Math.abs(
    safeNumber(difference)
  )

  if (value < 0.1) {
    return {
      text: 'Методы согласуются',
      color: '#86c232',
    }
  }

  if (value < 0.3) {
    return {
      text: 'Методы расходятся умеренно',
      color: '#b58b39',
    }
  }

  return {
    text: 'Методы расходятся сильно',
    color: '#c45d55',
  }
}

function formatFeatureValue(feature, value) {
  if (
    value === null ||
    value === undefined
  ) {
    return 'нет данных'
  }

  if (feature === 'lithology_group') {
    return (
      LITHOLOGY_NAMES[value] ||
      String(value).replace(/_/g, ' ')
    )
  }

  const unit = FEATURE_NAMES[feature]?.unit

  const number =
    typeof value === 'number'
      ? Number(value.toFixed(2))
      : value

  return unit
    ? `${number} ${unit}`
    : String(number)
}

function levelOf(score) {
  const value = safeNumber(score)

  if (value >= 0.9) {
    return {
      text: 'Очень высокая',
      color: '#86c232',
    }
  }

  if (value >= 0.7) {
    return {
      text: 'Высокая',
      color: '#61892f',
    }
  }

  if (value >= 0.4) {
    return {
      text: 'Средняя',
      color: '#b58b39',
    }
  }

  return {
    text: 'Низкая',
    color: '#c45d55',
  }
}

function strengthOf(ratio) {
  if (ratio >= 0.6) return 'сильное'
  if (ratio >= 0.25) return 'умеренное'

  return 'слабое'
}

// --------------------------------------------------
// ВЛИЯНИЕ ПРИЗНАКОВ
// --------------------------------------------------

function FactorMark({
  contribution,
  ratio,
}) {
  const up = safeNumber(contribution) >= 0

  const count =
    ratio >= 0.6
      ? 3
      : ratio >= 0.25
        ? 2
        : 1

  return (
    <span
      style={{
        color: up ? '#86c232' : '#c45d55',
        whiteSpace: 'nowrap',
      }}
      title={`${
        up ? 'Повышает' : 'Понижает'
      } оценку, влияние ${strengthOf(ratio)}`}
    >
      {(up ? '▲' : '▼').repeat(count)}
    </span>
  )
}

function prepareFactors(items) {
  const validItems = Array.isArray(items)
    ? items.filter(
        (item) =>
          item &&
          typeof item.feature === 'string'
      )
    : []

  const sorted = [...validItems].sort(
    (a, b) =>
      Math.abs(safeNumber(b.contribution)) -
      Math.abs(safeNumber(a.contribution))
  )

  const maxAbs = Math.max(
    ...sorted.map(
      (item) =>
        Math.abs(safeNumber(item.contribution))
    ),
    1e-9
  )

  return sorted.map((item) => ({
    ...item,

    ratio:
      Math.abs(
        safeNumber(item.contribution)
      ) / maxAbs,
  }))
}

const CELL_STYLE = {
  padding: '2px 0',
  verticalAlign: 'top',
  fontSize: 12,
  lineHeight: 1.25,
}

// --------------------------------------------------
// ТАБЛИЦА ФАКТОРОВ
// --------------------------------------------------

function FactorTable({ items }) {
  const factors = prepareFactors(items)

  if (factors.length === 0) {
    return (
      <p style={CELL_STYLE}>
        Данные о влиянии признаков отсутствуют.
      </p>
    )
  }

  return (
    <table
      style={{
        width: '100%',
        borderCollapse: 'collapse',
      }}
    >
      <tbody>
        {factors.map((item, index) => (
          <tr
            key={`${item.feature}-${index}`}
          >
            <td style={CELL_STYLE}>
              {FEATURE_NAMES[item.feature]?.title ||
                item.feature}

              <div
                style={{
                  color: '#6b6e70',
                }}
              >
                {formatFeatureValue(
                  item.feature,
                  item.value
                )}
              </div>
            </td>

            <td
              style={{
                ...CELL_STYLE,
                textAlign: 'right',
                paddingLeft: 8,
              }}
            >
              <FactorMark
                contribution={item.contribution}
                ratio={item.ratio}
              />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// --------------------------------------------------
// СРАВНЕНИЕ ФАКТОРОВ ДВУХ МОДЕЛЕЙ
// --------------------------------------------------

function BlendFactorTable({
  woe,
  xgboost,
}) {
  const woeRows = prepareFactors(woe)

  const xgbByName = Object.fromEntries(
    prepareFactors(xgboost).map(
      (item) => [
        item.feature,
        item,
      ]
    )
  )

  if (woeRows.length === 0) {
    return (
      <p style={CELL_STYLE}>
        Данные о факторах отсутствуют.
      </p>
    )
  }

  return (
    <table
      style={{
        width: '100%',
        borderCollapse: 'collapse',
      }}
    >
      <thead>
        <tr
          style={{
            fontSize: 11,
            color: '#6b6e70',
            textAlign: 'right',
          }}
        >
          <th
            style={{
              fontWeight: 400,
              textAlign: 'left',
            }}
          >
            Фактор
          </th>

          <th
            style={{
              fontWeight: 400,
              paddingLeft: 6,
            }}
          >
            Веса
          </th>

          <th
            style={{
              fontWeight: 400,
              paddingLeft: 6,
            }}
          >
            Бустинг
          </th>
        </tr>
      </thead>

      <tbody>
        {woeRows.map((item, index) => {
          const other = xgbByName[item.feature]

          return (
            <tr
              key={`${item.feature}-${index}`}
            >
              <td style={CELL_STYLE}>
                {FEATURE_NAMES[item.feature]?.title ||
                  item.feature}

                <div
                  style={{
                    color: '#6b6e70',
                  }}
                >
                  {formatFeatureValue(
                    item.feature,
                    item.value
                  )}
                </div>
              </td>

              <td
                style={{
                  ...CELL_STYLE,
                  textAlign: 'right',
                  paddingLeft: 6,
                }}
              >
                <FactorMark
                  contribution={item.contribution}
                  ratio={item.ratio}
                />
              </td>

              <td
                style={{
                  ...CELL_STYLE,
                  textAlign: 'right',
                  paddingLeft: 6,
                }}
              >
                {other ? (
                  <FactorMark
                    contribution={other.contribution}
                    ratio={other.ratio}
                  />
                ) : (
                  '—'
                )}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

// --------------------------------------------------
// СОДЕРЖИМОЕ ВСПЛЫВАЮЩЕГО ОКНА
// --------------------------------------------------

function CellPopupContent({
  cell,
  modelLabel,
}) {
  if (!cell) {
    return null
  }

  const coordinates = (
    <>
      {formatNumber(cell.latitude, 3)},
      {' '}
      {formatNumber(cell.longitude, 3)}
    </>
  )

  if (cell.loading) {
    return (
      <div className="popup-content">
        <h4>
          Участок {coordinates}
        </h4>

        <p>Выполняется расчёт…</p>
      </div>
    )
  }

  if (cell.error) {
    return (
      <div className="popup-content">
        <h4>
          Участок {coordinates}
        </h4>

        <p>
          Расчёт не выполнен: {cell.error}
        </p>
      </div>
    )
  }

  const data = cell.data

  if (!data) {
    return null
  }

  const score = safeNumber(data.score)

  const percent = Math.max(
    0,
    Math.min(100, Math.round(score * 100))
  )

  const level = levelOf(score)

  const isShap = data.method === 'TreeSHAP'

  const isBlend =
    data.method === 'blend' &&
    Boolean(data.components?.woe) &&
    Boolean(data.components?.xgboost)

  const agreement = isBlend
    ? agreementOf(data.components.difference)
    : null

  const small = {
    margin: '4px 0',
    fontSize: 12,
    lineHeight: 1.3,
  }

  return (
    <div
      className="popup-content cell-popup"
      style={{
        width: isBlend ? 270 : 240,
        maxHeight: '55vh',
        overflowY: 'auto',
        paddingRight: 2,
        fontSize: 12,
        lineHeight: 1.3,
      }}
    >
      <h4
        style={{
          margin: '0 0 4px',
          fontSize: 14,
        }}
      >
        {data.deposit_name || 'Участок 1 × 1 км'}
      </h4>

      <div
        style={{
          fontSize: 17,
          fontWeight: 700,
          color: level.color,
        }}
      >
        {level.text}
      </div>

      <div style={{ fontSize: 12 }}>
        Выше, чем на <strong>{percent} %</strong> площади
      </div>

      <div
        style={{
          height: 6,
          borderRadius: 3,
          background: '#eef0eb',
          margin: '4px 0 6px',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            height: 6,
            borderRadius: 3,
            width: `${percent}%`,
            background: level.color,
          }}
        />
      </div>

      {isBlend && (
        <div style={small}>
          Веса доказательств:{' '}
          <strong>
            {Math.round(
              safeNumber(data.components.woe.score) * 100
            )} %
          </strong>

          {' · '}

          Бустинг:{' '}
          <strong>
            {Math.round(
              safeNumber(data.components.xgboost.score) * 100
            )} %
          </strong>

          <div
            style={{
              color: agreement.color,
            }}
          >
            {agreement.text}
          </div>
        </div>
      )}

      {data.is_deposit && (
        <p style={small}>
          <strong>
            Здесь находится известное месторождение.
          </strong>{' '}
          Оно участвовало в построении модели,
          поэтому оценка может быть завышена.
        </p>
      )}

      <p
        className="cell-popup-subheading"
        style={{
          margin: '6px 0 2px',
          fontSize: 12,
        }}
      >
        Что повлияло на оценку
      </p>

      <p
        style={{
          margin: '0 0 2px',
          fontSize: 11,
          color: '#6b6e70',
        }}
      >
        ▲ повышает, ▼ понижает; число стрелок — сила влияния
      </p>

      {isBlend ? (
        <BlendFactorTable
          woe={data.components.woe.contributions}
          xgboost={data.components.xgboost.contributions}
        />
      ) : (
        <FactorTable
          items={data.contributions}
        />
      )}

      <p
        style={{
          ...small,
          color: '#6b6e70',
          marginTop: 6,
        }}
      >
        Это положение участка в рейтинге,
        а не вероятность найти золото.
      </p>

      <details style={{ fontSize: 12 }}>
        <summary style={{ cursor: 'pointer' }}>
          Расчётные величины
        </summary>

        <p style={small}>
          Метод: {modelLabel}
        </p>

        {isBlend ? (
          <>
            <p style={small}>
              Среднее положение в двух рейтингах:{' '}
              {formatNumber(data.score_raw, 3)}
            </p>

            <p style={small}>
              Веса доказательств, сумма:{' '}
              {formatNumber(
                data.components.woe.score_raw
              )}.
              {' '}
              Бустинг, сумма:{' '}
              {formatNumber(
                data.components.xgboost.score_raw
              )}.
              {' '}
              Базовое значение:{' '}
              {formatNumber(
                data.components.xgboost.base_value
              )}.
            </p>
          </>
        ) : (
          <>
            <p style={small}>
              Исходная оценка модели:{' '}
              {formatNumber(data.score_raw, 3)}
            </p>

            {isShap && (
              <p style={small}>
                Базовое значение:{' '}
                {formatNumber(data.base_value, 3)}
              </p>
            )}
          </>
        )}

        <p style={small}>
          Положение в ранжировании:{' '}
          {formatNumber(score, 3)}.
          {' '}
          Блок пространственной проверки:{' '}
          {data.fold_id ?? 'нет данных'}.
        </p>

        <div className="calculation-note">
          <strong>Как это читать</strong>

          <p style={small}>
            Исходная оценка — внутренний балл модели:
            для метода «Веса доказательств» это сумма
            вкладов геологических признаков.
            Сам по себе балл не является вероятностью обнаружения.
          </p>

          <p style={small}>
            Положение в ранжировании — доля территории,
            которую участок опережает:
            {' '}
            {(score * 100).toFixed(1)} %.
            Чем выше значение, тем выше участок
            в сравнении с другими ячейками карты.
          </p>

          <p style={small}>
            Блок пространственной проверки — номер
            географической группы, использованной
            при проверке модели на отдельных участках территории.
            Это служебный номер, а не характеристика месторождения.
          </p>
        </div>
      </details>
    </div>
  )
}

// --------------------------------------------------
// ОСНОВНАЯ СТРАНИЦА КАРТЫ
// --------------------------------------------------

function MapPage() {
  const {
    selectedArea,
    setSelectedArea,
    mapCenter,
    mapZoom,
    setMapCenter,
    setMapZoom,
    resetMap,
  } = useMapStore()

  // ----------------------------------------------
  // СОСТОЯНИЕ
  // ----------------------------------------------

  const [deposits, setDeposits] = useState([])

  const [depositsStatus, setDepositsStatus] =
    useState('loading')

  const [depositsError, setDepositsError] =
    useState('')

  const [showDeposits, setShowDeposits] =
    useState(true)

  const [showScores, setShowScores] =
    useState(true)

  const [showSeismicData, setShowSeismicData] =
    useState(false)

  const [baseLayer, setBaseLayer] =
    useState('standard')

  const [clickedCell, setClickedCell] =
    useState(null)

  const [model, setModel] =
    useState('woe')

  const [models, setModels] = useState([
    { id: 'woe', available: true },
    { id: 'xgboost', available: false },
    { id: 'blend', available: false },
  ])

  // Счётчик запросов. Позволяет игнорировать
  // ответы предыдущих запросов getCell.

  const cellRequestId = useRef(0)

  // Не обновляем состояние после размонтирования.

  const mountedRef = useRef(true)

  // ----------------------------------------------
  // МОНТИРОВАНИЕ
  // ----------------------------------------------

  useEffect(() => {
    mountedRef.current = true

    return () => {
      mountedRef.current = false

      // Инвалидируем все ожидающие запросы.
      cellRequestId.current += 1
    }
  }, [])

  // ----------------------------------------------
  // ЗАГРУЗКА МЕСТОРОЖДЕНИЙ
  // ----------------------------------------------

  const loadDeposits = useCallback(async () => {
    setDepositsStatus('loading')
    setDepositsError('')

    try {
      const response = await getDeposits()

      const list = Array.isArray(response)
        ? response
        : Array.isArray(response?.deposits)
          ? response.deposits
          : []

      const validDeposits = list.filter(
        isValidDeposit
      )

      if (!mountedRef.current) {
        return
      }

      setDeposits(validDeposits)
      setDepositsStatus('ready')
    } catch (error) {
      if (!mountedRef.current) {
        return
      }

      setDepositsStatus('error')
      setDepositsError(
        getErrorMessage(error)
      )
    }
  }, [])

  useEffect(() => {
    loadDeposits()
  }, [loadDeposits])

  // ----------------------------------------------
  // ЗАГРУЗКА ДОСТУПНЫХ МОДЕЛЕЙ
  // ----------------------------------------------

  useEffect(() => {
    let cancelled = false

    async function loadModels() {
      try {
        const response = await getModels()

        const list = Array.isArray(response)
          ? response
          : Array.isArray(response?.models)
            ? response.models
            : null

        if (!list || cancelled) {
          return
        }

        const normalized = [
          'woe',
          'xgboost',
          'blend',
        ].map((id) => {
          const serverModel = list.find(
            (item) => item.id === id
          )

          const defaultAvailable = id === 'woe'

          return {
            id,
            available: serverModel
              ? Boolean(serverModel.available)
              : defaultAvailable,
          }
        })

        setModels(normalized)

        // Если текущая модель больше недоступна,
        // переключаемся на WoE, если он доступен.

        const currentModel = normalized.find(
          (item) => item.id === model
        )

        if (
          currentModel &&
          !currentModel.available
        ) {
          setModel('woe')
        }
      } catch {
        // При недоступности списка моделей
        // оставляем первоначальные настройки.
      }
    }

    loadModels()

    return () => {
      cancelled = true
    }
  }, [])

  // ----------------------------------------------
  // ИНФОРМАЦИЯ О МОДЕЛИ
  // ----------------------------------------------

  const modelInfo = models.find(
    (item) => item.id === model
  )

  const modelLabel =
    MODEL_TEXT[model]?.label || model

  // ----------------------------------------------
  // КООРДИНАТЫ МЕСТОРОЖДЕНИЙ
  // ----------------------------------------------

  const depositPositions = useMemo(() => {
    return deposits
      .filter(isValidDeposit)
      .map((deposit) => [
        deposit.latitude,
        deposit.longitude,
      ])
  }, [deposits])

  const allPositions = useMemo(() => {
    return [...depositPositions]
  }, [depositPositions])

  // ----------------------------------------------
  // ЗАПРОС ОЦЕНКИ ЯЧЕЙКИ
  // ----------------------------------------------

  const handlePickCell = useCallback(
    async (
      latitude,
      longitude,
      pickModel = model
    ) => {
      if (
        !isValidPosition([
          latitude,
          longitude,
        ])
      ) {
        return
      }

      const requestId =
        ++cellRequestId.current

      setClickedCell({
        latitude,
        longitude,
        loading: true,
        data: null,
        error: '',
      })

      try {
        const data = await getCell(
          latitude,
          longitude,
          pickModel
        )

        // Если после отправки запроса пользователь
        // выбрал другую ячейку или модель,
        // старый ответ не должен менять интерфейс.

        if (
          !mountedRef.current ||
          requestId !== cellRequestId.current
        ) {
          return
        }

        setClickedCell({
          latitude,
          longitude,
          loading: false,
          data,
          error: '',
        })
      } catch (error) {
        if (
          !mountedRef.current ||
          requestId !== cellRequestId.current
        ) {
          return
        }

        setClickedCell({
          latitude,
          longitude,
          loading: false,
          data: null,
          error: getErrorMessage(error),
        })
      }
    },
    [model]
  )

  // ----------------------------------------------
  // СМЕНА МОДЕЛИ
  // ----------------------------------------------

  const handleChangeModel = useCallback(
    (nextModel) => {
      if (
        nextModel === model ||
        !MODEL_TEXT[nextModel]
      ) {
        return
      }

      const nextModelInfo = models.find(
        (item) => item.id === nextModel
      )

      if (!nextModelInfo?.available) {
        return
      }

      // Запоминаем координаты выбранной ячейки.
      const previousCell = clickedCell

      setModel(nextModel)

      // Если ячейка уже была выбрана,
      // повторно рассчитываем её для новой модели.

      if (previousCell) {
        handlePickCell(
          previousCell.latitude,
          previousCell.longitude,
          nextModel
        )
      }
    },
    [
      model,
      models,
      clickedCell,
      handlePickCell,
    ]
  )

  // ----------------------------------------------
  // СМЕНА ПОДЛОЖКИ
  // ----------------------------------------------

  const handleToggleBaseLayer = useCallback(() => {
    setBaseLayer((current) =>
      current === 'standard'
        ? 'humanitarian'
        : 'standard'
    )
  }, [])

  // ----------------------------------------------
  // ВЫБОР МЕСТОРОЖДЕНИЯ
  // ----------------------------------------------

  const handleSelectDeposit = useCallback(
    (deposit) => {
      const isSelected =
        selectedArea?.name === deposit.name

      if (isSelected) {
        setSelectedArea(null)
        setClickedCell(null)

        cellRequestId.current += 1

        return
      }

      setSelectedArea(deposit)

      handlePickCell(
        deposit.latitude,
        deposit.longitude
      )
    },
    [
      selectedArea,
      setSelectedArea,
      handlePickCell,
    ]
  )

  // ----------------------------------------------
  // СНЯТИЕ ВЫДЕЛЕНИЯ
  // ----------------------------------------------

  const handleClearSelection = useCallback(() => {
    setSelectedArea(null)
    setClickedCell(null)

    // Инвалидируем ожидающие запросы.
    cellRequestId.current += 1
  }, [setSelectedArea])

  // ----------------------------------------------
  // СЧЁТЧИК АКТИВНЫХ СЛОЁВ
  // ----------------------------------------------

  const enabledLayersCount = [
    showDeposits,
    showScores,
    showSeismicData,
  ].filter(Boolean).length

  // ----------------------------------------------
  // ОТОБРАЖЕНИЕ
  // ----------------------------------------------

  return (
    <div className="map-page">

      {/* ========================================
          БОКОВАЯ ПАНЕЛЬ
      ======================================== */}

      <aside className="map-sidebar">

        {/* Заголовок */}

        <div className="map-sidebar-heading">
          <div className="map-heading-icon">
            <MapPinned size={21} />
          </div>

          <div>
            <h2>Геокарта</h2>

            <p>
              Енисейский кряж – перспективность золота
            </p>
          </div>
        </div>

        <div className="map-sidebar-content">

          {/* ====================================
              МЕТОД РАСЧЁТА
          ==================================== */}

          <section className="sidebar-section">

            <div className="section-heading">
              <div>
                <h3>Метод расчёта</h3>

                <p>
                  Определяет карту и пояснения к оценке
                </p>
              </div>
            </div>

            <div
              style={{
                display: 'flex',
                gap: 8,
                flexWrap: 'wrap',
              }}
            >
              {models.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`clear-selection-btn ${
                    model === item.id ? 'active' : ''
                  }`}
                  style={{
                    flex: '1 1 40%',
                    justifyContent: 'center',
                    opacity: item.available ? 1 : 0.45,
                    outline:
                      model === item.id
                        ? '2px solid #86c232'
                        : 'none',
                  }}
                  disabled={!item.available}
                  title={
                    item.available
                      ? MODEL_TEXT[item.id]?.hint
                      : 'Метод сейчас недоступен'
                  }
                  onClick={() => {
                    handleChangeModel(item.id)
                  }}
                >
                  {MODEL_TEXT[item.id]?.label ||
                    item.id}
                </button>
              ))}
            </div>

          </section>

          {/* ====================================
              СПИСОК МЕСТОРОЖДЕНИЙ
          ==================================== */}

          <section className="sidebar-section">

            <div className="section-heading">
              <div>
                <h3>Месторождения</h3>

                <p>
                  Выберите месторождение для приближения
                </p>
              </div>

              <span className="section-count">
                {deposits.length}
              </span>
            </div>

            {depositsStatus === 'loading' && (
              <div className="map-empty-state">
                <MapPinned size={22} />

                <p>
                  Загрузка списка месторождений…
                </p>
              </div>
            )}

            {depositsStatus === 'error' && (
              <div className="map-empty-state">
                <MapPinned size={22} />

                <p>
                  Не удалось загрузить месторождения:
                  {' '}
                  {depositsError}
                </p>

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

                    <p>
                      Список месторождений пуст.
                    </p>
                  </div>
                ) : (
                  deposits.map((deposit, index) => {
                    const isSelected =
                      selectedArea?.name === deposit.name

                    return (
                      <button
                        type="button"
                        key={
                          deposit.id ??
                          `${deposit.name}-${index}`
                        }
                        className={`area-card ${
                          isSelected ? 'active' : ''
                        }`}
                        onClick={() => {
                          handleSelectDeposit(deposit)
                        }}
                        aria-pressed={isSelected}
                      >
                        <span
                          className="area-color-indicator"
                          style={{
                            backgroundColor: '#86c232',
                          }}
                        />

                        <span className="area-card-content">

                          <span className="area-header">
                            <span className="area-name">
                              {deposit.name ||
                                'Без названия'}
                            </span>
                          </span>

                          <span className="area-details">

                            <span className="area-detail">
                              <span>
                                Блок проверки
                              </span>

                              <strong>
                                {deposit.fold_id ?? '—'}
                              </strong>
                            </span>

                            <span className="area-detail">
                              <span>
                                Координаты
                              </span>

                              <strong>
                                {formatNumber(
                                  deposit.latitude,
                                  3
                                )}
                                ,{' '}
                                {formatNumber(
                                  deposit.longitude,
                                  3
                                )}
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

          {/* ====================================
              СЛОИ КАРТЫ
          ==================================== */}

          <section className="sidebar-section layers-section">

            <div className="section-heading">
              <div>
                <h3>Слои карты</h3>

                <p>
                  Отображение данных на карте
                </p>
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
                color="#86c232"
              />

              <LayerToggle
                checked={showDeposits}
                onChange={setShowDeposits}
                icon={MapPinned}
                title="Месторождения"
                description="Известные месторождения"
                count={deposits.length}
                color="#61892f"
              />

              <LayerToggle
                checked={showSeismicData}
                onChange={setShowSeismicData}
                icon={Activity}
                title="Сейсмические данные"
                description="Данные отсутствуют"
                color="#86c232"
              />

            </div>

            {showSeismicData && (
              <div className="layer-notice">
                <Activity size={16} />

                <p>
                  Сейсмические данные по площади
                  пока не загружены.
                </p>
              </div>
            )}

          </section>

          {/* ====================================
              ЛЕГЕНДА
          ==================================== */}

          <section className="sidebar-section legend-section">

            <div className="section-heading">
              <div>
                <h3>Легенда</h3>

                <p>
                  Обозначения на карте
                </p>
              </div>

              <CircleDot
                size={18}
                className="legend-heading-icon"
              />
            </div>

            <div className="legend-list">

              <div className="legend-item legend-gradient-row">
                <span
                  className="legend-gradient"
                  aria-hidden="true"
                />

                <span>
                  Перспективность участка от низкой к высокой
                </span>
              </div>

              <div
                className="legend-gradient-scale"
                aria-hidden="true"
              >
                <span>низкая</span>
                <span>средняя</span>
                <span>высокая</span>
              </div>

              <div className="legend-item">
                <span className="legend-point legend-deposit" />

                <span>
                  Месторождение
                </span>
              </div>

              <div className="legend-note">
                Цвет показывает относительный ранг участка
                по методу «{modelLabel}».
                Это не вероятность открытия месторождения.
              </div>

              <div className="legend-terms">

                <div className="legend-terms-title">
                  ТЕРМИНЫ
                </div>

                <div>
                  <b>Перспективность</b>

                  <span>
                    Сравнительная оценка участка
                    по набору геологических признаков.
                  </span>
                </div>

                <div>
                  <b>Литология</b>

                  <span>
                    Состав и тип горных пород.
                  </span>
                </div>

                <div>
                  <b>Разлом</b>

                  <span>
                    Нарушение сплошности пород,
                    вдоль которого блоки смещались.
                  </span>
                </div>

                <div>
                  <b>Ячейка сетки</b>

                  <span>
                    Расчётный квадрат территории
                    размером 1 × 1 км.
                  </span>
                </div>

                <div>
                  <b>Вес доказательств (WoE)</b>

                  <span>
                    Метод оценки связи признаков
                    с известными месторождениями.
                  </span>
                </div>

              </div>

            </div>

          </section>

        </div>

        {/* ======================================
            ПОДВАЛ САЙДБАРА
        ====================================== */}

        <div className="map-sidebar-footer">
          <span className="map-status-dot" />

          <span>
            Источник: сервер GeoLens
          </span>

          <span className="map-footer-count">
            {deposits.length} объектов
          </span>
        </div>

      </aside>

      {/* ========================================
          ОСНОВНАЯ ОБЛАСТЬ КАРТЫ
      ======================================== */}

      <main className="map-container">

        {/* Информация поверх карты */}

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

        {/* Авторство картографической подложки */}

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
            style={{
              color: 'inherit',
              textDecoration: 'none',
            }}
          >
            {baseLayer === 'humanitarian'
              ? 'Tiles © Esri'
              : '© OpenStreetMap contributors'}
          </a>
        </div>

        {/* ======================================
            LEAFLET MAP
        ====================================== */}

        <MapContainer
          center={mapCenter}
          zoom={mapZoom}
          minZoom={MIN_ZOOM}
          maxZoom={MAX_ZOOM}
          zoomControl={false}
          attributionControl={false}
          style={{
            height: '100%',
            width: '100%',
          }}
          scrollWheelZoom
        >

          {/* ====================================
              БАЗОВАЯ ПОДЛОЖКА
          ==================================== */}

          {baseLayer === 'standard' ? (
            <TileLayer
              key="osm-standard"
              url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
              tileSize={256}
              maxNativeZoom={19}
              maxZoom={MAX_ZOOM}
              detectRetina
              keepBuffer={4}
              updateWhenIdle
              updateWhenZooming={false}
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
            />
          ) : (
            <TileLayer
              key="esri-gray-canvas"
              url="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"
              maxNativeZoom={16}
              maxZoom={MAX_ZOOM}
              keepBuffer={4}
              updateWhenIdle
              updateWhenZooming={false}
              attribution="Tiles © Esri"
            />
          )}

          {/* ====================================
              СИНХРОНИЗАЦИЯ КАРТЫ
          ==================================== */}

          <MapViewSync />

          {/* Первоначальное позиционирование */}

          <MapViewport
            allPositions={allPositions}
          />

          {/* Перемещение к выбранному объекту */}

          <MapFlyTo
            target={selectedArea}
          />

          {/* Обработка кликов */}

          <MapClickHandler
            onPickCell={handlePickCell}
          />

          {/* ====================================
              РАСТРОВЫЙ СЛОЙ ПЕРСПЕКТИВНОСТИ
          ==================================== */}

          {showScores && (
            <ImageOverlay
              key={`scores-${model}`}
              url={getScoresMapPngUrl(model)}
              bounds={SCORES_BOUNDS}
              opacity={0.6}
              zIndex={10}
            />
          )}

          {/* ====================================
              МЕСТОРОЖДЕНИЯ
          ==================================== */}

          {showDeposits &&
            deposits.map((deposit, index) => (
              <Marker
                key={
                  deposit.id ??
                  `${deposit.name}-${index}`
                }
                icon={depositIcon}
                position={[
                  deposit.latitude,
                  deposit.longitude,
                ]}
                eventHandlers={{
                  click: () => {
                    handlePickCell(
                      deposit.latitude,
                      deposit.longitude
                    )
                  },
                }}
              />
            ))}

          {/* ====================================
              ВСПЛЫВАЮЩАЯ ОЦЕНКА ЯЧЕЙКИ
          ==================================== */}

          {clickedCell && (
            <Popup
              key={`${clickedCell.latitude}-${clickedCell.longitude}`}
              position={[
                clickedCell.latitude,
                clickedCell.longitude,
              ]}
              minWidth={240}
              maxWidth={280}
              autoPan
              keepInView
              autoPanPaddingTopLeft={[24, 104]}
              autoPanPaddingBottomRight={[96, 28]}
              eventHandlers={{
                remove: () => {
                  setClickedCell((current) => {
                    if (
                      current?.latitude === clickedCell.latitude &&
                      current?.longitude === clickedCell.longitude
                    ) {
                      cellRequestId.current += 1
                      return null
                    }

                    return current
                  })
                },
              }}
            >
              <CellPopupContent
                cell={clickedCell}
                modelLabel={modelLabel}
              />
            </Popup>
          )}

          {/* ====================================
              ЭЛЕМЕНТЫ УПРАВЛЕНИЯ
          ==================================== */}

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
