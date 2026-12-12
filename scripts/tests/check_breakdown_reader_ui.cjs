/* Exercise the shipped scale control against real SVG attributes, without a browser. */
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
assert.ok(process.argv[2], 'Pass a generated reader-report directory');
const base = path.resolve(process.argv[2]);
const html = fs.readFileSync(path.join(base, 'index.html'), 'utf8');
const attrs = text => Object.fromEntries([...text.matchAll(/([A-Za-z_:][\w:.-]*)="([^"]*)"/g)].map(m => [m[1], m[2]]));
class Element {
  constructor(attributes = {}) { this.attributes = attributes; this.children = []; this.listeners = {}; this.textContent = ''; }
  getAttribute(key) { return this.attributes[key] ?? null; }
  setAttribute(key, value) { this.attributes[key] = String(value); }
  appendChild(node) { this.children.push(node); }
  replaceChildren() { this.children = []; }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  click() { this.listeners.click(); }
}
const svgMarkup = html.match(/<svg\b[\s\S]*?<\/svg>/)[0];
const svg = new Element(attrs(svgMarkup.match(/<svg\b([^>]*)>/)[1]));
const nodes = [...svgMarkup.matchAll(/<(line|text|circle|g)\b([^>]*)>/g)].map(m => new Element(attrs(m[2])));
const select = selector => {
  const match = selector.match(/^\[([^=]+)="([^"]+)"\]$/);
  assert.ok(match, selector);
  return nodes.filter(n => n.getAttribute(match[1]) === match[2]);
};
svg.querySelector = selector => select(selector)[0];
svg.querySelectorAll = select;
const buttons = [...html.matchAll(/<button\b([^>]*)>/g)].map(m => new Element(attrs(m[1])));
assert.equal(buttons.length, 2);
const figure = {querySelector: () => svg, querySelectorAll: () => buttons};
const document = {querySelectorAll: () => [figure], createElementNS: () => new Element()};
const source = fs.readFileSync(path.join(base, 'chart-scale.js'), 'utf8');
const originalValues = select('[data-series="multiple"]').map(p => p.getAttribute('data-value'));
vm.runInNewContext(source, {document});
const origin = Number(svg.getAttribute('data-x-origin'));
const width = Number(svg.getAttribute('data-plot-width'));
const maximum = Number(svg.getAttribute('data-max'));
function verify(scale) {
  assert.equal(svg.getAttribute('data-scale'), scale);
  const x = v => origin + width * (scale === 'log' ? Math.log1p(v) / Math.log1p(maximum) : v / maximum);
  const near = (actual, expected) => assert.ok(Math.abs(Number(actual) - expected) < 1e-9);
  for (const line of select('[data-role="metric-line"]')) {
    near(line.getAttribute('x1'), origin);
    near(line.getAttribute('x2'), x(Number(line.getAttribute('data-value'))));
  }
  for (const point of select('[data-series="multiple"]')) near(point.getAttribute('cx'), x(Number(point.getAttribute('data-value'))));
  near(select('[data-role="median-baseline"]')[0].getAttribute('x1'), x(1));
  assert.equal(buttons.find(b => b.getAttribute('data-chart-scale') === scale).getAttribute('aria-pressed'), 'true');
  assert.ok(select('[data-role="axis-ticks"]')[0].children.some(n => n.textContent === '0倍'));
  assert.deepEqual(select('[data-series="multiple"]').map(p => p.getAttribute('data-value')), originalValues);
}
verify('linear');
buttons[1].click(); verify('log');
assert.ok(select('[data-role="scale-label"]')[0].textContent.includes('log(1＋倍数)'));
buttons[0].click(); verify('linear');
buttons[1].click(); verify('log');
buttons[0].click(); verify('linear');
const line = select('[data-role="metric-line"]')[0];
const point = select('[data-series="multiple"]')[0];
line.setAttribute('data-value', '0'); point.setAttribute('data-value', '0');
buttons[1].click();
assert.equal(Number(line.getAttribute('x2')), origin);
assert.equal(Number(point.getAttribute('cx')), origin);
console.log(JSON.stringify({default: 'linear', switch_roundtrip: true, zero_origin_both_scales: true, reference_line_verified: true, values_unchanged: true, zero_value_log1p_supported: true}));
