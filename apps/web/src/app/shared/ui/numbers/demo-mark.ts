import { Component, computed, inject, input } from '@angular/core';

import { DemoState } from '../../../core/demo/demo-state';
import { Status } from '../feedback/status';

/**
 * The word "Demo" on a sample item that stands beside the owner's own (D0, "Demo mark"). Put it
 * right after the name, and pass what the server says about the item: whether the marks show at all
 * is decided here. It is text, not a button, and has no tooltip.
 */
@Component({
  selector: 'app-demo-mark',
  imports: [Status],
  host: { class: 'inline-flex', '[class.hidden]': '!isShown()' },
  template: `
    @if (isShown()) {
      <app-status pill kind="warn" icon="info" words="Demo" />
    }
  `,
})
export class DemoMark {
  /** Whether this item is demo. */
  readonly demo = input.required<boolean>();

  private readonly demoState = inject(DemoState);

  protected readonly isShown = computed(() => this.demo() && this.demoState.showsMarks());
}
