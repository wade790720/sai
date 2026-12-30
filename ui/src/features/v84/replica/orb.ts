import type { OrbState } from '../orbState'
import { esc } from './html.ts'
import { el } from './svg.ts'

/** What the orbs need from the page they are drawn on. */
export interface OrbHost {
  root: HTMLElement
  /** The line under the orb for a state, in the current language. */
  stateText(state: OrbState): string
  reducedMotion(): boolean
  /** True while the star map or a region shows: only then is the map's own orb painted. */
  mapShown(): boolean
  /** A requestAnimationFrame that stops when the engine is destroyed. */
  frame(step: FrameRequestCallback): number
}

export interface Orb {
  state(): OrbState
  /** True when `set` with these values would change nothing. */
  shows(state: OrbState, text?: string, go?: string | null): boolean
  /** Draws one state on every orb and writes the line under the sidebar orb; with `go` the line is a link to that route. */
  set(state: OrbState, text?: string, go?: string | null): void
  /** Writes the current state again, after the language changed. */
  redraw(): void
  /** Adds the moving parts to the star map's orb. Call once the map is built. */
  initMap(): void
  /** Starts the shader that paints every orb. Without WebGL the CSS orbs stay. */
  initGL(): void
}

const LEVELS = ['energy', 'turb', 'breath', 'rim', 'inner', 'spec', 'halo', 'orbit'] as const
type Look = Record<(typeof LEVELS)[number], number> & { deep: string; light: string }

const LOOK: Record<OrbState, Look> = {
  idle: { energy: .16, turb: .1, breath: .1, rim: .38, inner: .24, spec: .4, halo: .16, orbit: 0, deep: '#14122a', light: '#b9aaff' },
  think: { energy: .55, turb: .34, breath: .24, rim: .7, inner: .52, spec: .5, halo: .32, orbit: .5, deep: '#1a1440', light: '#cbb8ff' },
  answer: { energy: .42, turb: .22, breath: .18, rim: .8, inner: .44, spec: .45, halo: .52, orbit: .45, deep: '#101a33', light: '#8fb4ff' },
  new: { energy: .5, turb: .18, breath: .2, rim: .9, inner: .48, spec: .48, halo: .6, orbit: .6, deep: '#241a0e', light: '#ffc47a' },
}
const STATES = Object.keys(LOOK) as OrbState[]
const hex3 = (h: string): number[] => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255)

type Vec3 = [number, number, number]
const RINGS: { tilt: Vec3; r: number; pts: number[] }[] = [
  { tilt: [Math.PI / 2.15, 0, .42], r: 1.52, pts: [0, 2.3] },
  { tilt: [Math.PI / 1.72, .5, -.3], r: 1.78, pts: [1.1] },
]
const GL_SIZE = 320
const UNIFORMS = ['uTime', 'uBreathSpeed', 'uTurb', 'uEnergy', 'uRim', 'uInner', 'uSpec', 'uHalo', 'uScale', 'uDeep', 'uLight', 'uIrid'] as const
const MAP_GRADIENTS = '<radialGradient id="ogc" cx="36%" cy="30%" r="78%"><stop offset="0" stop-color="#e2edff"/><stop offset=".3" stop-color="#86b4ff"/><stop offset=".75" stop-color="#3a66d4"/><stop offset="1" stop-color="#1c2e78"/></radialGradient><radialGradient id="oga" cx="36%" cy="30%" r="78%"><stop offset="0" stop-color="#fff1d6"/><stop offset=".3" stop-color="#f6c06a"/><stop offset=".75" stop-color="#c27a1e"/><stop offset="1" stop-color="#6b3c0c"/></radialGradient>'

