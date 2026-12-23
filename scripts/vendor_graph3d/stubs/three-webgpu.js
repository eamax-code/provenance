// three-render-objects 1.40.5 imports WebGPURenderer from 'three/webgpu' at the top level but builds it only when
// asked (useWebGPU, never set here). The page draws with WebGL, so this stands in for the 1.5 MB WebGPU build.
export const WebGPURenderer = undefined;
