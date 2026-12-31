import { Routes } from '@angular/router';

import { BUILT_PAGES } from '../../core/shell/built-pages';
import { suggestedTagsRoute } from '../ai/ai.routes';

const libraryPage = () => import('./page/library-page').then((module) => module.LibraryPage);

/** One page component for every list of models; `place` says which list it is. */
export const libraryRoutes: Routes = [
  ...(BUILT_PAGES.suggestedTags ? [suggestedTagsRoute] : []),
  { path: '', pathMatch: 'full', data: { place: 'all' }, loadComponent: libraryPage },
  { path: 'favourites', data: { place: 'favourites' }, loadComponent: libraryPage },
  { path: 'recent', data: { place: 'recent' }, loadComponent: libraryPage },
  { path: 'collections/:id', data: { place: 'collection' }, loadComponent: libraryPage },
  { path: 'searches/:id', data: { place: 'search' }, loadComponent: libraryPage },
  {
    path: 'collections',
    loadComponent: () =>
      import('./collections/collections-page').then((module) => module.CollectionsPage),
  },
  {
    path: 'tags',
    loadComponent: () => import('./tags/tags-page').then((module) => module.TagsPage),
  },
];
