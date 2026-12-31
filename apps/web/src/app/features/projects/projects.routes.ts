import { Routes } from '@angular/router';

/** The page at `/projects` (docs/design/D5.md). The Planner tab stays marked. */
export const projectsRoutes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    loadComponent: () => import('./projects-page').then((module) => module.ProjectsPage),
  },
];
