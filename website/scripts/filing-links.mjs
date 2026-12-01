import filing from '../content/filing.json' with { type: 'json' };

export const escapeHtml = (text) => String(text).replace(/[&<>"']/g, (char) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]
));

export function renderFilingLinks() {
  const links = filing.labels.map((label) =>
    `<a href="${escapeHtml(filing.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`);
  return `<div class="filing-links">${links.join('')}</div>`;
}
