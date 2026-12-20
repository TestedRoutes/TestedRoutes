// build-overview-map.mjs
//
// Renders an overview map of Switzerland for the Simplon Pass -> Saas-Fee guide.
// Source data: Natural Earth 1:50m (public domain), cached locally on first run.
// Projection: equirectangular with cosine correction at the bbox center latitude
//             - accurate enough at country scale, simpler than full Mercator,
//               and avoids the polar stretching Mercator introduces further north.
// Output:    UTF-8 SVG, vector-clean, importable to InDesign.

import https from 'node:https';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const dataDir = path.join(__dirname, 'data');
const outPath = 'C:/Users/pauli/Desktop/simplon-saas-fee-overview.svg';

const SOURCES = {
  countries: 'https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson',
  lakes:     'https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_lakes.geojson',
};

// ---------- viewport + bbox ----------
const VIEW_W = 800;
const VIEW_H = 500;
const PADDING = 50;
// bbox covers Switzerland with enough margin to show neighbors for context
const BBOX = { west: 5.5, east: 11.0, south: 45.5, north: 48.0 };

// ---------- markers ----------
const CITIES = [
  { name: 'Zurich',  lng: 8.541, lat: 47.376, anchor: 'start', dx:  9, dy:  4 },
  { name: 'Bern',    lng: 7.447, lat: 46.948, anchor: 'end',   dx: -9, dy:  4 },
  { name: 'Basel',   lng: 7.588, lat: 47.560, anchor: 'start', dx:  9, dy:  4 },
  { name: 'Geneve',  lng: 6.143, lat: 46.204, anchor: 'end',   dx: -9, dy:  4 },
];

const HIKE = [
  { name: 'Brig',         lng: 7.987, lat: 46.317, anchor: 'end',   dx: -9, dy:  4, r: 5   },
  { name: 'Simplon Pass', lng: 8.034, lat: 46.249, anchor: 'start', dx:  9, dy:  4, r: 5.5 },
  { name: 'Gspon',        lng: 7.882, lat: 46.211, anchor: 'end',   dx: -9, dy:  4, r: 5   },
  { name: 'Saas-Fee',     lng: 7.927, lat: 46.108, anchor: 'start', dx:  9, dy: 16, r: 5.5 },
];

const ROUTE_LNGLAT = [[8.034, 46.249], [7.882, 46.211], [7.927, 46.108]]; // Simplon -> Gspon -> Saas-Fee
const GATEWAY_LNGLAT = [[7.987, 46.317], [8.034, 46.249]];                // Brig -> Simplon Pass

// Static label positions for neighboring countries (projected SVG coords).
// Picked by eye to land in clearly-foreign territory inside the visible bbox.
const NEIGHBOR_LABELS = {
  'France':  { x: 100, y: 250 },
  'Germany': { x: 400, y: 75  },
  'Italy':   { x: 540, y: 475 },
  'Austria': { x: 720, y: 175 },
};

// ---------- download helper ----------
function download(url, dest) {
  return new Promise((resolve, reject) => {
    if (fs.existsSync(dest) && fs.statSync(dest).size > 10000) return resolve(dest);
    console.log('Downloading', url);
    https.get(url, (res) => {
      if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
        res.resume();
        return download(res.headers.location, dest).then(resolve, reject);
      }
      if (res.statusCode !== 200) return reject(new Error(`HTTP ${res.statusCode} for ${url}`));
      const file = fs.createWriteStream(dest);
      res.pipe(file);
      file.on('finish', () => file.close(() => resolve(dest)));
      file.on('error', reject);
    }).on('error', reject);
  });
}

// ---------- projection ----------
const lngCenter = (BBOX.west + BBOX.east) / 2;
const latCenter = (BBOX.south + BBOX.north) / 2;
const cosLat = Math.cos(latCenter * Math.PI / 180);

