import { Routes } from '@angular/router';

export const foldersRoutes: Routes = [
  {
    path: '',
    pathMatch: 'full',
    loadComponent: () => import('./list/folder-list-page').then((module) => module.FolderListPage),
  },
  {
    path: 'new',
    loadComponent: () =>
      import('./pick/folder-picker-page').then((module) => module.FolderPickerPage),
  },
  {
    path: ':folderId',
    pathMatch: 'full',
    loadComponent: () => import('./folder/folder-page').then((module) => module.FolderPage),
  },
  {
    path: ':folderId/first-look',
    loadComponent: () =>
      import('./first-look/first-look-page').then((module) => module.FirstLookPage),
  },
];
