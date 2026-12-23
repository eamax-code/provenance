# The 3D knowledge graph's vendored stack (23 Dec 2026)

Loaded on /graph/ only, lazily, by site/graph/fg3d.js. No CDN: every file is served from this origin, under the
site's `script-src 'self'`. Rebuild with `scripts/vendor_graph3d/build.sh` (inputs and lockfile in that folder).

## Pins (exact)

| Package | Version | Licence | In the bundle |
| --- | --- | --- | --- |
| 3d-force-graph | 1.79.1 | MIT | yes |
| three-forcegraph | 1.44.5 | MIT | yes |
| three-render-objects | 1.40.5 (npm override: the newest that accepts three 0.178, so no second three is nested) | MIT | yes |
| d3-force-3d | 3.0.6 (npm override) | MIT | yes |
| three | 0.178.0 | MIT | external: site/vendor/three/0.178.0/ (official minified build), addons bundled |
| kapsule 1.16.3, accessor-fn 1.5.3, data-bind-mapper 1.0.4, index-array-by 1.4.2, polished 4.3.1, @babel/runtime 7.29.20, @tweenjs/tween.js 25.0.0, lodash-es 4.18.1, tinycolor2 1.6.0, d3-octree 1.1.2, d3-binarytree 1.0.4 | | MIT | yes |
| d3-array 3.2.5, d3-color 3.1.1, d3-dispatch 3.0.2, d3-interpolate 3.0.2, d3-quadtree 3.0.2, d3-scale 4.0.3, d3-timer 3.0.2 | | ISC | yes |

Installed by the lockfile but not shipped (stubbed or tree-shaken): float-tooltip 1.8.1 (MIT), preact 11.3.0 (MIT),
dompurify 3.5.2 (MPL-2.0 OR Apache-2.0), d3-selection 3.0.1 (ISC), @types/trusted-types 2.0.7 (MIT), ngraph.graph
20.1.2, ngraph.events 1.4.0, ngraph.random 1.2.0 (BSD-3-Clause), ngraph.forcelayout 4.0.0, ngraph.merge 1.0.0 (MIT),
d3-format 3.1.3, d3-time 3.1.1, d3-time-format 4.1.1, internmap 2.0.3 (ISC), d3-scale-chromatic 3.1.1 (ISC, with the
ColorBrewer schemes under Apache-2.0: stubbed on 23 Dec, QA F-055; the graph colours each kind by its own token). 38 packages in all; every one's
integrity in package-lock.json matched the npm registry's dist.integrity (checked 22 Dec, 0 mismatches).

Each shipped package's licence file is in LICENSES/ beside the bundle (23 files; d3-scale-chromatic's left with its stub, QA F-055); three's is also in
site/vendor/three/0.178.0/LICENSE.

## Build

- esbuild 0.28.2 (published 8 Aug 2026), run once with `npx --yes esbuild@0.28.2`, nothing installed globally.
- Command (from scripts/vendor_graph3d/build.sh):
  `esbuild entry.js --bundle --format=esm --minify --target=es2020 --legal-comments=none --external:three
  --alias:three/examples/jsm=./node_modules/three/examples/jsm --alias:float-tooltip=./stubs/float-tooltip.js
  --alias:three/webgpu=./stubs/three-webgpu.js --alias:ngraph.graph=./stubs/ngraph.js
  --alias:ngraph.forcelayout=./stubs/ngraph.js --alias:d3-scale-chromatic=./stubs/d3-scale-chromatic.js --banner:js=... --outfile=site/vendor/graph3d/1.79.1/graph3d.min.js`
- `three` stays external and the page's import map (site/graph/index.html) points it at
  /vendor/three/0.178.0/three.module.min.js, so the graph, its controls and the bloom, output and CSS2D passes share
  one THREE. The addons (OrbitControls, TrackballControls, FlyControls, DragControls, EffectComposer, RenderPass,
  ShaderPass, MaskPass, Pass, UnrealBloomPass, OutputPass, CSS2DRenderer, CopyShader, LuminosityHighPassShader,
  OutputShader) are bundled from three 0.178.0's examples/jsm and import `three` themselves.
- Stubs: `float-tooltip` (imported unconditionally by three-render-objects; it pulls in preact and DOMPurify),
  `three/webgpu` (a top-level import, used only with useWebGPU), and `ngraph.graph` / `ngraph.forcelayout` (the
  ngraph engine, unused with forceEngine('d3'); it builds its physics with `new Function`, which the CSP forbids).

## Files (sha256)

| File | Bytes | Gzipped (level 9) | sha256 |
| --- | --- | --- | --- |
| graph3d/1.79.1/graph3d.min.js | 203,623 | 57,813 | bee01a83080c0b2384acf6d99fffcb9cd16fd47d7ea7bb4631f34b2724914323 |
| three/0.178.0/three.module.min.js | 337,689 | 78,470 | c49cf3f5bfd5d7fb588b19d725e70e5bf9d88e2a4e040ffb9a64a7f8f5fb372d |
| three/0.178.0/three.core.min.js | 376,914 | 99,436 | 065c1e27e1e87051cf65e2d41d2f8f102b5dc0e5decf87d3da5fd79da6432110 |
| three/0.178.0/LICENSE | | | bfe119ea4fd413f5f7ca3fcd63adb0c4a073ed39daa2fe7d3e6b769e21272601 |

The two three files are byte-identical to three@0.178.0's build/ folder as published. Inputs:
scripts/vendor_graph3d/package-lock.json sha256 3dae5143eac4a784d8bf5f2c6a48b2fd6f64d85b30c0fe0b7a6b0c5a6c4dccb0,
package.json e2dd334885cd017612d6858a88d93cb8bf215c7d8b85030af2fb48e06e56f5af, entry.js
a4a895bb3ba34724dfe0e182f3d1f002fa4e38463a93fb2690db2762b4f7588a. The LICENSES/ files are copied verbatim from
each package as installed from that lockfile (QA F-068).