const mapW = VIEW_W - 2 * PADDING;
const mapH = VIEW_H - 2 * PADDING;
const lngSpan = (BBOX.east - BBOX.west) * cosLat;
const latSpan = (BBOX.north - BBOX.south);
const scale = Math.min(mapW / lngSpan, mapH / latSpan);
const offsetX = PADDING + (mapW - lngSpan * scale) / 2;
const offsetY = PADDING + (mapH - latSpan * scale) / 2;

function project([lng, lat]) {
  return [
    offsetX + (lng - BBOX.west) * cosLat * scale,
    offsetY + (BBOX.north - lat) * scale,
  ];
}

// ---------- geometry helpers ----------
function ringToPath(ring) {
  // Drop consecutive duplicates and round to 1dp to keep SVG file lean.
  const pts = ring.map(project);
  let d = `M ${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
  for (let i = 1; i < pts.length; i++) {
    d += ` L ${pts[i][0].toFixed(1)},${pts[i][1].toFixed(1)}`;
  }
  return d + ' Z';
}

function featureToPath(feature) {
  const g = feature.geometry;
  const polys = g.type === 'Polygon' ? [g.coordinates] : g.coordinates;
  return polys.flatMap(poly => poly.map(ringToPath)).join(' ');
}

function bboxIntersects(feature, bbox) {
  const g = feature.geometry;
  const polys = g.type === 'Polygon' ? [g.coordinates] : g.coordinates;
  return polys.some(poly => poly.some(ring =>
    ring.some(([lng, lat]) =>
      lng >= bbox.west && lng <= bbox.east && lat >= bbox.south && lat <= bbox.north
    )
  ));
}

// ---------- main ----------
async function main() {
  const countriesPath = path.join(dataDir, 'ne_50m_admin_0_countries.geojson');
  const lakesPath = path.join(dataDir, 'ne_50m_lakes.geojson');
  await download(SOURCES.countries, countriesPath);
  await download(SOURCES.lakes, lakesPath);

  const countries = JSON.parse(fs.readFileSync(countriesPath, 'utf-8'));
  const lakes = JSON.parse(fs.readFileSync(lakesPath, 'utf-8'));

  const ch = countries.features.find(f =>
    (f.properties.NAME || f.properties.SOVEREIGNT) === 'Switzerland'
  );
  if (!ch) throw new Error('Switzerland not found in countries dataset');

  const neighborNames = ['France', 'Germany', 'Italy', 'Austria', 'Liechtenstein'];
  const neighbors = countries.features
    .filter(f => neighborNames.includes(f.properties.NAME));

  const visibleLakes = lakes.features.filter(f => bboxIntersects(f, BBOX));

  // Compute marker positions
  const cities = CITIES.map(m => ({ ...m, p: project([m.lng, m.lat]) }));
  const hike = HIKE.map(m => ({ ...m, p: project([m.lng, m.lat]) }));
  const route = ROUTE_LNGLAT.map(project);
  const gateway = GATEWAY_LNGLAT.map(project);

  // Build SVG
  const neighborPaths = neighbors.map(f =>
    `<path class="neighbor" d="${featureToPath(f)}"/>`
  ).join('\n    ');

  const lakePaths = visibleLakes.map(f =>
    `<path class="lake" d="${featureToPath(f)}"/>`
  ).join('\n    ');

  const countryLabels = Object.entries(NEIGHBOR_LABELS).map(([name, p]) =>
    `<text class="country-label" x="${p.x}" y="${p.y}" text-anchor="middle">${name.toUpperCase()}</text>`
  ).join('\n  ');

  const cityMarkers = cities.map(m => `
  <g>
    <circle class="city-dot" cx="${m.p[0].toFixed(1)}" cy="${m.p[1].toFixed(1)}" r="4.5"/>
    <text class="city-label" x="${(m.p[0] + m.dx).toFixed(1)}" y="${(m.p[1] + m.dy).toFixed(1)}" text-anchor="${m.anchor}">${m.name}</text>
  </g>`).join('');

  const hikeMarkers = hike.map(m => `
  <g>
    <circle class="hike-dot" cx="${m.p[0].toFixed(1)}" cy="${m.p[1].toFixed(1)}" r="${m.r}"/>
    <text class="hike-label" x="${(m.p[0] + m.dx).toFixed(1)}" y="${(m.p[1] + m.dy).toFixed(1)}" text-anchor="${m.anchor}">${m.name}</text>
  </g>`).join('');

  const routePoints = route.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
  const gatewayPoints = gateway.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');

  const svg = `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${VIEW_W} ${VIEW_H}" font-family="Helvetica Neue, Arial, sans-serif">
  <defs>
    <style>
      .bg            { fill: #F4EDDD; }
      .neighbor      { fill: #EBE0CB; stroke: #D4C2A6; stroke-width: 0.5; stroke-linejoin: round; }
      .country       { fill: #FFFFFF; stroke: #6B5D45; stroke-width: 1.4; stroke-linejoin: round; }
      .lake          { fill: #C5D5DD; stroke: #A8BCC6; stroke-width: 0.5; stroke-linejoin: round; }
      .city-dot      { fill: #6B6B6B; stroke: #FFFFFF; stroke-width: 1.5; }
      .city-label    { fill: #1F2937; font-size: 13px; font-weight: 500; }
      .hike-dot      { fill: #B85C2A; stroke: #FFFFFF; stroke-width: 1.5; }
      .hike-label    { fill: #1F2937; font-size: 12.5px; font-weight: 600; }
      .hike-route    { fill: none; stroke: #B85C2A; stroke-width: 2.2; stroke-dasharray: 5 4; stroke-linecap: round; stroke-linejoin: round; }
      .gateway       { fill: none; stroke: #B85C2A; stroke-width: 1; stroke-dasharray: 2 3; }
      .country-label { fill: #B0A088; font-size: 10.5px; font-weight: 500; letter-spacing: 1.4px; }
      .title         { fill: #1F2937; font-size: 22px; font-weight: 700; letter-spacing: 0.3px; }
      .subtitle      { fill: #6B6B6B; font-size: 12px; letter-spacing: 1.5px; }
      .legend-text   { fill: #1F2937; font-size: 11px; }
      .compass       { fill: #1F2937; }
    </style>
    <clipPath id="map-clip">
      <rect x="0" y="0" width="${VIEW_W}" height="${VIEW_H}"/>
    </clipPath>
  </defs>

  <rect class="bg" width="${VIEW_W}" height="${VIEW_H}"/>

  <g clip-path="url(#map-clip)">
    ${neighborPaths}
    <path class="country" d="${featureToPath(ch)}"/>
    ${lakePaths}
  </g>

  ${countryLabels}

  <polyline class="gateway" points="${gatewayPoints}"/>
  <polyline class="hike-route" points="${routePoints}"/>
${cityMarkers}
${hikeMarkers}

  <text class="subtitle" x="50" y="32">SWITZERLAND · VALAIS</text>
  <text class="title" x="50" y="58">Simplon Pass → Saas-Fee</text>

  <g transform="translate(50, 460)">
    <circle class="city-dot" cx="6" cy="0" r="4.5"/>
    <text class="legend-text" x="18" y="4">Major city</text>
    <circle class="hike-dot" cx="106" cy="0" r="5"/>
    <text class="legend-text" x="118" y="4">Hike location</text>
    <line class="hike-route" x1="220" y1="0" x2="252" y2="0"/>
    <text class="legend-text" x="260" y="4">Route</text>
  </g>

  <g transform="translate(745, 50)">
    <polygon class="compass" points="0,-14 5,8 0,3 -5,8"/>
    <text class="legend-text" x="0" y="24" text-anchor="middle" font-weight="600">N</text>
  </g>
</svg>
`;

  fs.writeFileSync(outPath, svg, 'utf-8');
  console.log('Wrote', outPath);
  console.log('Switzerland feature:', ch.properties.NAME, '- geometry type:', ch.geometry.type);
  console.log('Neighbors found:', neighbors.map(f => f.properties.NAME).join(', '));
  console.log('Lakes in bbox:', visibleLakes.map(f => f.properties.name || '?').join(', '));
}

main().catch(e => { console.error(e); process.exit(1); });
