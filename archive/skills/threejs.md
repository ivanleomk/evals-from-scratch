# Three.js Interactive 3D Web Skill

Use Three.js to build a tactile, real-time 3D interactive centerpiece inside `index.html` instead of a flat 2D illustration.

## Setup (Zero Build Step, ESM Importmap)
Include this exact `<script type="importmap">` in `<head>`:
```html
<script type="importmap">
{
  "imports": {
    "three": "https://unpkg.com/three@0.170.0/build/three.module.js",
    "three/addons/": "https://unpkg.com/three@0.170.0/examples/jsm/"
  }
}
</script>
```
Then write your 3D scene in `<script type="module">`.

## Scene & Craft Guidelines
1. **Procedural 3D Subject**: Build the hero subject with clean procedural Three.js geometry (`LatheGeometry`, `SphereGeometry`, `CylinderGeometry`, `MeshPhysicalMaterial` with roughness/clearcoat/transmission) so it renders reliably with zero external `.glb` or texture 404s.
2. **Studio Lighting**: Use a 3-point lighting rig (`HemisphereLight` + warm `DirectionalLight` key with soft shadows + cool rim light) and set `renderer.toneMapping = THREE.ACESFilmicToneMapping` + `renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))`.
3. **Interactive Controls Linked to 3D**: Switching presets, scrubbing sliders, or running timers MUST visibly animate or morph the 3D scene in real time (e.g. yolk color/glossiness, pan sizzle particles, steam/bubble motion, camera focus transition). Allow subtle drag-to-orbit (`OrbitControls` with damping, `enableZoom = false` so page scroll stays smooth).
4. **Layout & Fallback**: Give the 3D canvas a dedicated full-bleed stage container (`ResizeObserver` keeps aspect ratio crisp) paired with clean, unboxed editorial controls (no eyebrow kickers, no card grids, no emoji bullets).
5. **Verification**: When `inspect_page` is available, verify zero console/WebGL errors and confirm the 3D canvas actually renders non-blank geometry at both desktop and mobile viewports.
