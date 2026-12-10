import { create } from 'zustand'

// Енисейский кряж, центр площади PoC (58.5-60.6 с. ш., 92.3-95.0 в. д.).
const DEFAULT_MAP_CENTER = [59.55, 93.65]
const DEFAULT_MAP_ZOOM = 7
const MIN_MAP_ZOOM = 2
const MAX_MAP_ZOOM = 19

function isValidCenter(center) {
  return (
    Array.isArray(center) &&
    center.length >= 2 &&
    typeof center[0] === 'number' &&
    typeof center[1] === 'number' &&
    Number.isFinite(center[0]) &&
    Number.isFinite(center[1]) &&
    center[0] >= -90 &&
    center[0] <= 90 &&
    center[1] >= -180 &&
    center[1] <= 180
  )
}

function normalizeZoom(zoom) {
  const value = Number(zoom)

  if (!Number.isFinite(value)) {
    return DEFAULT_MAP_ZOOM
  }

  return Math.min(
    MAX_MAP_ZOOM,
    Math.max(MIN_MAP_ZOOM, Math.round(value))
  )
}

export const useMapStore = create((set) => ({
  selectedArea: null,
  layers: [],
  mapCenter: [...DEFAULT_MAP_CENTER],
  mapZoom: DEFAULT_MAP_ZOOM,

  // Выбрать участок или сбросить выбор значением null.
  setSelectedArea: (area) => {
    set({ selectedArea: area ?? null })
  },

  // Добавить слой, не создавая дубликат с тем же id.
  addLayer: (layer) => {
    if (!layer || layer.id == null) {
      return
    }

    set((state) => {
      const exists = state.layers.some(
        (item) => item.id === layer.id
      )

      if (exists) {
        return {
          layers: state.layers.map((item) =>
            item.id === layer.id ? { ...item, ...layer } : item
          ),
        }
      }

      return {
        layers: [...state.layers, layer],
      }
    })
  },

  // Удалить слой по идентификатору.
  removeLayer: (layerId) => {
    set((state) => ({
      layers: state.layers.filter(
        (layer) => layer.id !== layerId
      ),
    }))
  },

  // Заменить список слоёв.
  setLayers: (layers) => {
    set({
      layers: Array.isArray(layers)
        ? layers.filter(
            (layer) => layer && layer.id != null
          )
        : [],
    })
  },

  // Очистить список слоёв.
  clearLayers: () => set({ layers: [] }),

  // Установить центр карты в формате [широта, долгота].
  // Установить центр карты только при реальном изменении.
setMapCenter: (center) => {
  if (!isValidCenter(center)) {
    return
  }

  set((state) => {
    const sameCenter =
      Math.abs(state.mapCenter[0] - center[0]) < 0.00001 &&
      Math.abs(state.mapCenter[1] - center[1]) < 0.00001

    if (sameCenter) {
      return state
    }

    return {
      mapCenter: [center[0], center[1]],
    }
  })
},

// Установить масштаб только при реальном изменении.
setMapZoom: (zoom) => {
  const normalizedZoom = normalizeZoom(zoom)

  set((state) => {
    if (state.mapZoom === normalizedZoom) {
      return state
    }

    return {
      mapZoom: normalizedZoom,
    }
  })
},

  // Сбросить выбор и вернуть начальный вид карты.
  resetMap: () => {
    set({
      selectedArea: null,
      mapCenter: [...DEFAULT_MAP_CENTER],
      mapZoom: DEFAULT_MAP_ZOOM,
    })
  },
}))

export {
  DEFAULT_MAP_CENTER,
  DEFAULT_MAP_ZOOM,
  MIN_MAP_ZOOM,
  MAX_MAP_ZOOM,
}
