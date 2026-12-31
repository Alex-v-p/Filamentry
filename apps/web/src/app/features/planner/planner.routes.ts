import { Routes } from '@angular/router';

import type { PageInfo } from '../../core/shell/page-info';

/** A page below the planner: it has a back arrow and keeps the Planner tab marked. */
function below(title: string): { page: PageInfo } {
  return { page: { title, kind: 'inside', destination: 'planner', up: '/planner' } };
}

/** Every address of docs/design/D5.md. Each page file belongs to the slice that builds it. */
export const plannerRoutes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    loadComponent: () => import('./page/planner-page').then((module) => module.PlannerPage),
  },
  {
    path: 'risk',
    data: below('Before a risky plate'),
    loadComponent: () => import('./risk/risk-page').then((module) => module.RiskPage),
  },
  {
    path: 'add',
    data: below('Add models'),
    loadComponent: () =>
      import('./add-models/add-models-page').then((module) => module.AddModelsPage),
  },
  {
    path: 'edit',
    data: below('What to print'),
    loadComponent: () => import('./edit/edit-page').then((module) => module.EditPage),
  },
  {
    path: 'rules',
    data: below('Hours and rules'),
    loadComponent: () => import('./rules/rules-page').then((module) => module.RulesPage),
  },
  {
    path: 'fit',
    data: below('Fit check'),
    loadComponent: () => import('./fit/fit-page').then((module) => module.FitPage),
  },
  {
    path: 'nights',
    data: below('Nights'),
    loadComponent: () => import('./nights/nights-page').then((module) => module.NightsPage),
  },
  {
    path: 'proposal/:id',
    data: below('Proposed plan'),
    loadComponent: () => import('./proposal/proposal-page').then((module) => module.ProposalPage),
  },
  {
    path: 'history',
    data: below('Earlier versions'),
    loadComponent: () => import('./versions/versions-page').then((module) => module.VersionsPage),
  },
  {
    path: 'history/:version',
    data: below('Earlier versions'),
    loadComponent: () => import('./versions/versions-page').then((module) => module.VersionsPage),
  },
  {
    path: 'start-now',
    data: below('What can I start now?'),
    loadComponent: () => import('./start-now/start-now-page').then((module) => module.StartNowPage),
  },
  {
    path: 'plates',
    data: below('Plates'),
    loadComponent: () => import('./plates/plates-page').then((module) => module.PlatesPage),
  },
];
