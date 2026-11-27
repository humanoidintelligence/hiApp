three.js r169 (https://github.com/mrdoob/three.js), MIT licence (LICENSE here), unmodified:

- `three.module.min.js`: `build/three.module.min.js`
- `addons/controls/OrbitControls.js`: `examples/jsm/controls/OrbitControls.js`

`index.html` maps the bare specifier `three` to `three.module.min.js` (an import map), which
is how `OrbitControls.js` imports it. Used only by the 3D model view (`model3d.js`).
