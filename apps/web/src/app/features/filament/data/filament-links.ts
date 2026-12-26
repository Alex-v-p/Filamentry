/**
 * Every link of the Filament pages, in one place, and so the one place that knows which pages
 * exist. A target that can't be offered yet is null: its button is then left out. A page of
 * another destination that isn't built yet says so itself.
 */
import type { SlotAddress } from './filament-types';

/** A link with a query: `[routerLink]="link.path" [queryParams]="link.query"`. */
export interface FilamentLink {
  path: string;

  query: Record<string, string>;
}

export const filamentLinks = {
  filament: '/filament',

  addSpool: '/filament/add',

  /** Without a spool the server suggests one. */
  weigh: (spoolId?: string): FilamentLink => ({
    path: '/filament/weigh',
    query: spoolId ? { spool: spoolId } : {},
  }),

  slot: (slot: SlotAddress): string => `/filament/slots/${slot}`,

  spool: (spoolId: string): string => `/filament/spools/${spoolId}`,

  editSpool: (spoolId: string, field?: 'price'): FilamentLink => ({
    path: `/filament/spools/${spoolId}/edit`,
    query: field ? { field } : {},
  }),

  /** Without spools the labels page chooses those that were never printed. */
  labels: (spoolIds: readonly string[] = []): FilamentLink => ({
    path: '/filament/labels',
    query: spoolIds.length ? { spools: spoolIds.join(',') } : {},
  }),

  // --- Out of Filament ---

  confirmPrints: '/printer/confirm',

  confirmPrint: (printId: string): string => `/printer/confirm/${printId}`,

  activity: '/activity',

  systemHealth: '/storage',

  /** "Make a new plan" and "Open the plan" come with the planner (D5). */
  newPlan: null as string | null,

  openPlan: null as string | null,
};
