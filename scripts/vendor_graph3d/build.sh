#!/bin/zsh
# Rebuilds site/vendor/graph3d/1.79.1/graph3d.min.js and copies three 0.178.0 (owner-approved one-off bundle, 22 Dec).
# Inputs: package.json and package-lock.json here (exact pins, overrides so one three is installed), entry.js, stubs/.
# Run from this folder: npm ci --ignore-scripts && ./build.sh. Nothing is installed globally or in the repo root.
set -e
H=${0:A:h}; S=$H/../../site/vendor
cd $H
npx --yes esbuild@0.28.2 entry.js --bundle --format=esm --minify --target=es2020 --legal-comments=none \
  --external:three \
  --alias:three/examples/jsm=./node_modules/three/examples/jsm \
  --alias:float-tooltip=./stubs/float-tooltip.js \
  --alias:three/webgpu=./stubs/three-webgpu.js \
  --alias:ngraph.graph=./stubs/ngraph.js \
  --alias:ngraph.forcelayout=./stubs/ngraph.js \
  --alias:d3-scale-chromatic=./stubs/d3-scale-chromatic.js \
  '--banner:js=/* 3d-force-graph 1.79.1, three-forcegraph 1.44.5, three-render-objects 1.40.5, d3-force-3d 3.0.6 and their dependencies, with three 0.178.0 addons (UnrealBloomPass, OutputPass, CSS2DRenderer, controls); three itself is external. Licences: LICENSES/ beside this file. */' \
  --metafile=$H/meta.json --outfile=$S/graph3d/1.79.1/graph3d.min.js
mkdir -p $S/three/0.178.0
cp node_modules/three/build/three.module.min.js node_modules/three/build/three.core.min.js node_modules/three/LICENSE $S/three/0.178.0/
