import { Injectable, inject } from '@angular/core';
import { Observable, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import type { SettingsView } from './planning-values';

/** The one record behind the page: hours, planning and filament values, with its version. */
@Injectable()
export class PlanningRecord {
  private readonly api = inject(ApiClient);

  readonly resource = createResource<string, SettingsView>({
    params: () => 'planning',
    load: () => this.api.get('/api/v1/planner/settings'),
  });

  /** Only for the content of the page, which shows once the record is there. */
  view(): SettingsView {
    return this.resource.data()!;
  }

  /** What a save or a read answered. */
  accept(view: SettingsView): void {
    this.resource.change((current) => (view.version >= current.version ? view : current));
  }

  read(): Observable<SettingsView> {
    return this.api.get('/api/v1/planner/settings').pipe(tap((view) => this.accept(view)));
  }
}
