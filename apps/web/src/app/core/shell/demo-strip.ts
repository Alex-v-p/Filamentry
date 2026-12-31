import { Component, computed, inject } from '@angular/core';

import { DemoState, DemoStrip as DemoStripKind } from '../demo/demo-state';

/** The words of board P15.10. */
export const DEMO_STRIP_TEXTS: Readonly<Record<DemoStripKind, string>> = {
  demo: 'Demo data. The printer shown is a simulation.',
  'demo-marked': 'Items marked Demo are samples. The printer shown is a simulation.',
  'own-printer': 'Sample models and spools are loaded. The printer is real.',
  off: 'Sample models and spools are loaded. No printer is connected.',
};

/** Says which data is made up. It can't be closed. */
@Component({
  selector: 'app-demo-strip',
  template: `
    @if (text(); as words) {
      <p class="demo">{{ words }}</p>
    }
  `,
  host: { class: 'block' },
})
export class DemoStrip {
  private readonly demo = inject(DemoState);

  protected readonly text = computed(() => {
    const strip = this.demo.strip();

    return strip === null ? null : DEMO_STRIP_TEXTS[strip];
  });

  constructor() {
    this.demo.watch();
  }
}
