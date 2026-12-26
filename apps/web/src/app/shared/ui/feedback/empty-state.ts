import { Component, input } from '@angular/core';

/** A list with nothing in it, or nothing that matches. The way on is projected. */
@Component({
  selector: 'app-empty-state',
  host: { class: 'col g12 items-start' },
  template: `
    <p class="b">{{ heading() }}</p>

    <p class="s m">{{ text() }}</p>

    <ng-content />
  `,
})
export class EmptyState {
  readonly heading = input.required<string>();

  readonly text = input.required<string>();
}
