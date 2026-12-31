import { Injectable, inject } from '@angular/core';

import { PreferenceStore } from '../preferences/preference-store';

/** "Use single-key shortcuts", saved in this browser. */
@Injectable({ providedIn: 'root' })
export class ShortcutsSetting {
  private readonly preference = inject(PreferenceStore).preference<boolean>(
    'single-key-shortcuts',
    true,
    (value): value is boolean => typeof value === 'boolean',
  );

  readonly enabled = this.preference.value;

  set(enabled: boolean): void {
    this.preference.set(enabled);
  }
}
