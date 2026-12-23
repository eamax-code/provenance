// A no-op stand-in for float-tooltip, which three-render-objects 1.40.5 imports unconditionally (new Tooltip(el), then
// .content(x) on hover). The page draws its own names (CSS2D) and panel, so the tooltip, and with it preact and
// dompurify, stay out of the bundle.
export default function Tooltip() {
  const t = { content: () => t };
  return t;
}
