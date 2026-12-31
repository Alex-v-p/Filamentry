/**
 * The camera picture with its age, and the line of the camera check under it. A picture that isn't
 * live is grey, dimmed and named "not live"; without a picture a short placeholder says why.
 */
import { Component, computed, effect, inject, input, untracked } from '@angular/core';

import { createCameraFrames } from '../../../core/live/camera-frame';
import { Clock } from '../../../core/format/clock';
import { parseInstant } from '../../../core/format/instant';
import { Icon } from '../../../shared/ui/icon/icon';
import { Surfaces } from '../../../shared/ui/surface';
import { PictureData, PictureDialog } from './picture-dialog';
import type { PrinterData as Printer } from './page-types';
import type { HeadlineState } from './print-headline';
import { agoText, clockTime } from './words';

/** After this long without a picture the panel says for how long. */
const LONG_WITHOUT_PICTURE_S = 60;

@Component({
  selector: 'app-camera-panel',
  imports: [Icon],
  host: { class: 'col g8' },
  template: `
    @if (url(); as url) {
      <figure
        class="tile relative overflow-hidden text-white max-lg:-mx-4 max-lg:rounded-none"
        [class]="isShort() ? 'h-[210px] lg:h-[520px]' : 'h-[230px] lg:h-[560px]'"
      >
        <button type="button" class="block size-full" aria-label="Full screen" (click)="open()">
          <img
            class="size-full object-contain"
            alt="Camera view of the print bed"
            [class.brightness-50]="!isLive()"
            [class.grayscale]="!isLive()"
            [src]="url"
          />
        </button>

        <figcaption
          class="s absolute top-3 left-3 flex h-8 items-center gap-2 rounded-lg bg-black/80 px-3 font-semibold"
        >
          <app-icon [name]="isLive() ? 'cam' : 'clock'" />
          {{ caption() }}
        </figcaption>
      </figure>
    } @else {
      <div class="tile col g8 items-center p-4 text-center">
        <app-icon name="camoff" />
        <p>{{ emptyText() }}</p>
        <p class="s m">Last picture {{ lastPictureTime() }}</p>
      </div>
    }

    @if (lostText(); as text) {
      <p class="s m">{{ text }}</p>
    }
  `,
})
export class CameraPanel {
  readonly printer = input.required<Printer>();

  readonly state = input.required<HeadlineState>();

  /** The printer itself doesn't answer either, also under an ended print. */
  readonly isStatusLost = input.required<boolean>();

  /** "Now" on the printer's clock. */
  readonly nowMs = input.required<number>();

  /** Beside the confirm form the picture is a bit lower. */
  readonly isShort = input(false);

  private readonly clock = inject(Clock);

  private readonly surfaces = inject(Surfaces);

  private readonly camera = createCameraFrames(
    () => `/api/v1/printer/printers/${this.printer().id}/camera/frame`,
    () => this.nowMs() - this.clock.now(),
  );

  private readonly isWatching = computed(() => !this.printer().monitoring_paused);

  protected readonly url = computed(() => (this.isWatching() ? this.camera.frameUrl() : null));

  protected readonly isLive = computed(
    () =>
      this.camera.status() === 'live' &&
      !this.printer().camera.frozen &&
      this.state() !== 'app_not_reached',
  );

  private readonly receivedAt = computed(
    () => this.camera.receivedAt() ?? this.printer().camera.received_at,
  );

  protected readonly lastPictureTime = computed(() => clockTime(this.receivedAt()));

  protected readonly caption = computed(() => {
    if (this.isLive()) {
      return `Picture from ${agoText(this.receivedAt(), this.nowMs()) ?? 'Unknown'}`;
    }

    return `Last picture ${clockTime(this.receivedAt())}, not live`;
  });

  protected readonly emptyText = computed(() => {
    if (!this.isWatching()) {
      return 'Not watching';
    }

    switch (this.state()) {
      case 'connecting':
        return 'Waiting for the first picture';
      default:
        return 'No camera picture';
    }
  });

  /** Said only while the printer itself still answers. */
  protected readonly lostText = computed(() => {
    const received = parseInstant(this.receivedAt());
    const isAnswering = !this.isStatusLost() && this.state() !== 'connecting';

    if (this.isLive() || !isAnswering || !this.isWatching() || received === null) {
      return null;
    }

    const seconds = (this.nowMs() - received) / 1000;

    if (seconds < LONG_WITHOUT_PICTURE_S) {
      return null;
    }

    return `No camera picture for ${Math.floor(seconds / 60)} min. The printer itself still answers. Trying the camera again.`;
  });

  constructor() {
    effect(() => {
      const isWatching = this.isWatching();

      untracked(() => (isWatching ? this.camera.start() : this.camera.stop()));
    });
  }

  protected open(): void {
    this.surfaces.open<PictureDialog, PictureData>(PictureDialog, {
      kind: 'dialog',
      title: 'Camera picture',
      width: 1600,
      data: {
        url: () => this.url(),
        isLive: () => this.isLive(),
        caption: () => this.caption(),
      },
    });
  }
}