const VERTEX = 'attribute vec2 p;varying vec2 v;void main(){v=p;gl_Position=vec4(p,0.,1.);}'
const FRAGMENT = `precision highp float;varying vec2 v;
uniform float uTime,uBreathSpeed,uTurb,uEnergy,uRim,uInner,uSpec,uHalo,uScale;uniform vec3 uDeep,uLight,uIrid;

  vec3 mod289(vec3 x){ return x - floor(x * (1.0 / 289.0)) * 289.0; }
  vec4 mod289(vec4 x){ return x - floor(x * (1.0 / 289.0)) * 289.0; }
  vec4 permute(vec4 x){ return mod289(((x * 34.0) + 1.0) * x); }
  vec4 taylorInvSqrt(vec4 r){ return 1.79284291400159 - 0.85373472095314 * r; }

  float snoise(vec3 v){
    const vec2 C = vec2(1.0 / 6.0, 1.0 / 3.0);
    const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
    vec3 i  = floor(v + dot(v, C.yyy));
    vec3 x0 = v - i + dot(i, C.xxx);
    vec3 g = step(x0.yzx, x0.xyz);
    vec3 l = 1.0 - g;
    vec3 i1 = min(g.xyz, l.zxy);
    vec3 i2 = max(g.xyz, l.zxy);
    vec3 x1 = x0 - i1 + C.xxx;
    vec3 x2 = x0 - i2 + C.yyy;
    vec3 x3 = x0 - D.yyy;
    i = mod289(i);
    vec4 p = permute(permute(permute(
              i.z + vec4(0.0, i1.z, i2.z, 1.0))
            + i.y + vec4(0.0, i1.y, i2.y, 1.0))
            + i.x + vec4(0.0, i1.x, i2.x, 1.0));
    float n_ = 0.142857142857;
    vec3 ns = n_ * D.wyz - D.xzx;
    vec4 j = p - 49.0 * floor(p * ns.z * ns.z);
    vec4 x_ = floor(j * ns.z);
    vec4 y_ = floor(j - 7.0 * x_);
    vec4 x = x_ * ns.x + ns.yyyy;
    vec4 y = y_ * ns.x + ns.yyyy;
    vec4 h = 1.0 - abs(x) - abs(y);
    vec4 b0 = vec4(x.xy, y.xy);
    vec4 b1 = vec4(x.zw, y.zw);
    vec4 s0 = floor(b0) * 2.0 + 1.0;
    vec4 s1 = floor(b1) * 2.0 + 1.0;
    vec4 sh = -step(h, vec4(0.0));
    vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
    vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;
    vec3 p0 = vec3(a0.xy, h.x);
    vec3 p1 = vec3(a0.zw, h.y);
    vec3 p2 = vec3(a1.xy, h.z);
    vec3 p3 = vec3(a1.zw, h.w);
    vec4 norm = taylorInvSqrt(vec4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)));
    p0 *= norm.x; p1 *= norm.y; p2 *= norm.z; p3 *= norm.w;
    vec4 m = max(0.6 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
    m = m * m;
    return 42.0 * dot(m * m, vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
  }

void main(){
 vec2 q=v*2.1;float r=length(q);
 float outside=max(r-1.02*uScale,0.);
 float rim=exp(-pow(outside/0.085,1.7)),bloom=exp(-pow(outside/0.34,1.5)),wash=exp(-pow(outside/1.15,1.35));
 float glow=(rim*.42+bloom*.38+wash*.2)*smoothstep(2.1,1.26,r);
 vec3 hc=mix(uLight,uLight*1.15,rim*.8)*glow*uHalo;float ha=clamp(glow*uHalo,0.,1.);
 vec4 o=vec4(hc,ha);
 float R=1.05*uScale;
 if(r<R){
  vec2 s=q/R;vec3 n=vec3(s,sqrt(max(0.,1.-dot(s,s))));vec3 vd=vec3(0.,0.,1.);vec3 kd=normalize(vec3(-.40,.52,.76));
  float fres=1.-max(dot(n,vd),0.);float rb=pow(fres,2.1);float re=pow(fres,5.5);
  float wr=max((dot(n,kd)+.5)/1.5,0.);
  float t=uTime*uBreathSpeed;vec3 inner=n*1.05-vd*.42;
  float mist=snoise(inner*1.25+vec3(0.,t*.5,t*.25))*.72+snoise(inner*2.4-vec3(t*.3,0.,0.))*.28;mist=mist*.5+.5;
  vec3 c=uDeep*(.5+.5*mist);
  c+=uLight*uInner*mist*.3*(.4+.6*wr);
  c+=uLight*(mist-.5)*uTurb*.3;
  c+=uLight*rb*uRim*1.55;
  c+=mix(uLight,uIrid,.4)*re*uRim*1.8;
  c+=uLight*pow(wr,2.2)*.1;
  vec3 hk=normalize(kd+vd);c+=vec3(1.)*pow(max(dot(n,hk),0.),62.)*uSpec*.3;
  c+=uLight*uEnergy*.07;
  float sa=clamp(.26+rb*.9+uEnergy*.12,0.,1.)*smoothstep(R,R-.025,r);
  o=vec4(min(c,vec3(1.))*sa+hc*(1.-sa),sa+ha*(1.-sa));
 }
 gl_FragColor=o;}`

