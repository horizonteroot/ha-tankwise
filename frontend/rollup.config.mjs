import resolve from "@rollup/plugin-node-resolve";
import terser from "@rollup/plugin-terser";
import typescript from "@rollup/plugin-typescript";
import ts from "typescript";

// Lit ships ES2021 (logical assignment and the like), which old WebViews such
// as the ones of wall tablets cannot even parse. The whole bundle, Lit
// included, is lowered to ES2019 syntax; no polyfills are added.
function downlevel() {
  return {
    name: "downlevel-es2019",
    renderChunk(code) {
      const result = ts.transpileModule(code, {
        compilerOptions: {
          target: ts.ScriptTarget.ES2019,
          module: ts.ModuleKind.ESNext,
          removeComments: true,
        },
      });
      return { code: result.outputText, map: null };
    },
  };
}

// One self-contained ES module: the card, its editor and Lit. Home
// Assistant serves it from the integration, so nothing is fetched elsewhere.
export default {
  input: "src/index.ts",
  output: {
    file: "../custom_components/tankwise_heater/frontend/tankwise-card.js",
    format: "es",
    sourcemap: false,
    inlineDynamicImports: true,
  },
  plugins: [
    resolve(),
    typescript(),
    downlevel(),
    terser({ format: { comments: false }, ecma: 2019, module: true }),
  ],
};
