// The globe of the map of the places (map.js, view "3D"): the Earth in WebGL, the land of Natural Earth on it, seen
// from far away (orthographic), turned with the mouse. No library: one sphere, one texture drawn here from LAND (the
// same land as the flat map), a little light. The pins stay HTML (map.js): project() says where a place is on the
// screen and whether it is on the visible side.
import { LAND } from '/catalog/world.js';

const VS = `attribute vec3 p; attribute vec2 uv; uniform mat3 M; uniform vec2 S; varying vec2 v; varying float l;
void main() { vec3 q = M * p; v = uv; l = q.z; gl_Position = vec4(q.x * S.x, q.y * S.y, -q.z * .5, 1.); }`;
const FS = `precision mediump float; uniform sampler2D T; varying vec2 v; varying float l;
void main() { vec4 c = texture2D(T, v); gl_FragColor = vec4(c.rgb * (.55 + .45 * clamp(l, 0., 1.)), 1.); }`;

const RAD = Math.PI / 180;

// colors: those of the theme (CSS variables), read once a texture is made
function cssColor(el, name, fallback) {
  const v = getComputedStyle(el).getPropertyValue(name).trim();
  return v || fallback;
}

function texture(el) {   // equirectangular: u = longitude, v = latitude, the ocean, the land, the grid every 30 degrees
  const W = 2048, H = 1024, c = document.createElement('canvas');
  c.width = W; c.height = H;
  const x = c.getContext('2d'), X = lon => (lon + 180) / 360 * W, Y = lat => (90 - lat) / 180 * H;
  // the ocean: the background of the page (opaque), then its raised surface and a touch of the accent (the theme's
  // surfaces may be translucent: the texture must not be)
  x.fillStyle = cssColor(el, '--bg', '#0b0f17'); x.fillRect(0, 0, W, H);
  x.fillStyle = cssColor(el, '--surface-2', 'transparent'); x.fillRect(0, 0, W, H);
  x.globalAlpha = .12; x.fillStyle = cssColor(el, '--accent', '#5b8cff'); x.fillRect(0, 0, W, H); x.globalAlpha = 1;
  const land = cssColor(el, '--text-muted', '#8b93a7');
  x.beginPath();
  for (const r of LAND) { for (let i = 0; i < r.length; i += 2) (i ? x.lineTo : x.moveTo).call(x, X(r[i]), Y(r[i + 1])); x.closePath(); }
  x.globalAlpha = .35; x.fillStyle = land; x.fill('evenodd');
  x.globalAlpha = .8; x.strokeStyle = land; x.lineWidth = 1.5; x.stroke();
  x.globalAlpha = .25; x.lineWidth = 1;
  for (let lon = -180; lon <= 180; lon += 30) { x.beginPath(); x.moveTo(X(lon), 0); x.lineTo(X(lon), H); x.stroke(); }
  for (let lat = -60; lat <= 60; lat += 30) { x.beginPath(); x.moveTo(0, Y(lat)); x.lineTo(W, Y(lat)); x.stroke(); }
  return c;
}

function sphere(nLat = 64, nLon = 128) {
  const pos = [], uv = [], idx = [];
  for (let i = 0; i <= nLat; i++) {
    const lat = 90 - 180 * i / nLat;
    for (let j = 0; j <= nLon; j++) {
      const lon = -180 + 360 * j / nLon;
      pos.push(Math.cos(lat * RAD) * Math.sin(lon * RAD), Math.sin(lat * RAD), Math.cos(lat * RAD) * Math.cos(lon * RAD));
      uv.push(j / nLon, i / nLat);
    }
  }
  for (let i = 0; i < nLat; i++) for (let j = 0; j < nLon; j++) {
    const a = i * (nLon + 1) + j, b = a + nLon + 1;
    idx.push(a, b, a + 1, a + 1, b, b + 1);
  }
  return {pos: new Float32Array(pos), uv: new Float32Array(uv), idx: new Uint16Array(idx)};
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
  attr('p', buf(S.pos), 3); attr('uv', buf(S.uv), 2);
  buf(S.idx, gl.ELEMENT_ARRAY_BUFFER);
  const tex = gl.createTexture();
  let theme = null;
  const uM = gl.getUniformLocation(pr, 'M'), uS = gl.getUniformLocation(pr, 'S');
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
    if (theme !== now) {   // the colors of the theme in the texture (again when it changes)
      theme = now;
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, texture(canvas));
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    }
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
