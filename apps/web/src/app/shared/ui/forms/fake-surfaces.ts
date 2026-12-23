import {
  ApplicationRef,
  ComponentRef,
  EnvironmentInjector,
  Injectable,
  Injector,
  Type,
  createComponent,
  inject,
  signal,
} from '@angular/core';

import { SurfaceOpener, SurfaceOptions, SurfaceRef } from '../surface/surface-types';
import { FORM_SURFACE_DATA } from './pickers/form-surfaces';

/** For specs only: shows the content in the page and gives the focus back, without a frame. */
@Injectable({ providedIn: 'root' })
export class FakeSurfaces implements SurfaceOpener {
  private readonly application = inject(ApplicationRef);

  private readonly environmentInjector = inject(EnvironmentInjector);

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
    const content: ComponentRef<Content> = createComponent(component, {
      environmentInjector: this.environmentInjector,
      elementInjector: Injector.create({
        providers: [{ provide: FORM_SURFACE_DATA, useValue: options.data }],
      }),
      hostElement: element,
    });
    const saving = signal(false);
    let settle: (result: Result | undefined) => void = () => undefined;

    const ref: SurfaceRef<Result> = {
      closed: new Promise((resolve) => (settle = resolve)),
      isPhone: signal(false),
      saving,
      setSaving: (isSaving) => saving.set(isSaving),
      close: (result) => {
        if (this.current?.ref !== ref) {
          return;
        }

        this.current = null;
        content.destroy();
        element.remove();
        options.origin?.focus();
        settle(result);
      },
    };

    this.current = { element, options, ref };
    this.application.attachView(content.hostView);

    return ref;
  }
}
