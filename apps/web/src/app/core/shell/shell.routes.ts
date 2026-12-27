/** One lazy route file per destination; later slices fill them. */
import { inject } from '@angular/core';
import { CanActivateFn, Route, Router, Routes } from '@angular/router';

import { libraryLinks } from '../../features/library/data/library-links';

import { PhoneForm } from '../../shared/ui/surface/phone-form';

import { guardPages } from './guard-pages';
import type { PageInfo } from './page-info';

const missingPage = () => import('./missing-page').then((module) => module.MissingPage);

/** The plus in the phone's bar, left out until there is a page to add on. */
const addModelActions = libraryLinks.addModel
  ? [
      {
        icon: 'plus',
        label: 'Add model',
        link: libraryLinks.addModel,
        needsConnection: true,
      } as const,
    ]
  : [];

/**
 * A destination with its page information. While its route file is empty, the "not built yet"
 * page stands in; after that, an unknown address below it falls through to P10.8.
 */
function destination(
  path: string,
  page: PageInfo,
  load: () => Promise<Routes>,
  standIn: Route = { path: '**' },
): Route {
  return {
    path,
    data: { page },
    loadChildren: async () => {
      const routes = await load();

      return routes.length > 0
        ? guardPages(routes)
        : [{ ...standIn, data: { built: false }, loadComponent: missingPage }];
    },
  };
}

/** More is the phone's tab. From 900 px its items are in the header menu (D9, "Screens"). */
const onlyOnPhone: CanActivateFn = () =>
  inject(PhoneForm).isPhone() ? true : inject(Router).createUrlTree(['/']);

function inside(title: string, destinationName: PageInfo['destination'], up: string): PageInfo {
  return { title, kind: 'inside', destination: destinationName, up };
}

export const shellRoutes: Routes = [
  destination('models', inside('Model', 'library', '/'), () =>
    import('../../features/models/models.routes').then((module) => module.modelsRoutes),
  ),
  destination('filament', { title: 'Filament', kind: 'main', destination: 'filament' }, () =>
    import('../../features/filament/filament.routes').then((module) => module.filamentRoutes),
  ),
  destination('planner', { title: 'Planner', kind: 'main', destination: 'planner' }, () =>
    import('../../features/planner/planner.routes').then((module) => module.plannerRoutes),
  ),
  destination('projects', inside('Projects', 'planner', '/planner'), () =>
    import('../../features/projects/projects.routes').then((m) => m.projectsRoutes),
  ),
  destination('printer', { title: 'Printer', kind: 'main', destination: 'printer' }, () =>
    import('../../features/printer/printer.routes').then((module) => module.printerRoutes),
  ),
  destination(
    'alerts',
    { title: 'Alerts', kind: 'inside', up: '/', alsoUp: 'any', search: true },
    () => import('../../features/alerts/alerts.routes').then((module) => module.alertsRoutes),
  ),
  destination('activity', inside('Activity', 'more', '/more'), () =>
    import('../../features/activity/activity.routes').then((module) => module.activityRoutes),
  ),
  destination('ai', inside('AI', 'more', '/more'), () =>
    import('../../features/ai/ai.routes').then((module) => module.aiRoutes),
  ),
  destination('settings', inside('Settings', 'more', '/more'), () =>
    import('../../features/settings/settings.routes').then((module) => module.settingsRoutes),
  ),
  // The arrow goes back to the list you came from: More, or the list of settings.
  destination(
    'storage',
    { ...inside('Storage and backup', 'more', '/more'), alsoUp: ['/settings'] },
    () => import('../../features/storage/storage.routes').then((module) => module.storageRoutes),
  ),
  // ASSUMPTION(collections-page): opened directly the arrow should lead to Collections, which does
  // not exist yet, so it leads to More.
  destination(
    'archive',
    { ...inside('Archived models', 'more', '/more'), alsoUp: ['/collections'] },
    () => import('../../features/archived/archived.routes').then((module) => module.archivedRoutes),
  ),
  destination('add', inside('Add a model', 'library', '/'), () =>
    import('../../features/add/add.routes').then((module) => module.addRoutes),
  ),
  destination('imports', inside('All imports', 'library', '/add'), () =>
    import('../../features/imports/imports.routes').then((module) => module.importsRoutes),
  ),
  destination('folders', inside('Watched folders', 'library', '/add'), () =>
    import('../../features/folders/folders.routes').then((module) => module.foldersRoutes),
  ),
  {
    path: 'more',
    canActivate: [onlyOnPhone],
    data: { page: { title: 'More', kind: 'main', destination: 'more' } satisfies PageInfo },
    loadComponent: () => import('./more-page').then((module) => module.MorePage),
  },
  destination(
    '',
    {
      title: 'Library',
      kind: 'main',
      destination: 'library',
      actions: addModelActions,
    },
    () => import('../../features/library/library.routes').then((module) => module.libraryRoutes),
    { path: '', pathMatch: 'full' },
  ),
  {
    path: '**',
    data: {
      page: {
        title: 'We can’t find this page',
        hideBarTitle: true,
        kind: 'inside',
        up: '/',
      } satisfies PageInfo,
    },
    loadComponent: missingPage,
  },
];
