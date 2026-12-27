/** The 3D view of the revision that is shown. The view itself knows nothing of models. */
import { Component, computed, inject } from '@angular/core';

import { ModelStore } from '../data/model-store';
import { ModelView } from '../viewer/model-view';
import type { ModelViewSource, ViewAction } from '../viewer/view-source';
import { ModelActions } from './model-actions';

/** Lower without a file (D2, "Layout"). */
const HEIGHT_WITH_SHAPE_PX = 640;

const HEIGHT_WITHOUT_SHAPE_PX = 360;

@Component({
  selector: 'app-model-viewer',
  imports: [ModelView],
  template: `
    @if (source(); as source) {
      <app-model-view
        [source]="source"
        [factor]="factor()"
        [height]="height()"
        [actions]="offered"
        (asked)="download()"
      >
        <div emptyView class="col g8 items-center">
          <p class="b">No shape yet</p>
        </div>
      </app-model-view>
    }
  `,
})
export class ModelViewer {
  private readonly store = inject(ModelStore);

  private readonly actions = inject(ModelActions);

  protected readonly offered: readonly ViewAction[] = ['download'];

  protected readonly source = computed<ModelViewSource | null>(() => {
    const data = this.store.data();

    if (!data) {
      return null;
    }

    const revision = this.store.shownRevision();
    const storedFileId = revision?.view_stored_file_id ?? null;
    const file = this.store.detail.data()?.files.find((one) => one.id === revision?.view_file_id);
    const title = revision ? `${data.model.name}, revision ${revision.label}` : data.model.name;

    return {
      title,
      fileId: storedFileId ?? '',
      fileName: file?.display_name ?? data.model.name,
      standing: storedFileId ? { kind: 'readable' } : { kind: 'no_shape' },
      pictureUrl: storedFileId ? `/api/v1/library/files/${storedFileId}/thumbnail` : null,
      full: null,
      holeCount: null,
      isUnitAssumed: data.size?.origin === 'assumed_mm',
    };
  });

  protected readonly factor = computed(() => {
    const perUnit = this.store.data()?.size?.mm_per_unit;

    return perUnit ? Number(perUnit) : null;
  });

  protected readonly height = computed(() =>
    this.source()?.standing.kind === 'readable' ? HEIGHT_WITH_SHAPE_PX : HEIGHT_WITHOUT_SHAPE_PX,
  );

  protected download(): void {
    const fileId = this.store.shownRevision()?.view_file_id;

    if (fileId) {
      this.actions.download(`/api/v1/library/files/${fileId}/download`);
    }
  }
}
