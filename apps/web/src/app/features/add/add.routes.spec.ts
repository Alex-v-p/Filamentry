import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { addRoutes } from './add.routes';

@Component({ selector: 'app-empty', template: '' })
class Empty {}

describe('the addresses of adding', () => {
  it('opens Save a link, and not an import called "link"', async () => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter(addRoutes.map((route) => ({ ...route, loadComponent: async () => Empty }))),
      ],
    });

    const router = TestBed.inject(Router);

    await router.navigateByUrl('/link');
    expect(router.routerState.snapshot.root.firstChild!.routeConfig!.path).toBe('link');

    await router.navigateByUrl('/one');
    expect(router.routerState.snapshot.root.firstChild!.routeConfig!.path).toBe(':importId');
  });
});