/** The markup of one HTML orb; `size` is its CSS size class. */
export const orbHTML = (size: string): string =>
  `<span class="orbx ${size}"><i class="core"></i><i class="ring"></i><i class="dot"></i><i class="dot"></i><i class="dot"></i><i class="adot"></i></span>`

const widths = new WeakMap<Element, number>()
let sizes: ResizeObserver | undefined
/** The width of an orb, measured when it is first drawn and after each change of its size: the loops ask on every frame. */
function widthOf(orb: Element): number {
  const known = widths.get(orb)
  if (known !== undefined) return known
  sizes ??= new ResizeObserver((entries) => {
    for (const { target } of entries) {
      if (target.isConnected) widths.set(target, target.clientWidth)
      else { widths.delete(target); sizes!.unobserve(target) }
    }
  })
  sizes.observe(orb)
  const width = orb.clientWidth
  widths.set(orb, width)
  return width
}

function rot3(v: Vec3, a: Vec3): Vec3 {
  let [x, y, z] = v, c = Math.cos(a[2]), s = Math.sin(a[2]);
  [x, y] = [x * c - y * s, x * s + y * c]
  c = Math.cos(a[1]); s = Math.sin(a[1]);
  [x, z] = [x * c + z * s, -x * s + z * c]
  c = Math.cos(a[0]); s = Math.sin(a[0]);
  [y, z] = [y * c - z * s, y * s + z * c]
  return [x, y, z]
}

function drawRings(x: CanvasRenderingContext2D, px: number, orbit: number, light: number[], time: number, scale: number) {
  const k = px / 4.2, cx = px / 2, spin: Vec3 = [0, time * .18, Math.sin(time * .12) * .08], rgb = light.map((v) => Math.round(Math.min(1, v) * 255)).join(',')
  for (const R of RINGS) {
    const at = (a: number) => rot3(rot3([Math.cos(a) * R.r * scale, Math.sin(a) * R.r * scale, 0], R.tilt), spin)
    x.lineWidth = Math.max(.8, k * .008)
    let prev = at(0)
    for (let i = 1; i <= 120; i++) {
      const cur = at(i / 120 * Math.PI * 2), mx = (prev[0] + cur[0]) / 2, my = (prev[1] + cur[1]) / 2, mz = (prev[2] + cur[2]) / 2, hidden = mz < 0 && Math.hypot(mx, my) < 1.05 * scale
      x.strokeStyle = `rgba(${rgb},${(orbit * .34 * (hidden ? .12 : 1)).toFixed(3)})`
      x.beginPath(); x.moveTo(cx + prev[0] * k, cx - prev[1] * k); x.lineTo(cx + cur[0] * k, cx - cur[1] * k); x.stroke()
      prev = cur
    }
    for (const a of R.pts) {
      const p = at(a), hidden = p[2] < 0 && Math.hypot(p[0], p[1]) < 1.05 * scale, r = Math.max(1.3, k * .034)
      x.fillStyle = `rgba(${rgb},${(orbit * (hidden ? .15 : 1)).toFixed(3)})`
      x.shadowColor = `rgba(${rgb},${orbit.toFixed(3)})`
      x.shadowBlur = r * 4
      x.beginPath(); x.arc(cx + p[0] * k, cx - p[1] * k, r, 0, 7); x.fill()
      x.shadowBlur = 0
    }
  }
}

