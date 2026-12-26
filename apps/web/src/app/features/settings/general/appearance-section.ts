import { Component, inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { ThemeChoice, ThemeService } from '../../../core/preferences/theme';
import { SegmentedField } from '../../../shared/ui/forms';
import { SectionTitle } from '../section-title';
import { SettingRow } from '../setting-row';

/** The theme of this device, and what is fixed at installation. */
@Component({
  selector: 'app-appearance-section',
  imports: [SectionTitle, SegmentedField, SettingRow],
  host: { class: 'col g8' },
  template: `
    <h2 class="t2" appSectionTitle="appearance">Appearance</h2>

    <app-setting-row title="Theme" text="Only for this device." stacks>
      <app-segmented-field
        label="Theme"
        hideLabel
        [choices]="choices"
        [value]="theme.choice()"
        (valueChange)="choose($event)"
      />
    </app-setting-row>

    <app-setting-row
      title="Time zone"
      text="For plans, days and times. Set at installation."
      stacks
    >
      <span class="b">{{ system.data()?.timezone ?? 'Unknown' }}</span>
    </app-setting-row>

    <app-setting-row title="Units" text="The same everywhere." stacks>
      <span class="b">Grams, millimetres, °C</span>
    </app-setting-row>
  `,
})
export class AppearanceSection {
  private readonly api = inject(ApiClient);

  protected readonly theme = inject(ThemeService);

  protected readonly choices: { value: ThemeChoice; text: string }[] = [
    { value: 'system', text: 'Same as device' },
    { value: 'light', text: 'Light' },
    { value: 'dark', text: 'Dark' },
  ];

  protected readonly system = createResource({
    params: () => 'settings-system',
    load: () => this.api.get('/api/v1/system/info'),
  });

  protected choose(choice: ThemeChoice | null): void {
    if (choice) {
      this.theme.choose(choice);
    }
  }
}
