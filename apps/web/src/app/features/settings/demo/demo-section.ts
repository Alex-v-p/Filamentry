import { Component, computed, inject } from '@angular/core';
import { Router } from '@angular/router';

import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { SectionTitle } from '../section-title';
import { SettingRow } from '../setting-row';
import { DemoData } from './demo-data';
import { loadText } from './demo-words';
import { openLoadDemo } from './load-dialog';
import { openRemoveDemo } from './removal-dialog';

/** Loading and removing the demo data (F22, F23.19 and F23.23). */
@Component({
  selector: 'app-demo-section',
  imports: [Button, SectionTitle, SettingRow],
  host: { class: 'col g8' },
  template: `
    <h2 class="t2" appSectionTitle="demo">Demo data</h2>

    @if (data.isBusy()) {
      <app-setting-row title="The demo data is loading" text="You can go on with something else.">
        <button appButton (click)="load()">Show progress</button>
      </app-setting-row>
    } @else if (isLoaded()) {
      <app-setting-row
        title="Remove the demo data"
        text="Takes away the sample models, spools and prints. Things you added yourself stay."
      >
        <button appButton [unavailable]="connection.isOffline()" (click)="remove()">Remove</button>
      </app-setting-row>
    } @else if (data.demo(); as demo) {
      <app-setting-row title="Load the demo data" [text]="loadText(demo)">
        <button appButton [unavailable]="connection.isOffline()" (click)="load()">Load</button>
      </app-setting-row>
    }
  `,
})
export class DemoSection {
  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly router = inject(Router);

  protected readonly data = inject(DemoData);

  protected readonly connection = inject(Connection);

  protected readonly loadText = loadText;

  protected readonly isLoaded = computed(() => this.data.demo()?.state === 'loaded');

  constructor() {
    void this.data.read();
  }

  protected load(): void {
    void openLoadDemo(this.surfaces, this.toasts, this.data);
  }

  protected remove(): void {
    openRemoveDemo({
      surfaces: this.surfaces,
      toasts: this.toasts,
      data: this.data,
      router: this.router,
    });
  }
}
