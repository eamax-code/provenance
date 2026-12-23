// Stands in for ngraph.graph and ngraph.forcelayout. three-forcegraph imports both at the top level but uses them only
// with forceEngine('ngraph'); the page runs the d3 engine (d3-force-3d). ngraph.forcelayout builds its physics with
// new Function, which the site's CSP (script-src 'self', no 'unsafe-eval') refuses, and it is 131 KB minified.
export default function ngraphNotBundled() {
  throw new Error('ngraph is not in this bundle: use forceEngine("d3")');
}
