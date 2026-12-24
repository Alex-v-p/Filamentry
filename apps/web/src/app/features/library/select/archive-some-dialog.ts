/** Board G48.10: some of the selected models can't be archived now; the others can. */
import { Component } from '@angular/core';

import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';

export interface ArchiveSomeData {
  /** Those that are printing now. */
  names: readonly string[];

  archivable: number;

  archive: () => void;
}

@Component({
  selector: 'app-archive-some-dialog',
  imports: [SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      @for (name of data.names; track name) {
        <p>
          <b>{{ name }}</b> is printing now. Archive it when the print is done.
        </p>
      }

      <p>The other {{ data.archivable }} can be archived now.</p>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
        Cancel
      </button>

      <button surfaceMain type="button" class="btn pri" (click)="archive()">
        Archive the other {{ data.archivable }}
      </button>
    </app-surface-frame>
  `,
})
export class ArchiveSomeDialog {
  protected readonly surface = injectSurface<ArchiveSomeData>();

  protected readonly data = this.surface.data;

  protected archive(): void {
    this.surface.close();
    this.data.archive();
  }
}
