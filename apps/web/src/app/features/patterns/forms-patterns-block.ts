import { Component, Directive, ElementRef, afterNextRender, inject, input } from '@angular/core';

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
