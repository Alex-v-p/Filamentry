import {
  ApplicationRef,
  EnvironmentInjector,
  Injectable,
  Injector,
  Type,
  createComponent,
  inject,
  signal,
} from '@angular/core';

import { OpenSurface, SurfaceOpener, SurfaceOptions, SurfaceRef } from '../surface';

/** For specs only: shows the content in the page, without an overlay, a veil or the history. */
@Injectable({ providedIn: 'root' })
export class FakeSurfaces implements SurfaceOpener {
  private readonly application = inject(ApplicationRef);

  private readonly environmentInjector = inject(EnvironmentInjector);

  /** Set to true before opening to get the phone forms, such as a sheet. */
  readonly isPhone = signal(false);

  /** The surface that is open now. */
  current: {
    element: HTMLElement;
    options: SurfaceOptions<unknown>;
    ref: SurfaceRef<unknown>;
  } | null = null;

  open<Content, Data = undefined, Result = void>(
    component: Type<Content>,
    options: SurfaceOptions<Data>,
  ): SurfaceRef<Result> {
    const element = document.body.appendChild(document.createElement('div'));

    const surface = new OpenSurface<Data, Result>(options, this.isPhone, () => {
      this.current = null;
      content.destroy();
      element.remove();
      options.origin?.focus();

      return Promise.resolve();
    });
    const content = createComponent(component, {
      environmentInjector: this.environmentInjector,
      elementInjector: Injector.create({
        providers: [{ provide: OpenSurface, useValue: surface }],
      }),
      hostElement: element,
    });

    this.current = { element, options, ref: surface as SurfaceRef<unknown> };
    this.application.attachView(content.hostView);
    content.changeDetectorRef.detectChanges();
    element.querySelector<HTMLElement>('[data-surface-focus]')?.focus();

    return surface;
  }
}
