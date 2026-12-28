import { Component, computed, inject } from '@angular/core';
import { map, tap, throwError } from 'rxjs';

import { AiState, available } from '../../../core/ai/ai-state';
import { ApiClient } from '../../../core/api/api-client';
import { BUILT_PAGES } from '../../../core/shell/built-pages';
import { Connection } from '../../../core/shell/connection';
import { SwitchField, createImmediateSave } from '../../../shared/ui/forms';

@Component({
  selector: 'app-meaning-switch',
  imports: [SwitchField],
  template: `
    @if (shown()) {
      <app-switch-field
        label="Search by meaning"
        [checked]="save.state()"
        [saveStatus]="save.status()"
        [saveProblem]="save.problem()"
        [unavailable]="testFailed() ? 'The search by meaning test didn’t pass.' : null"
        (checkedChange)="save.set($event)"
      />
    }
  `,
})
export class MeaningSwitch {
  private readonly ai = inject(AiState);

  private readonly api = inject(ApiClient);

  private readonly connection = inject(Connection);

  private readonly settings = this.ai.settings;

  protected readonly testFailed = computed(
    () =>
      this.settings.data()?.parts.find((part) => part.part === 'meaning')?.blocked_by ===
      'test_failed',
  );

  protected readonly shown = computed(() => {
    const settings = this.settings.data();

    if (!BUILT_PAGES.searchByMeaning || !settings || this.connection.isOffline()) {
      return false;
    }

    // The control remains reachable when only its own switch is off.
    const parts = settings.parts.map((part) =>
      part.part === 'meaning'
        ? {
            ...part,
            is_on: true,
            blocked_by: part.blocked_by === 'test_failed' ? null : part.blocked_by,
          }
        : part,
    );

    return available({ ...settings, parts }, 'meaning');
  });

  protected readonly save = createImmediateSave({
    id: 'ai-search-by-meaning',
    name: 'Search by meaning',
    current: () => this.settings.data()?.meaning_on ?? false,
    version: () => this.settings.data()?.version ?? null,
    send: (isOn, idempotencyKey) => {
      const current = this.settings.data();

      if (!current) {
        return throwError(() => new Error('AI settings aren’t available.'));
      }

      const { node, parts, has_sample_ai, ...settings } = current;
      const store = this.settings.setter();

      return this.api
        .put('/api/v1/ai/settings', { body: { ...settings, meaning_on: isOn }, idempotencyKey })
        .pipe(tap((saved) => store(saved.settings)));
    },
    readNewest: () => {
      const store = this.settings.setter();

      return this.api.get('/api/v1/ai/settings').pipe(
        tap(store),
        map((settings) => settings.meaning_on),
      );
    },
  });
}
