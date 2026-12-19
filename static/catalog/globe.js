// The globe of the map of the places (map.js, view "3D"): the Earth in WebGL, the land of Natural Earth on it, seen
// from far away (orthographic), turned with the mouse. No library: one sphere, one texture drawn here from LAND (the
// same land as the flat map), a little light. The pins stay HTML (map.js): project() says where a place is on the
// screen and whether it is on the visible side.
// Zoomed in, the texture of the whole Earth (about 20 km a pixel) would be blurred: a second texture is drawn for the
// region seen only, at the resolution of the screen (again when the view leaves it), and the shader takes it there.
// Each pixel finds its longitude and latitude from its point of the sphere (exact, at any zoom).
import { LAND } from '/catalog/world.js';

const VS = `attribute vec3 p; uniform mat3 M; uniform vec2 S; varying vec3 w; varying float l;
void main() { vec3 q = M * p; w = p; l = q.z; gl_Position = vec4(q.x * S.x, q.y * S.y, -q.z * .5, 1.); }`;
// R: the region of the detailed texture D (degrees: lon0, lat0, lon1, lat1; lon0 > lon1: none)
const FS = `#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
uniform sampler2D T; uniform sampler2D D; uniform vec4 R; varying vec3 w; varying float l;
void main() {
  vec3 n = normalize(w);
  float lon = degrees(atan(n.x, n.z)), lat = degrees(asin(clamp(n.y, -1., 1.)));
  vec4 c = texture2D(T, vec2(lon / 360. + .5, .5 - lat / 180.));
  if (R.x < R.z) {
    float u = lon;
    if (u < R.x) u += 360.;
    if (u > R.z) u -= 360.;
    vec2 d = vec2((u - R.x) / (R.z - R.x), (R.w - lat) / (R.w - R.y));
    if (d.x >= 0. && d.x <= 1. && d.y >= 0. && d.y <= 1.) c = texture2D(D, d);
  }
  gl_FragColor = vec4(c.rgb * (.55 + .45 * clamp(l, 0., 1.)), 1.);
}`;

const RAD = Math.PI / 180;

// colors: those of the theme (CSS variables), read once a texture is made
function cssColor(el, name, fallback) {
  const v = getComputedStyle(el).getPropertyValue(name).trim();
  return v || fallback;
}

// equirectangular: x = longitude, y = latitude, the ocean, the land, the grid. win: [lon0, lat0, lon1, lat1] (the whole
// Earth by default; lon may pass ±180), W x H pixels; px: the pixels of the texture for one pixel of the screen
function texture(el, win = [-180, -90, 180, 90], W = 2048, H = 1024, px = 1, c = document.createElement('canvas')) {
  if (c.width !== W) c.width = W;
  if (c.height !== H) c.height = H;
  const [lo0, la0, lo1, la1] = win;
  const x = c.getContext('2d'), X = lon => (lon - lo0) / (lo1 - lo0) * W, Y = lat => (la1 - lat) / (la1 - la0) * H;
  // the ocean: the background of the page (opaque), then its raised surface and a touch of the accent (the theme's
  // surfaces may be translucent: the texture must not be)
  x.fillStyle = cssColor(el, '--bg', '#0b0f17'); x.fillRect(0, 0, W, H);
  x.fillStyle = cssColor(el, '--surface-2', 'transparent'); x.fillRect(0, 0, W, H);
  x.globalAlpha = .12; x.fillStyle = cssColor(el, '--accent', '#5b8cff'); x.fillRect(0, 0, W, H); x.globalAlpha = 1;
  const land = cssColor(el, '--text-muted', '#8b93a7');
  x.beginPath();
  for (const k of [-360, 0, 360]) {   // the copies of the world the region crosses (it may pass ±180)
    if (lo1 < -180 + k || lo0 > 180 + k) continue;
    for (const r of LAND) { for (let i = 0; i < r.length; i += 2) (i ? x.lineTo : x.moveTo).call(x, X(r[i] + k), Y(r[i + 1])); x.closePath(); }
  }
  x.globalAlpha = .35; x.fillStyle = land; x.fill('evenodd');
  x.globalAlpha = .8; x.strokeStyle = land; x.lineWidth = 1.5 * px; x.lineJoin = 'round'; x.stroke();
  x.globalAlpha = .25; x.lineWidth = px;
  const step = [30, 10, 5, 2, 1, .5, .2, .1].find(s => s * W / (lo1 - lo0) / px < 200) || 30;   // about 100-200 px apart on the screen
  for (let lon = Math.ceil(lo0 / step) * step; lon <= lo1; lon += step) { x.beginPath(); x.moveTo(X(lon), 0); x.lineTo(X(lon), H); x.stroke(); }
  for (let lat = Math.ceil(la0 / step) * step; lat <= la1; lat += step) { if (Math.abs(lat) < 89) { x.beginPath(); x.moveTo(0, Y(lat)); x.lineTo(W, Y(lat)); x.stroke(); } }
  return c;
}

