/* Local chart controls. No network requests, storage or dependencies. */
(() => {
  const NS = 'http://www.w3.org/2000/svg';
  for (const figure of document.querySelectorAll('[data-performance-chart]')) {
    const svg = figure.querySelector('svg.data-chart');
    if (!svg || svg.getAttribute('data-reference-available') === 'false') continue;
    const origin = Number(svg.getAttribute('data-x-origin'));
    const width = Number(svg.getAttribute('data-plot-width'));
    const maximum = Number(svg.getAttribute('data-max'));
    const bottom = Number(svg.getAttribute('viewBox').split(' ')[3]) - 60;
    const buttons = [...figure.querySelectorAll('[data-chart-scale]')];
    const axis = svg.querySelector('[data-role="axis-ticks"]');
    const baseline = svg.querySelector('[data-role="median-baseline"]');
    const baselineLabel = svg.querySelector('[data-role="median-baseline-label"]');
    const scaleLabel = svg.querySelector('[data-role="scale-label"]');
    const add = (tag, attributes, text) => {
      const node = document.createElementNS(NS, tag);
      for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
      if (text !== undefined) node.textContent = text;
      axis.appendChild(node);
    };
    function update(scale) {
      if (scale !== 'linear' && scale !== 'log') return;
      const x = value => origin + width * (scale === 'log'
        ? Math.log1p(value) / Math.log1p(maximum)
        : value / maximum);
      let ticks;
      if (scale === 'linear') {
        ticks = Array.from({length: 5}, (_, i) => maximum * i / 4);
      } else {
        ticks = [0];
        for (let value = 1; value < maximum * 0.72; value *= 2) ticks.push(value);
        ticks.push(maximum);
      }
      axis.replaceChildren();
      for (const value of ticks) {
        const position = x(value);
        add('line', {x1: position, x2: position, y1: 72, y2: bottom + 4, stroke: '#e3eaed'});
        add('text', {x: position, y: bottom + 34, 'text-anchor': 'middle', 'font-size': 11, fill: '#748c99'}, `${value}倍`);
      }
      for (const line of svg.querySelectorAll('[data-role="metric-line"]')) {
        line.setAttribute('x1', String(x(0)));
        line.setAttribute('x2', String(x(Number(line.getAttribute('data-value')))));
      }
      for (const point of svg.querySelectorAll('[data-series="multiple"]')) {
        point.setAttribute('cx', String(x(Number(point.getAttribute('data-value')))));
      }
      baseline.setAttribute('x1', String(x(1)));
      baseline.setAttribute('x2', String(x(1)));
      baselineLabel.setAttribute('x', String(x(1)));
      scaleLabel.textContent = scale === 'linear'
        ? '本视频 ÷ 中位数 · 线性刻度'
        : '本视频 ÷ 中位数 · 对数刻度 log(1＋倍数)';
      svg.setAttribute('data-scale', scale);
      for (const button of buttons) {
        button.setAttribute('aria-pressed', String(button.getAttribute('data-chart-scale') === scale));
      }
    }
    for (const button of buttons) button.addEventListener('click', () => update(button.getAttribute('data-chart-scale')));
    update('linear');
  }
})();
