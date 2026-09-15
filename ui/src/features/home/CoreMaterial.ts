import { shaderMaterial } from '@react-three/drei'
import { extend } from '@react-three/fiber'
import type { ThreeElement } from '@react-three/fiber'
import * as THREE from 'three'

/** Ashima Arts simplex noise (3D) — shared by the vertex and fragment stages. */
const SIMPLEX = /* glsl */ `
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
`

/**
 * Sai Core surface — a backlit glass volume, not a lit ball.
 *
 * The defining read is "dark centre, luminous rim": light collects at the
 * silhouette where the view ray travels furthest through the body, while the
 * core stays deep and partly transparent. Lighting the centre brightly (a
 * conventional key-light + specular setup) is exactly what makes a sphere
 * read as plastic.
 *
 *   - Fresnel is the primary light source, in two bands (broad + hot edge)
 *   - the interior is dark and alpha-thin, so the background shows through
 *   - suspended haze gives the volume something to catch light on
 *   - a faint key-light term keeps it from being a symmetric ring
 *   - one small glint for glassiness, deliberately not a highlight
 *
 * Geometry stays a plain icosahedron; all sophistication lives here.
 */
export const CoreMaterial = shaderMaterial(
  {
    uTime: 0,
    uDeformation: 0.04,
    uTurbulence: 0.12,
    uBreathingSpeed: 0.11,
    uEnergy: 0.2,
    uRimIntensity: 0.4,
    uInnerLight: 0.3,
    uSpecular: 0.5,
    uDeep: new THREE.Color('#14122a'),
    uLight: new THREE.Color('#b9aaff'),
    uIridescent: new THREE.Color('#8ed0ff'),
  },
  /* glsl */ `
    uniform float uTime;
    uniform float uDeformation;
    uniform float uTurbulence;
    uniform float uBreathingSpeed;
    varying vec3 vNormal;
    varying vec3 vPosition;
    varying vec3 vObjectPos;

    ${SIMPLEX}

    void main() {
      vObjectPos = position;
      float slow = uTime * uBreathingSpeed;
      // Two octaves so the silhouette undulates without looking lumpy.
      float n = snoise(position * 1.4 + slow * 0.5) * 0.7
              + snoise(position * 3.1 - slow * 0.35) * 0.3;

      // IcosahedronGeometry is non-indexed with flat per-face normals, which
      // shows up as faceting across the whole surface. For a sphere centred
      // at the origin the exact normal is the normalised position, so derive
      // it here instead of trusting the attribute.
      vec3 smoothNormal = normalize(position);
      vec3 displaced = position + smoothNormal * n * uDeformation * uTurbulence;

      vNormal = normalize(normalMatrix * smoothNormal);
      vec4 mvPosition = modelViewMatrix * vec4(displaced, 1.0);
      vPosition = mvPosition.xyz;
      gl_Position = projectionMatrix * mvPosition;
    }
  `,
  /* glsl */ `
    uniform float uTime;
    uniform float uBreathingSpeed;
    uniform float uTurbulence;
    uniform float uEnergy;
    uniform float uRimIntensity;
    uniform float uInnerLight;
    uniform float uSpecular;
    uniform vec3 uDeep;
    uniform vec3 uLight;
    uniform vec3 uIridescent;
    varying vec3 vNormal;
    varying vec3 vPosition;
    varying vec3 vObjectPos;

    ${SIMPLEX}

    void main() {
      vec3 n = normalize(vNormal);
      vec3 viewDir = normalize(-vPosition);
      vec3 keyDir = normalize(vec3(-0.40, 0.52, 0.76));

      // Fresnel is the light source here, not a finishing touch. Two bands:
      // a broad shoulder reaching into the body, and a hot line at the edge.
      float fres = 1.0 - max(dot(n, viewDir), 0.0);
      float rimBroad = pow(fres, 2.1);
      float rimEdge = pow(fres, 5.5);

      float ndl = dot(n, keyDir);
      float wrapped = max((ndl + 0.5) / 1.5, 0.0);

      // Haze suspended in the volume, offset along the view ray so it reads
      // as interior structure rather than surface texture. Low frequency on
      // purpose — raising it turns the orb into a rock.
      float t = uTime * uBreathingSpeed;
      vec3 inner = vObjectPos - viewDir * 0.42;
      float mist = snoise(inner * 1.25 + vec3(0.0, t * 0.5, t * 0.25)) * 0.72
                 + snoise(inner * 2.4 - vec3(t * 0.3, 0.0, 0.0)) * 0.28;
      mist = mist * 0.5 + 0.5;

      // Dark interior: deep body colour with the haze catching a little light.
      vec3 color = uDeep * (0.5 + 0.5 * mist);
      color += uLight * uInnerLight * mist * 0.3 * (0.4 + 0.6 * wrapped);
      // Turbulence stirs the interior without touching the colour ramp.
      color += uLight * (mist - 0.5) * uTurbulence * 0.3;

      // The silhouette is where the view ray travels furthest through the
      // body, so that is where the light collects.
      color += uLight * rimBroad * uRimIntensity * 1.55;
      color += mix(uLight, uIridescent, 0.4) * rimEdge * uRimIntensity * 1.8;

      // A faint key-light bias so the rim is not a perfectly even ring.
      color += uLight * pow(wrapped, 2.2) * 0.1;

      // One small glint. Deliberately not a highlight — a highlight is what
      // makes it look like a lit solid.
      vec3 halfKey = normalize(keyDir + viewDir);
      color += vec3(1.0) * pow(max(dot(n, halfKey), 0.0), 62.0) * uSpecular * 0.3;

      color += uLight * uEnergy * 0.07;

      // Thin in the middle, solid at the rim — the background reads through
      // the core, which is what makes it glass instead of a painted ball.
      float alpha = clamp(0.26 + rimBroad * 0.9 + uEnergy * 0.12, 0.0, 1.0);
      gl_FragColor = vec4(color, alpha);
    }
  `,
)

