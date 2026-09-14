import { shaderMaterial } from '@react-three/drei'
import { extend } from '@react-three/fiber'
import type { ThreeElement } from '@react-three/fiber'
import * as THREE from 'three'

/**
 * Sai Core surface — a luminous, glass/pearl-like volume: lit body gradient,
 * specular highlight, Fresnel rim and a slow internal noise field. Geometry
 * stays a plain icosahedron; all the material sophistication lives here.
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
    uHueShift: 0.25,
    uDeep: new THREE.Color('#272442'),
    uLight: new THREE.Color('#b3abe2'),
    uDeepCognition: new THREE.Color('#3a2d78'),
    uLightCognition: new THREE.Color('#d2c6ff'),
  },
  /* glsl */ `
    uniform float uTime;
    uniform float uDeformation;
    uniform float uTurbulence;
    uniform float uBreathingSpeed;
    varying vec3 vNormal;
    varying vec3 vPosition;
    varying float vNoise;

    // Ashima Arts simplex noise (3D), compact form.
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

    void main() {
      vNormal = normalize(normalMatrix * normal);
      float slow = uTime * uBreathingSpeed;
      float n = snoise(position * 1.5 + slow * 0.55);
      vNoise = n;
      vec3 displaced = position + normal * n * uDeformation * uTurbulence;
      vec4 mvPosition = modelViewMatrix * vec4(displaced, 1.0);
      vPosition = mvPosition.xyz;
      gl_Position = projectionMatrix * mvPosition;
    }
  `,
  /* glsl */ `
    uniform float uEnergy;
    uniform float uRimIntensity;
    uniform float uInnerLight;
    uniform float uSpecular;
    uniform float uHueShift;
    uniform vec3 uDeep;
    uniform vec3 uLight;
    uniform vec3 uDeepCognition;
    uniform vec3 uLightCognition;
    varying vec3 vNormal;
    varying vec3 vPosition;
    varying float vNoise;

    void main() {
      vec3 n = normalize(vNormal);
      vec3 viewDir = normalize(-vPosition);
      // Fixed key light, upper-left-front. A raw ShaderMaterial ignores scene
      // lights, so the sense of volume is baked in here on purpose.
      vec3 lightDir = normalize(vec3(-0.46, 0.58, 0.85));
      vec3 halfVec = normalize(lightDir + viewDir);

      float diffuse = max(dot(n, lightDir), 0.0);
      float specTight = pow(max(dot(n, halfVec), 0.0), 34.0);
      float specWide = pow(max(dot(n, halfVec), 0.0), 6.0);
      float fresnel = pow(1.0 - max(dot(n, viewDir), 0.0), 2.6);

      vec3 deep = mix(uDeep, uDeepCognition, uHueShift);
      vec3 light = mix(uLight, uLightCognition, uHueShift);

      // Luminous body: the unlit side still glows, so the core reads as a
      // light source, not a lit object.
      float shade = 0.46 + 0.54 * pow(diffuse, 0.62);
      vec3 color = mix(deep, light, shade);

      // Light bleeding through the volume (subsurface-ish), noise-modulated.
      color += light * uInnerLight * (0.45 + 0.55 * vNoise) * 0.62;
      // Broad sheen + a tight glass highlight.
      color += light * specWide * uSpecular * 0.62;
      color += vec3(1.0, 0.99, 1.0) * specTight * uSpecular * 0.72;
      // Rim: light escaping the silhouette.
      color += light * fresnel * (uRimIntensity + 0.22) * 1.1;
      color += light * uEnergy * 0.16;

      gl_FragColor = vec4(color, clamp(0.92 + fresnel * 0.08, 0.0, 1.0));
    }
  `,
)

/**
 * Light escaping around the core — stands in for a bloom pass without a
 * postprocessing pipeline. The falloff is anchored to the sphere's silhouette
 * (brightest exactly at `uRadius`, decaying outward over `uSoftness`), not to
 * the plane's center — a center-peaked gradient would put all its energy
 * behind the sphere where none of it is visible.
 */
export const HaloMaterial = shaderMaterial(
  {
    uOpacity: 0.22,
    uRadius: 1.02,
    uSize: 4.2,
    uColor: new THREE.Color('#9b8cff'),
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
    varying vec2 vUv;
    void main() {
      float r = distance(vUv, vec2(0.5)) * uSize;
      float outside = max(r - uRadius, 0.0);
      // One pass, two terms: a tight rim glow over a wide ambient wash.
      // Stacking two meshes for this reads as concentric rings instead.
      float glow =
        0.74 * exp(-pow(outside / 0.26, 1.5)) +
        0.26 * exp(-pow(outside / 0.95, 1.5));
      // Taper to exactly zero before the quad's edge so it never shows.
      glow *= smoothstep(uSize * 0.5, uSize * 0.3, r);
      // A wide, very dark gradient bands hard on 8-bit output — a sub-LSB
      // dither breaks the bands without being visible itself.
      float dither = (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0;
      gl_FragColor = vec4(uColor, max(glow * uOpacity + dither, 0.0));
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
