import { NgComponentOutlet } from '@angular/common';
import {
  Component,
  DOCUMENT,
  ElementRef,
  Injector,
  Type,
  afterNextRender,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';

import { OpenSurface, SurfaceOpener, SurfaceOptions, SurfaceRef } from '../../shared/ui/surface';

export interface Preview {
  component: Type<unknown>;
  options: SurfaceOptions<unknown>;
}

/** Catches what would open, so that the same call can be shown standing in the page. */
export function previewOf(open: (surfaces: SurfaceOpener) => unknown): Preview {
  let preview: Preview | null = null;

  const opener = {
    open: (component: Type<unknown>, options: SurfaceOptions<unknown>) => {
      preview = { component, options };

      return {} as SurfaceRef<unknown>;
    },
  };

  open(opener as unknown as SurfaceOpener);

  return preview!;
}

/** Shows a surface in place, without a veil, focus or closing. */
@Component({
  selector: 'app-surface-preview',
  imports: [NgComponentOutlet],
  template: `
    <ng-container *ngComponentOutlet="preview().component; injector: surfaceInjector()" />
  `,
  host: { class: 'block' },
})
export class SurfacePreview {
  readonly preview = input.required<Preview>();

  readonly phone = input(false);

  /** A button to press first, for a state that only exists after a click. */
  readonly press = input<string | null>(null);

  protected readonly surfaceInjector = computed(() => {
    const surface = new OpenSurface(this.preview().options, signal(this.phone()), () =>
      Promise.resolve(),
    );

    return Injector.create({
      parent: this.injector,
      providers: [{ provide: OpenSurface, useValue: surface }],
    });
  });

  private readonly injector = inject(Injector);

  constructor() {
    const element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
    const document = inject(DOCUMENT);

    afterNextRender(() => {
      const selector = this.press();

      if (!selector) {
        return;
      }

      element.querySelector<HTMLElement>(selector)?.click();

      // The state moves the focus, and with it the page.
      setTimeout(() => {
        (document.activeElement as HTMLElement | null)?.blur();
        document.defaultView?.scrollTo(0, 0);
      }, 100);
    });
  }
}
