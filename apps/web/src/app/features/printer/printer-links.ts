/**
 * Every link of the Printer pages, in one place (docs/design/D6.md, "Screens"). A target that can't
 * be offered yet is null: its button is then left out ("Left out by build for now").
 */
export const printerLinks = {
  printer: '/printer',

  confirm: '/printer/confirm',

  confirmPrint: (printId: string): string => `/printer/confirm/${printId}`,

  log: '/printer/log',

  prints: '/printer/prints',

  print: (printId: string): string => `/printer/prints/${printId}`,

  printModel: (printId: string): string => `/printer/prints/${printId}/model`,

  changePrint: (printId: string): string => `/printer/prints/${printId}/change`,

  connection: '/printer/connection',

  // --- Out of the Printer pages ---

  model: (modelId: string): string => `/models/${modelId}`,

  filament: '/filament',

  spool: (spoolId: string): string => `/filament/spools/${spoolId}`,

  slot: (slot: number | 'holder'): string => `/filament/slots/${slot}`,

  alerts: '/alerts',

  activity: '/activity',

  /** "Look at it" and "Look at the pictures". */
  lookAtIt: (alertId: string): string => `/alerts/${alertId}`,

  /** "Turn it on". */
  detection: '/alerts/detection',

  // D8, D2 and D3 bring these pages.

  printerSettings: null as string | null,

  aiSettings: null as string | null,

  addModel: null as string | null,

  printAgain: null as string | null,
};
