# Third-party notices

## DeepSeek Harness

The Messages search wire protocol, structured result mapping, and citation-to-snippet
mapping in `src/search.js` are adapted from DeepSeek Harness:

`src/content-worker.js` also adapts hidden/active-element filtering, Turndown/GFM
conversion, and bounded table rendering from its `packages/web/tool-web/src/fetch.ts`.

- Repository: https://github.com/deepseek-ai/deepseek-harness
- Reviewed commit: `22ddee3792402c3e70ec5f86a63c3e3e895a2f60`
- Source: `packages/web/web-search-deepseek/src/provider.ts` and `types.ts`
- Package version at review: `@deepseek-ai/dsh-web-search-deepseek` 0.2.1-rc.3
- Local adaptations: a fixed official API endpoint, bounded query/result count and
  JSON response, a request deadline, sanitized errors, and a standalone Node service.

MIT License

Copyright (c) 2026 DeepSeek

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Runtime npm dependencies

Dependency versions and integrity hashes are pinned in `package-lock.json`.
Their own licenses and notices remain distributed inside `node_modules` when
the deployment runs `npm ci`. See each dependency's `LICENSE` file for its terms.
