// Runs before the first paint, so a dark page never flashes light. The app's ThemeService takes
// over afterwards. A file of its own, because the content policy allows no inline scripts.
(function () {
  var choice = null;

  try {
    choice = JSON.parse(localStorage.getItem('filamentry.theme'));
  } catch (error) {
    // No storage or an old value: follow the device.
  }

  var systemIsDark = matchMedia('(prefers-color-scheme: dark)').matches;
  var isDark = choice === 'dark' || (choice !== 'light' && systemIsDark);

  document.documentElement.setAttribute('data-theme', isDark ? 'dark' : 'light');
})();
