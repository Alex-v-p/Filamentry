/** Sample data is available separately from the shortcuts on an empty Library. */
import { Component, computed, inject } from '@angular/core';

import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { DemoData } from '../../settings/demo/demo-data';
import { loadText } from '../../settings/demo/demo-words';
import { openLoadDemo } from '../../settings/demo/load-dialog';

@Component({
  selector: 'app-first-use',
  imports: [Button],
  host: { class: 'col g8 pb-6' },
  template: `
    @if (viewport.isPhone()) {
      <h2 class="t2">No models yet</h2>
    } @else {
      <h1 class="t2" data-page-title>No models yet</h1>
    }

    @if (demoText(); as text) {
      <p class="s m">{{ text }}</p>

      @if (isOffline()) {
        <p class="s m" id="sample-offline">Sample data needs a connection.</p>
      }

      <button
        appButton
        class="min-h-11 self-start"
        [unavailable]="isOffline()"
        reasonId="sample-offline"
        (click)="loadDemo()"
      >
        {{ demo.isBusy() ? 'Show progress' : 'Try sample data' }}
      </button>
    }
  `,
})
export class FirstUse {
  protected readonly viewport = inject(Viewport);

  protected readonly isOffline = inject(Connection).isOffline;

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  protected readonly demo = inject(DemoData);

  protected readonly demoText = computed(() => {
    const demo = this.demo.demo();

    return demo && demo.state !== 'loaded' ? loadText(demo) : null;
  });

  constructor() {
    void this.demo.read().then((demo) => {
      if (demo?.state === 'loading') {
        this.loadDemo();
      }
    });
  }

  protected loadDemo(): void {
    void openLoadDemo(this.surfaces, this.toasts, this.demo);
  }
}
