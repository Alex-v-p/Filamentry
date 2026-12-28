import type { Route, Routes } from '@angular/router';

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

// The old destination has no page of its own. Its menu entry moves with AI settings.
export const aiRoutes: Routes = [];
