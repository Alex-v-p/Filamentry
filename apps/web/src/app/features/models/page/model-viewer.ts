/**
 * The 3D view of the revision that is shown, or for a model with several parts of one of them. The
 * view itself knows nothing of models.
 */
import { Component, computed, inject } from '@angular/core';

import { ModelStore } from '../data/model-store';
import { ModelView } from '../viewer/model-view';
import type { ModelViewSource, ViewAction } from '../viewer/view-source';
import { ModelActions } from './model-actions';

/** Lower without a file (D2, "Layout"). */
const HEIGHT_WITH_SHAPE_PX = 640;

const HEIGHT_WITHOUT_SHAPE_PX = 360;

interface ShownFile {
  title: string;

  fileName: string;

  /** The reference of the file, for Download. */
  downloadId: string | null;

  /** The stored bytes, for the mesh and the picture; `null`: there is no shape. */
  storedFileId: string | null;

  /** The part that stands for a model with several. */
  partName: string | null;
}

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
          @if (hasParts()) {
            <p class="b">No shape to show here</p>
            <p class="s m">None of its parts has a file with a shape.</p>
          } @else {
            <p class="b">No shape yet</p>
          }
        </div>
      </app-model-view>

      @if (shownFile()?.partName; as partName) {
        <p class="s m mt-2">One of the parts: {{ partName }}</p>
      }
    }
  `,
})
export class ModelViewer {
  private readonly store = inject(ModelStore);

  private readonly actions = inject(ModelActions);

  protected readonly offered: readonly ViewAction[] = ['download'];

  protected readonly hasParts = computed(() => Boolean(this.store.data()?.parts));

  /**
   * What the view shows; `null` while that isn't known yet. A model with several parts has no
   * revision of its own: the first part with a shape stands for it, else a file of the whole model.
   */
  protected readonly shownFile = computed<ShownFile | null>(() => {
    const data = this.store.data();

    if (!data) {
      return null;
    }

    const files = this.store.detail.data()?.files;
    const shown = this.store.shownRevision();

    if (shown || !data.parts) {
      const file = files?.find((one) => one.id === shown?.view_file_id);

      return {
        title: shown ? `${data.model.name}, revision ${shown.label}` : data.model.name,
        fileName: file?.display_name ?? data.model.name,
        downloadId: shown?.view_file_id ?? null,
        storedFileId: shown?.view_stored_file_id ?? null,
        partName: null,
      };
    }

    for (const part of data.parts.parts) {
      const revision = data.revisions.find((one) => one.id === part.in_use);

      if (revision?.view_stored_file_id) {
        const name = part.name ?? data.model.name;

        return {
          title: `${data.model.name}, ${name}`,
          fileName: name,
          downloadId: revision.view_file_id,
          storedFileId: revision.view_stored_file_id,
          partName: part.name,
        };
      }
    }

    if (!files) {
      return null;
    }

    const whole = files.find(
      (one) => one.role === 'model' && one.revision_id === null && one.size_mm !== null,
    );

    return {
      title: data.model.name,
      fileName: whole?.display_name ?? data.model.name,
      downloadId: whole?.id ?? null,
      storedFileId: whole?.stored_file_id ?? null,
      partName: null,
    };
  });

  protected readonly source = computed<ModelViewSource | null>(() => {
    const shown = this.shownFile();

    if (!shown) {
      return null;
    }

    const storedFileId = shown.storedFileId;

    return {
      title: shown.title,
      fileId: storedFileId ?? '',
      fileName: shown.fileName,
      standing: storedFileId ? { kind: 'readable' } : { kind: 'no_shape' },
      pictureUrl: storedFileId ? `/api/v1/library/files/${storedFileId}/thumbnail` : null,
      full: null,
      holeCount: null,
      isUnitAssumed: this.store.data()?.size?.origin === 'assumed_mm',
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
    const fileId = this.shownFile()?.downloadId;

    if (fileId) {
      this.actions.download(`/api/v1/library/files/${fileId}/download`);
    }
  }
}
