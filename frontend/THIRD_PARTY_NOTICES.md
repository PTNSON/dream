# UI component sources

Tasks workspace (2026-11-06): React Flow (`@xyflow/react`, MIT) provides exploration graph interaction/controls/minimap; `@dagrejs/dagre` (MIT) provides its topology layout. G6 (`@antv/g6`, MIT) provides the asset force layout, canvas interaction and minimap. Radix Accordion and Tooltip (MIT) provide disclosure and action tooltip behavior. Dream node renderers, read models and layout styling are original; Weaver's source was consulted for workflow and presentation comparison. Canvas icons reuse Phosphor components. Package license files are distributed with the dependencies.

The Select and Toggle control composition in `src/components/ui/dashboard-controls.tsx` is adapted from [Tremor Raw](https://github.com/tremorlabs/tremor) Select/Toggle v1.0.0, licensed under Apache-2.0. The full license and upstream third-party notices are in [licenses/TREMOR-LICENSE.txt](licenses/TREMOR-LICENSE.txt).

Dream modifications (2026-11-06): compact component API, CSS Modules instead of Tailwind 4 utilities, Phosphor icons instead of Remix icons, light-only styling, persistent single selection, keyboard focus styling and reduced-motion handling. Only these controls were adapted; the complete Tremor library is not installed.

The token chart is a Dream component built using Recharts, following the stacked-chart pattern documented by [Tremor Bar Chart](https://www.tremor.so/docs/visualizations/bar-chart). Radix primitives handle dropdown portals, selection, keyboard navigation and focus; Recharts handles chart rendering, responsive layout and tooltip interaction. Dependencies retain their own package licenses.


## Tasks components

The Tasks module composes Radix Dialog/Tabs/AlertDialog/Checkbox primitives and the existing Card/control components. TanStack React Table handles tables; react-markdown/remark-gfm render saved text; react-json-view-lite renders expandable records. lossless-json is used server-side to preserve bigint IDs. These are installed dependencies with their own package licenses; the Tasks module does not copy Weaver's UI source or icon set.