function sphere(nLat = 64, nLon = 128) {
  const pos = [], idx = [];
  for (let i = 0; i <= nLat; i++) {
    const lat = 90 - 180 * i / nLat;
    for (let j = 0; j <= nLon; j++) {
      const lon = -180 + 360 * j / nLon;
      pos.push(Math.cos(lat * RAD) * Math.sin(lon * RAD), Math.sin(lat * RAD), Math.cos(lat * RAD) * Math.cos(lon * RAD));
    }
  }
  for (let i = 0; i < nLat; i++) for (let j = 0; j < nLon; j++) {
    const a = i * (nLon + 1) + j, b = a + nLon + 1;
    idx.push(a, b, a + 1, a + 1, b, b + 1);
  }
  return {pos: new Float32Array(pos), idx: new Uint16Array(idx)};
}

// canvas: where it is drawn. Returns null without WebGL; else {draw(st), project(lat, lon, st)}, st: {lon, lat (the
// point in the middle, degrees), zoom (1: the whole Earth), W, H (CSS pixels)}
export function makeGlobe(canvas) {
  const gl = canvas.getContext('webgl', {antialias: true, alpha: true});
  if (!gl) return null;
  const sh = (t, src) => { const s = gl.createShader(t); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const pr = gl.createProgram();
  gl.attachShader(pr, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(pr);
  if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) return null;
  gl.useProgram(pr);
  const S = sphere(), buf = (data, target = gl.ARRAY_BUFFER) => { const b = gl.createBuffer(); gl.bindBuffer(target, b); gl.bufferData(target, data, gl.STATIC_DRAW); return b; };
  const attr = (name, b, n) => { const l = gl.getAttribLocation(pr, name); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, n, gl.FLOAT, false, 0, 0); };
  attr('p', buf(S.pos), 3);
  buf(S.idx, gl.ELEMENT_ARRAY_BUFFER);
  const tex = gl.createTexture(), det = gl.createTexture();
  let theme = null, region = null;   // region: {win, zoom} of the detailed texture
  let later = 0, lastSt = null;      // the detailed texture is drawn once the view rests (a zoom or a drag is fluid)
  const detCanvas = document.createElement('canvas');   // reused: a large canvas is not made again at every change
  const REST_MS = 150;
  const uM = gl.getUniformLocation(pr, 'M'), uS = gl.getUniformLocation(pr, 'S'), uR = gl.getUniformLocation(pr, 'R');
  gl.uniform1i(gl.getUniformLocation(pr, 'T'), 0); gl.uniform1i(gl.getUniformLocation(pr, 'D'), 1);
  const maxTex = Math.min(4096, gl.getParameter(gl.MAX_TEXTURE_SIZE) || 2048);
  const upload = (unit, t, img) => {
    gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  };
  // the region seen (degrees), with a margin: none while the whole texture is sharp enough
  const seen = (st, R, dpr) => {
    if (R * 2 * Math.PI * dpr < 2048 * 1.3) return null;   // about one pixel of the texture a pixel of the screen
    const a = Math.min(Math.PI / 2, Math.asin(Math.min(1, Math.hypot(st.W, st.H) / 2 / R)) * 1.3);   // the angle from the middle to a corner
    const la0 = Math.max(-90, st.lat - a / RAD), la1 = Math.min(90, st.lat + a / RAD);
    const cl = Math.max(.05, Math.min(Math.cos(la0 * RAD), Math.cos(la1 * RAD)));   // a degree of longitude, at its narrowest
    const dl = Math.min(180, a / RAD / cl);
    return [st.lon - dl, la0, st.lon + dl, la1];
  };
  // the rotation that brings (lat, lon) of st to the middle: x right, y up, z towards the viewer
  const matrix = st => {
    const c0 = Math.cos(st.lon * RAD), s0 = Math.sin(st.lon * RAD), cp = Math.cos(st.lat * RAD), sp = Math.sin(st.lat * RAD);
    return [[c0, 0, -s0], [-s0 * sp, cp, -c0 * sp], [s0 * cp, sp, c0 * cp]];
  };
  const radius = st => Math.min(st.W, st.H) * .45 * st.zoom;
  function draw(st) {
    const dpr = window.devicePixelRatio || 1, w = Math.round(st.W * dpr), h = Math.round(st.H * dpr);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    const now = document.documentElement.dataset.theme || '';
    if (theme !== now) { theme = now; upload(0, tex, texture(canvas)); region = null; }   // the colors of the theme (again when it changes)
    const R0 = radius(st), want = seen(st, R0, dpr);
    lastSt = Object.assign({}, st);
    clearTimeout(later);
    if (!want) region = null;
    else {   // the region seen, drawn again when the view leaves the middle of it or the zoom changed much: once it rests
      const r = region, inside = r && st.lon > r.win[0] + (r.win[2] - r.win[0]) * .25 && st.lon < r.win[2] - (r.win[2] - r.win[0]) * .25
        && st.lat > r.win[1] + (r.win[3] - r.win[1]) * .25 && st.lat < r.win[3] - (r.win[3] - r.win[1]) * .25;
      if (!r || !inside || st.zoom / r.zoom > 1.4 || st.zoom / r.zoom < 1 / 1.4) later = setTimeout(() => {
        if (!canvas.isConnected || !lastSt) return;
        const s1 = lastSt, d1 = window.devicePixelRatio || 1, R1 = radius(s1), w1 = seen(s1, R1, d1);
        if (!w1) return;
        const lonPx = R1 * d1 * RAD * Math.cos(Math.min(80, Math.abs(s1.lat)) * RAD), latPx = R1 * d1 * RAD;   // screen pixels a degree
        const tw = Math.min(maxTex, Math.ceil((w1[2] - w1[0]) * lonPx)), th = Math.min(maxTex, Math.ceil((w1[3] - w1[1]) * latPx));
        upload(1, det, texture(canvas, w1, Math.max(64, tw), Math.max(64, th), Math.max(.5, tw / ((w1[2] - w1[0]) * lonPx)) * d1, detCanvas));
        region = {win: w1, zoom: s1.zoom};
        draw(s1);
      }, REST_MS);
    }
    const rw = region ? region.win : [1, 0, 0, 0];
    gl.uniform4f(uR, rw[0], rw[1], rw[2], rw[3]);
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 0); gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LESS);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    const m = matrix(st), R = radius(st);
    gl.uniformMatrix3fv(uM, false, new Float32Array([m[0][0], m[1][0], m[2][0], m[0][1], m[1][1], m[2][1], m[0][2], m[1][2], m[2][2]]));
    gl.uniform2f(uS, 2 * R / st.W, 2 * R / st.H);
    gl.drawElements(gl.TRIANGLES, S.idx.length, gl.UNSIGNED_SHORT, 0);
  }
  function project(lat, lon, st) {   // [x, y] in CSS pixels, or null on the far side
    const m = matrix(st), p = [Math.cos(lat * RAD) * Math.sin(lon * RAD), Math.sin(lat * RAD), Math.cos(lat * RAD) * Math.cos(lon * RAD)];
    const q = m.map(r => r[0] * p[0] + r[1] * p[1] + r[2] * p[2]), R = radius(st);
    return q[2] < .05 ? null : [st.W / 2 + q[0] * R, st.H / 2 - q[1] * R];
  }
  return {draw, project, radius};
}