export function createOrb(host: OrbHost): Orb {
  const { root } = host
  let state: OrbState = 'idle', text = '', go = ''
  let map: { g: Element; core: Element; ctx: Element; trail: SVGCircleElement[]; asker: SVGCircleElement } | null = null

  function drawMap() {
    if (!map) return
    map.core.setAttribute('fill', state === 'answer' ? 'url(#ogc)' : state === 'new' ? 'url(#oga)' : 'url(#og)')
    for (const s of STATES) map.g.classList.toggle('st-' + s, s === state)
    map.ctx.innerHTML = ''
  }

  function set(next: OrbState, line?: string, to?: string | null) {
    state = next; text = line || ''; go = to || ''
    root.dataset.orb = next
    root.classList.toggle('busy', next === 'think' || next === 'answer')
    const t = line || host.stateText(next), side = root.querySelector<HTMLElement>('#pstat')!
    if (side.textContent !== t || (side.querySelector<HTMLElement>('[data-go]')?.dataset.go || '') !== go)
      side.innerHTML = go ? `<button type="button" class="d-link d-link-hover sai-link-plain" data-go="${esc(go)}">${esc(t)}</button>` : esc(t)
    const today = root.querySelector<HTMLElement>('#hstat')
    if (today) {
      if (today.textContent !== t) today.textContent = t
      today.dataset.s = next
    }
    drawMap()
  }

  function dots(now: number) {
    const T = host.reducedMotion() ? 0 : now / 1000, tilt = -18 * Math.PI / 180, cr = Math.cos(tilt), sr = Math.sin(tilt), moving = state === 'think' || state === 'new'
    if (moving) for (const o of root.querySelectorAll<HTMLElement>('.orbx')) {
      const w = widthOf(o)
      if (w < 20) continue
      o.querySelectorAll<HTMLElement>('.dot').forEach((d, i) => {
        const a = T * (1.15 + i * .22) + i * 2.1, x = Math.cos(a) * w * .95, y = Math.sin(a) * w * .31
        d.style.transform = `translate(${(x * cr - y * sr).toFixed(1)}px,${(x * sr + y * cr).toFixed(1)}px)`
        d.style.zIndex = Math.sin(a) > 0 ? '2' : '0'
      })
      const a = T * .7
      o.querySelector<HTMLElement>('.adot')!.style.transform = `translate(${(Math.cos(a) * w * .85).toFixed(1)}px,${(Math.sin(a) * w * .85).toFixed(1)}px)`
    }
    if (map && moving) {
      map.trail.forEach((c, i) => {
        const a = T * (1.1 + i * .18) + i * 1.6, x = Math.cos(a) * 120, y = Math.sin(a) * 36
        c.setAttribute('cx', (x * cr - y * sr).toFixed(1)); c.setAttribute('cy', (x * sr + y * cr).toFixed(1))
      })
      const a = T * .55
      map.asker.setAttribute('cx', (Math.cos(a) * 100).toFixed(1)); map.asker.setAttribute('cy', (Math.sin(a) * 100).toFixed(1))
    }
    host.frame(dots)
  }
  host.frame(dots)

  function initMap() {
    const og = root.querySelector('.orb')
    if (!og) return
    root.querySelector('#map defs')!.insertAdjacentHTML('beforeend', MAP_GRADIENTS)
    const ctx = el('g', { class: 'octxg' })
    root.querySelector('#world')!.insertBefore(ctx, root.querySelector('#gdist'))
    el('ellipse', { rx: 120, ry: 36, transform: 'rotate(-18)', class: 'othink' }, og)
    const trail = [0, 1, 2, 3].map(() => el('circle', { r: 4.5, class: 'otp' }, og))
    el('circle', { r: 100, class: 'oaskr' }, og)
    map = { g: og, core: og.querySelector('.ocore')!, ctx, trail, asker: el('circle', { r: 6.5, class: 'oad' }, og) }
    og.appendChild(map.core)
    drawMap()
  }

  function initGL() {
    const cv = document.createElement('canvas')
    cv.width = cv.height = GL_SIZE
    const gl = cv.getContext('webgl', { premultipliedAlpha: true, alpha: true, antialias: false })
    if (!gl) return
    const shader = (type: number, src: string) => {
      const x = gl.createShader(type)!
      gl.shaderSource(x, src); gl.compileShader(x)
      if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) { console.warn(gl.getShaderInfoLog(x)); return null }
      return x
    }
    const vs = shader(gl.VERTEX_SHADER, VERTEX), fs = shader(gl.FRAGMENT_SHADER, FRAGMENT)
    if (!vs || !fs) return
    const pr = gl.createProgram()!
    gl.attachShader(pr, vs); gl.attachShader(pr, fs); gl.linkProgram(pr)
    if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) return
    gl.useProgram(pr)
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW)
    const lp = gl.getAttribLocation(pr, 'p')
    gl.enableVertexAttribArray(lp); gl.vertexAttribPointer(lp, 2, gl.FLOAT, false, 0, 0)
    const u = Object.fromEntries(UNIFORMS.map((n) => [n, gl.getUniformLocation(pr, n)])) as Record<(typeof UNIFORMS)[number], WebGLUniformLocation | null>
    gl.uniform3fv(u.uIrid, hex3('#8ed0ff'))
    const P: Look = { ...LOOK.idle }, deep = hex3(LOOK.idle.deep), light = hex3(LOOK.idle.light)
    let time = 0, last = 0
    const og = root.querySelector('.orb')
    if (og) {
      const fo = el('foreignObject', { x: -114, y: -114, width: 228, height: 228, class: 'orbfo' }, og)
      const c = document.createElementNS('http://www.w3.org/1999/xhtml', 'canvas') as HTMLCanvasElement
      c.id = 'morbcv'; c.width = c.height = 456; c.style.cssText = 'width:228px;height:228px;display:block'
      fo.appendChild(c)
    }
    root.classList.add('gl')

    const paint = (c: HTMLCanvasElement, px: number, scale: number) => {
      const x = c.getContext('2d')!
      x.clearRect(0, 0, px, px); x.drawImage(cv, 0, 0, px, px)
      if (P.orbit > .01) drawRings(x, px, P.orbit, light, time, scale)
    }
    const loop = (now: number) => {
      host.frame(loop)
      if (document.hidden) return
      const rm = host.reducedMotion(), dt = Math.min(.05, (now - (last || now)) / 1000), to = LOOK[state] || LOOK.idle, damp = rm ? 1 : 1 - Math.exp(-dt * 5)
      last = now
      for (const k of LEVELS) P[k] += (to[k] - P[k]) * damp
      const td = hex3(to.deep), tl = hex3(to.light)
      for (let i = 0; i < 3; i++) { deep[i] += (td[i] - deep[i]) * damp; light[i] += (tl[i] - light[i]) * damp }
      time += rm ? 0 : dt * (state === 'idle' ? .5 : 1)
      const scale = 1 + Math.sin(time * (.9 + P.energy * 1.6)) * (.008 + P.energy * .012)
      gl.viewport(0, 0, GL_SIZE, GL_SIZE); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT)
      gl.uniform1f(u.uTime, time); gl.uniform1f(u.uBreathSpeed, P.breath); gl.uniform1f(u.uTurb, P.turb); gl.uniform1f(u.uEnergy, P.energy); gl.uniform1f(u.uRim, P.rim)
      gl.uniform1f(u.uInner, P.inner); gl.uniform1f(u.uSpec, P.spec); gl.uniform1f(u.uHalo, P.halo); gl.uniform1f(u.uScale, scale); gl.uniform3fv(u.uDeep, deep); gl.uniform3fv(u.uLight, light)
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
      const dpr = Math.min(2, devicePixelRatio || 1)
      for (const o of document.querySelectorAll<HTMLElement>('.orbx')) {
        const d = widthOf(o)
        if (!d) continue
        let c = o.querySelector<HTMLCanvasElement>('canvas.orbcv')
        if (!c) { c = document.createElement('canvas'); c.className = 'orbcv'; o.appendChild(c) }
        const px = Math.round(d * 2 * dpr)
        if (c.width !== px) c.width = c.height = px
        paint(c, px, scale)
      }
      const mc = document.getElementById('morbcv') as HTMLCanvasElement | null
      if (mc && host.mapShown()) paint(mc, mc.width, scale)
    }
    host.frame(loop)
  }

  return {
    state: () => state,
    shows: (s, line, to) => s === state && (line || '') === text && (to || '') === go,
    set,
    redraw: () => set(state, text, go),
    initMap,
    initGL,
  }
}
