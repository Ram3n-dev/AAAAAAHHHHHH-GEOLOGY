# GeoLens frontend redesign

## What changed
- Introduced a shared Geological Intelligence theme: charcoal surfaces, olive/lime accent, Poppins headings and Open Sans UI text.
- Refined global shell, sidebar, header, cards, focus states and motion while preserving existing routes and application logic.
- Updated the map workspace to use a dark CARTO basemap by default.
- Added a three-step basemap switch: dark street map, Macrostrat geological map tiles, and standard OpenStreetMap.
- Restyled map controls, layer cards, legend, sidebar and Leaflet popups for dark mode.
- Added a ResizeObserver to invalidate Leaflet dimensions when the map container changes size.
- Improved mobile map composition and made the map workspace use the available viewport height.

## Map sources
- Dark basemap: CARTO dark_all tiles.
- Standard basemap: OpenStreetMap tiles.
- Geological basemap: Macrostrat Carto raster tiles (`https://tiles.macrostrat.org/carto/{z}/{x}/{y}.png`).

The Macrostrat layer is a basemap option; it does not replace GeoLens' own prospectivity raster, deposit markers, scoring endpoints or model logic.

## Run locally
From `frontend/`:
```bash
npm ci
npm run dev
```

## Validation
The source edits were reviewed for balanced JSX delimiters and key references. A full Vite production build could not be completed in this environment because dependency installation did not finish; run `npm ci && npm run build` in the project environment before deployment.
