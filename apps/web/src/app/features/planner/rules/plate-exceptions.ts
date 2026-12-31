import { Injectable, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';

type EditView = components['schemas']['EditView'];

/** A plate of an open project, with what is stored about printing it at night. */
export interface ExceptionPlate {
  plate_id: string;
  project_id: string | null;
  name: string | null;
  duration_s: number | null;
}

interface StoredPlate extends ExceptionPlate {
  isAlways: boolean;
}

/**
 * The exceptions that are stored on the plates, with what the draft says. The rules page provides
 * it, so that the form starts from them.
 */
@Injectable()
export class PlateExceptions {
  private readonly api = inject(ApiClient);

  readonly resource = createResource<string, EditView>({
    params: () => 'edit',
    load: () => this.api.get('/api/v1/planner/edit'),
  });

  /** Null until this page has stored exceptions itself. */
  private readonly storedIds = signal<readonly string[] | null>(null);

  readonly plates = computed<StoredPlate[]>(() =>
    (this.resource.data()?.projects ?? []).flatMap((project) =>
      project.plates.map((plate) => ({
        plate_id: plate.plate_id,
        project_id: project.project_id,
        name: plate.name,
        duration_s: plate.duration_s,
        isAlways: plate.overnight === 'always',
      })),
    ),
  );

  /** Sorted, so that the form can tell whether anything changed. */
  readonly savedIds = computed<readonly string[]>(
    () =>
      this.storedIds() ??
      [
        ...new Set(
          this.plates()
            .filter((plate) => plate.isAlways)
            .map((plate) => plate.plate_id),
        ),
      ].sort(),
  );

  stored(plateIds: readonly string[]): void {
    this.storedIds.set([...plateIds].sort());
  }
}