/**
 * Light escaping around the core — stands in for a bloom pass without a
 * postprocessing pipeline. Three terms anchored to the sphere's silhouette:
 * a bright line hugging the rim, a mid bloom, and a wide ambient wash. A
 * single center-peaked gradient would put all its energy behind the sphere
 * where none of it is visible.
 */
export const HaloMaterial = shaderMaterial(
  {
    uOpacity: 0.22,
    uRadius: 1.02,
    uSize: 4.2,
    uColor: new THREE.Color('#9b8cff'),
    uEdgeColor: new THREE.Color('#cfc4ff'),
  },
  /* glsl */ `
    varying vec2 vUv;
    void main() {
      vUv = uv;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    }
  `,
  /* glsl */ `
    uniform float uOpacity;
    uniform float uRadius;
    uniform float uSize;
    uniform vec3 uColor;
    uniform vec3 uEdgeColor;
    varying vec2 vUv;
    void main() {
      float r = distance(vUv, vec2(0.5)) * uSize;
      float outside = max(r - uRadius, 0.0);

      float rim   = exp(-pow(outside / 0.085, 1.7));
      float bloom = exp(-pow(outside / 0.34, 1.5));
      float wash  = exp(-pow(outside / 1.15, 1.35));
      float glow = rim * 0.42 + bloom * 0.38 + wash * 0.20;

      // Taper to exactly zero before the quad's edge so it never shows.
      glow *= smoothstep(uSize * 0.5, uSize * 0.3, r);

      // Hotter and slightly cooler right at the rim, settling into the body
      // colour as it spreads.
      vec3 tint = mix(uColor, uEdgeColor, rim * 0.8);

      // A wide, very dark gradient bands hard on 8-bit output — a sub-LSB
      // dither breaks the bands without being visible itself.
      float dither = (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0;
      gl_FragColor = vec4(tint, max(glow * uOpacity + dither, 0.0));
    }
  `,
)

extend({ CoreMaterial, HaloMaterial })

declare module '@react-three/fiber' {
  interface ThreeElements {
    coreMaterial: ThreeElement<typeof CoreMaterial>
    haloMaterial: ThreeElement<typeof HaloMaterial>
  }
}
