import { Routes } from '@angular/router';

/**
 * The page at `/projects` (docs/design/D5.md). The shell still has to load these routes, with the
 * Planner tab marked; until then the address is unknown and nothing links to it.
 */
export const projectsRoutes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    loadComponent: () => import('./projects-page').then((module) => module.ProjectsPage),
  },
];
