import { Routes } from '@angular/router';

const placeholder = () => import('./model-placeholder').then((module) => module.ModelPlaceholder);

/** Until the model page is built, every address of a model shows its name. */
export const modelsRoutes: Routes = [
  {
    path: ':id',
    children: [
      { path: '', loadComponent: placeholder },
      { path: '**', loadComponent: placeholder },
    ],
  },
];
