// Runs before the first paint, so the page never flashes the wrong colours.
(() => {
  const saved = localStorage.getItem('theme');
  const light = saved ? saved === 'light' : matchMedia('(prefers-color-scheme: light)').matches;
  document.documentElement.className = light ? 'light' : 'dark';
})();
