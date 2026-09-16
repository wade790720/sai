import { shaderMaterial } from '@react-three/drei'
import { extend, type ThreeElement } from '@react-three/fiber'
import * as THREE from 'three'

/**
 * Knowledge bodies in Sai's material language (K-003.2).
 *
 * The concept spheres were meshStandardMaterial lit by an ambient light and
 * two directionals — the exact setup that makes a sphere read as plastic, and
 * the one already rejected on Sai Core. This is the same light model the Core
 * settled on: Fresnel is the light source, the interior stays dark and
 * alpha-thin so the background reads through, and light collects at the
 * silhouette where the view ray travels furthest through the body.
 *
 * Deliberately simpler than CoreMaterial: no simplex noise and no vertex
 * displacement. A galaxy renders up to ~14 of these at a fraction of the
 * Core's on-screen size, where interior turbulence costs frames and reads as
 * dirt rather than depth.
 *
 * Depth haze is part of the shader rather than scene fog, because these are
 * raw ShaderMaterials that three's fog plumbing does not reach. Distant
 * bodies fade toward the environment colour, which is what makes the scene
 * read as space instead of a flat plane of balls.
 */
export const NodeMaterial = shaderMaterial(
  {
    uDeep: new THREE.Color('#12171c'),
    uLight: new THREE.Color('#9fb6c9'),
    /** Rim brightness — the body's presence. */
    uRim: 0.55,
    /** Extra inner glow, driven by recorded epistemic weight. */
    uEnergy: 0.0,
    /** 1 = fully present, lower = pushed back out of focus. */
    uPresence: 1.0,
    uFog: new THREE.Color('#0b0d0e'),
    uFogNear: 8.0,
    uFogFar: 42.0,
  },
  /* glsl */ `
    varying vec3 vNormal;
    varying vec3 vPosition;

    void main() {
      // Exact normal for a sphere centred on its own origin; avoids the
      // faceting a low-segment sphere's attribute normals would show.
      vec3 smoothNormal = normalize(position);
      vNormal = normalize(normalMatrix * smoothNormal);
      vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
      vPosition = mvPosition.xyz;
      gl_Position = projectionMatrix * mvPosition;
    }
  `,
  /* glsl */ `
    uniform vec3 uDeep;
    uniform vec3 uLight;
    uniform float uRim;
    uniform float uEnergy;
    uniform float uPresence;
    uniform vec3 uFog;
    uniform float uFogNear;
    uniform float uFogFar;
    varying vec3 vNormal;
    varying vec3 vPosition;

    void main() {
      vec3 n = normalize(vNormal);
      vec3 viewDir = normalize(-vPosition);
      vec3 keyDir = normalize(vec3(-0.35, 0.55, 0.75));

      // Two Fresnel bands: a broad shoulder reaching into the body and a hot
      // line at the very edge.
      float fres = 1.0 - max(dot(n, viewDir), 0.0);
      float rimBroad = pow(fres, 2.0);
      float rimEdge = pow(fres, 5.2);

      float wrapped = max((dot(n, keyDir) + 0.5) / 1.5, 0.0);

      // Dark interior. Lighting the centre is what makes a ball.
      vec3 color = uDeep * 0.62;
      color += uLight * uEnergy * 0.16 * (0.35 + 0.65 * wrapped);

      color += uLight * rimBroad * uRim * 1.45;
      color += uLight * rimEdge * uRim * 1.7;

      // Faint key bias so the rim is not a perfectly even ring.
      color += uLight * pow(wrapped, 2.4) * 0.07;

      // Thin in the middle, solid at the rim.
      float alpha = clamp(0.24 + rimBroad * 0.82 + uEnergy * 0.10, 0.0, 1.0);

      // Distance haze — the cue that makes depth legible without motion.
      float fogAmount = smoothstep(uFogNear, uFogFar, -vPosition.z);
      color = mix(color, uFog, fogAmount);
      alpha *= (1.0 - fogAmount * 0.70);

      alpha *= uPresence;

      // Sub-LSB dither: wide dark gradients band hard on 8-bit output.
      float dither = (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0;
      gl_FragColor = vec4(color + dither, alpha);
    }
  `,
)

/**
 * The light a body sheds into the space around it.
 *
 * Rendered as a slightly larger back-side shell rather than a camera-facing
 * quad, so it needs no billboarding and cannot be clipped by the sphere in
 * front of it.
 */
export const NodeGlowMaterial = shaderMaterial(
  {
    uLight: new THREE.Color('#9fb6c9'),
    uStrength: 0.35,
    uPresence: 1.0,
    uFogNear: 8.0,
    uFogFar: 42.0,
  },
  /* glsl */ `
    varying vec3 vNormal;
    varying vec3 vPosition;
    void main() {
      vNormal = normalize(normalMatrix * normalize(position));
      vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
      vPosition = mvPosition.xyz;
      gl_Position = projectionMatrix * mvPosition;
    }
  `,
  /* glsl */ `
    uniform vec3 uLight;
    uniform float uStrength;
    uniform float uPresence;
    uniform float uFogNear;
    uniform float uFogFar;
    varying vec3 vNormal;
    varying vec3 vPosition;

    void main() {
      vec3 n = normalize(vNormal);
      vec3 viewDir = normalize(-vPosition);
      // Back-side shell: the silhouette is where the normal turns away.
      float fres = 1.0 - max(dot(n, -viewDir), 0.0);
      float glow = pow(fres, 2.6);

      float fogAmount = smoothstep(uFogNear, uFogFar, -vPosition.z);
      float a = glow * uStrength * uPresence * (1.0 - fogAmount * 0.85);

      float dither = (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0;
      gl_FragColor = vec4(uLight, max(a + dither, 0.0));
    }
  `,
)

extend({ NodeMaterial, NodeGlowMaterial })

declare module '@react-three/fiber' {
  interface ThreeElements {
    nodeMaterial: ThreeElement<typeof NodeMaterial>
    nodeGlowMaterial: ThreeElement<typeof NodeGlowMaterial>
  }
}
