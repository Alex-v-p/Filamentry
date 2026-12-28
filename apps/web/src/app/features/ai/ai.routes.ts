import { inject } from '@angular/core';
import { Router, type Route, type Routes } from '@angular/router';

/** Mounted by the Library and Settings route tables. Answers use the current page's address. */
export const suggestedTagsRoute: Route = {
  path: 'library/suggested-tags',
  loadComponent: () =>
    import('./tags/suggested-tags-page').then((module) => module.SuggestedTagsPage),
};

export const aiSettingsRoute: Route = {
  path: 'ai',
  loadComponent: () =>
    import('./settings/ai-settings-page').then((module) => module.AiSettingsPage),
};

export const aiRoutes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: '/settings/ai' },
  { path: 'settings', redirectTo: '/settings/ai' },
  {
    path: 'runs/:id',
    redirectTo: ({ params }) =>
      inject(Router).createUrlTree(['/settings/ai'], { queryParams: { run: params['id'] } }),
  },
];
