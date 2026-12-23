import { NgComponentOutlet } from '@angular/common';
import {
  Component,
  Directive,
  ElementRef,
  Injector,
  Type,
  afterNextRender,
  booleanAttribute,
  computed,
  inject,
  input,
} from '@angular/core';

import { FORM_SURFACE_DATA } from '../../shared/ui/forms';

/** One numbered block of a board: its title, its rule and the piece itself. */
@Component({
  selector: 'app-patterns-block',
  host: { class: 'flex min-w-0 flex-col gap-3' },
  template: `
    <div>
      <h2 class="t3">{{ title() }}</h2>
      <p class="s m">{{ rule() }}</p>
    </div>

    <div class="min-w-0">
      <ng-content />
    </div>
  `,
})
export class PatternsBlock {
  readonly title = input.required<string>();

  readonly rule = input('');
}

/** Shows the content of a surface in the page, in the frame that the surface gives it. */
@Component({
  selector: 'app-patterns-surface',
  imports: [NgComponentOutlet],
  host: { class: 'block max-w-full' },
  template: `
    <div [class]="frameClass()" [style.width.px]="bare() ? null : width()">
      <ng-container [ngComponentOutlet]="content()" [ngComponentOutletInjector]="injector()" />
    </div>
  `,
})
export class PatternsSurface {
  readonly content = input.required<Type<unknown>>();

  readonly data = input.required<unknown>();

  readonly width = input(320);

  /** Lists have less space around their rows than popovers. */
  readonly isList = input(false, { transform: booleanAttribute });

  /** Without a frame, where the page draws the dialog itself. */
  readonly bare = input(false, { transform: booleanAttribute });

  protected readonly frameClass = computed(() => {
    if (this.bare()) {
      return '';
    }

    return this.isList() ? 'pop max-w-full p-1.5' : 'pop max-w-full';
  });

  private readonly parent = inject(Injector);

  protected readonly injector = computed(() =>
    Injector.create({
      parent: this.parent,
      providers: [{ provide: FORM_SURFACE_DATA, useValue: this.data() }],
    }),
  );
}

/** Types these texts into the inputs of a field and leaves it, to show the mistakes it finds. */
@Directive({ selector: '[appPatternsTyped]' })
export class PatternsTyped {
  readonly texts = input.required<readonly string[]>({ alias: 'appPatternsTyped' });

  constructor() {
    const element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

    afterNextRender(() => {
      const inputs = [...element.querySelectorAll('input')];

      this.texts().forEach((text, index) => {
        inputs[index].value = text;
        inputs[index].dispatchEvent(new Event('input', { bubbles: true }));
      });

      const last = inputs.at(-1)!;

      last.dispatchEvent(new FocusEvent('blur'));
      last.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
    });
  }
}
