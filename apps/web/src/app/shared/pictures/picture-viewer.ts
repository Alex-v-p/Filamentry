/** The pictures of an alert or a trial, large (board C16). Previous, next and the arrow keys. */
import { Component, computed, signal } from '@angular/core';

import { formatTime } from '../../core/format/instant';
import { Icon } from '../ui/icon/icon';
import { SurfaceFrame, SurfaceOpener, SurfaceOther, injectSurface } from '../ui/surface';

export interface ViewedPicture {
  id: string;

  /** Null when the file is gone: "no longer kept". */
  url: string | null;

  /** An instant; null when the picture has none. */
  takenAt: string | null;

  /** Under the time, such as "Detector score 0.83". */
  note?: string | null;
}

export interface PictureViewerData {
  /** In order of time. */
  pictures: readonly ViewedPicture[];

  startAt: string;

  /** Told about the picture in view, for the address. */
  shown?: (id: string) => void;
}

@Component({
  selector: 'app-picture-viewer',
  imports: [Icon, SurfaceFrame, SurfaceOther],
  host: { '(keydown.arrowleft)': 'step(-1)', '(keydown.arrowright)': 'step(1)' },
  template: `
    <app-surface-frame hasCross>
      <div class="col g8">
        @if (picture().url; as url) {
          <img class="max-h-[60vh] w-full object-contain" [src]="url" [alt]="description()" />
        } @else {
          <p class="tile grid h-48 place-items-center">This picture is no longer kept.</p>
        }

        <p class="s m" role="status">{{ description() }}</p>

        @if (picture().note; as note) {
          <p class="s">{{ note }}</p>
        }

        @if (total() > 1) {
          <div class="row sp g8">
            <button
              type="button"
              class="btn"
              [attr.aria-disabled]="index() === 0 || null"
              (click)="step(-1)"
            >
              <app-icon name="left" />
              Previous
            </button>

            <button
              type="button"
              class="btn"
              [attr.aria-disabled]="index() === total() - 1 || null"
              (click)="step(1)"
            >
              Next
              <app-icon name="right" />
            </button>
          </div>
        }
      </div>

      <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">Close</button>
    </app-surface-frame>
  `,
})
export class PictureViewer {
  protected readonly surface = injectSurface<PictureViewerData>();

  private readonly data = this.surface.data;

  protected readonly total = computed(() => this.data.pictures.length);

  protected readonly index = signal(
    Math.max(
      0,
      this.data.pictures.findIndex((picture) => picture.id === this.data.startAt),
    ),
  );

  protected readonly picture = computed(() => this.data.pictures[this.index()]);

  protected readonly description = computed(() => {
    const time = formatTime(this.picture().takenAt);
    const place = `Picture ${this.index() + 1} of ${this.total()}`;

    return time ? `${place}, at ${time}` : place;
  });

  protected step(by: number): void {
    const next = this.index() + by;

    if (next >= 0 && next < this.total()) {
      this.index.set(next);
      this.data.shown?.(this.picture().id);
    }
  }
}

/** Settles when it is closed. */
export async function viewPictures(
  surfaces: SurfaceOpener,
  data: PictureViewerData,
  origin?: HTMLElement,
): Promise<void> {
  await surfaces.open<PictureViewer, PictureViewerData>(PictureViewer, {
    kind: 'dialog',
    title: 'Pictures',
    origin,
    data,
    width: 960,
  }).closed;
}
