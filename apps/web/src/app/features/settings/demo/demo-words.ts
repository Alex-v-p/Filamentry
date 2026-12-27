import type { Demo } from './demo-data';

/** What "Load" adds, beside the printer that is there (F23.19 and F23.23). */
export function loadText(demo: Demo): string {
  const samples = `${demo.models_total} sample models`;
  const spools = `${demo.spools_total} spools`;

  switch (demo.printer) {
    case 'recording':
      return `${samples}, ${spools} and a simulated printer, next to your own things. You can remove them in one step.`;
    case 'own':
      return `${samples} and ${spools}. Your printer stays connected. You can remove them in one step.`;
    case 'none':
      return `${samples} and ${spools}, next to your own things. You can remove them in one step.`;
  }
}
