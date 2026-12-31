import type { PlateView } from './page-types';

/** Every address of the planner (docs/design/D5.md), so that no page writes one by hand. */
export const plannerLinks = {
  plan: '/planner',

  risk: '/planner/risk',

  addModels: '/planner/add',

  whatToPrint: '/planner/edit',

  rules: '/planner/rules',

  // The same record as the rules page (D5, "Rules"); it is the one that exists today.
  hoursSettings: '/settings/planning',

  fitCheck: '/planner/fit',

  nights: '/planner/nights',

  proposal: (proposalId: string): string => `/planner/proposal/${proposalId}`,

  versions: '/planner/history',

  version: (version: string): string => `/planner/history/${version}`,

  startNow: '/planner/start-now',

  plates: '/planner/plates',

  projects: '/projects',

  model: (modelId: string): string => `/models/${modelId}`,
} as const;

export interface PlateLink {
  path: string;
  query: Record<string, string>;
}

/** "Add a sliced file" for this plate. Without its model (the plate is gone) the page asks. */
export function addFileFor(plate: Pick<PlateView, 'plate_id' | 'model_id'>): PlateLink {
  return {
    path: '/add',
    query: plate.model_id ? { plate: plate.plate_id, model: plate.model_id } : {},
  };
}
