import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';

for (const file of ['index.html', 'privacy.html']) {
  test(`${file} publishes both MIIT filing links in its footer`, async () => {
    const html = await readFile(new URL(`../dist/client/${file}`, import.meta.url), 'utf8');
    const footer = html.match(/<footer\b[^>]*>([\s\S]*?)<\/footer>/i)?.[1];
    assert.ok(footer, 'Expected a footer in the built HTML');
    const filings = [...footer.matchAll(/<a\b([^>]*)>([^<]*)<\/a>/gi)]
      .filter(([, , label]) => label.includes('湘ICP备'));

    assert.deepEqual(filings.map(([, , label]) => label), [
      '湘ICP备2026051478号-1',
      'App备案：湘ICP备2026051478号-2A',
    ]);
    for (const [, attributes, label] of filings) {
      assert.match(attributes, /\shref="https:\/\/beian\.miit\.gov\.cn\/"/, label);
      assert.match(attributes, /\starget="_blank"/, label);
      assert.match(attributes, /\srel="noopener noreferrer"/, label);
    }
  });
}
