// Inspect the minified artifact, not source text: Lightning CSS can silently
// discard the standard declaration when a hand-written WebKit alias follows it.
import assert from 'node:assert/strict';
import { readdir, readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import postcss from 'postcss';

const assets = resolve(fileURLToPath(new URL('../dist/', import.meta.url)), 'assets');
const files = (await readdir(assets)).filter(name => name.endsWith('.css'));
assert.ok(files.length, 'No built CSS found; run the production build first.');
const problems = [];
let glassRules = 0;
for (const file of files) {
  const css = postcss.parse(await readFile(resolve(assets, file), 'utf8'), { from:file });
  css.walkRules(rule => {
    const declarations = rule.nodes.filter(node => node.type === 'decl');
    const prefixed = declarations.filter(node => node.prop === '-webkit-backdrop-filter');
    const standard = declarations.filter(node => node.prop === 'backdrop-filter');
    // Both capability paths must render the same material, including `none`
    // overrides that remove an inner layer in older WebKit implementations.
    for (const declaration of prefixed) {
      if (!standard.some(node => node.value === declaration.value && node.important === declaration.important)) {
        problems.push(`${file}: ${rule.selector} has a WebKit-only backdrop filter`);
      }
    }
    for (const declaration of standard.filter(node => node.value !== 'none')) {
      glassRules += 1;
      if (!prefixed.some(node => node.value === declaration.value && node.important === declaration.important)) {
        problems.push(`${file}: ${rule.selector} lost its WebKit backdrop fallback`);
      }
    }
  });
}
assert.ok(glassRules, 'Production CSS contains no standard glass filters.');
assert.equal(problems.length, 0, `Production glass compatibility failed:\n${problems.join('\n')}`);
console.log(`Production glass CSS passed: ${files.length} stylesheets, ${glassRules} standard glass rules with matching WebKit fallbacks.`);
