/** "Photo (optional)": uploaded when it is chosen, attached when the form is saved. */
import { Component, ElementRef, inject, input, output, signal, viewChild } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { randomId } from '../../../core/api/random-id';
import { ApiProblem } from '../../../core/api/problem';
import { ErrorText } from '../../ui/forms';
import { Icon } from '../../ui/icon/icon';
import type { PhotoAnswer } from './answers';
import { discardPhoto } from './result-controller';

export const MAX_PHOTO_BYTES = 25 * 1024 * 1024;

/** The exact list, so that an iPhone offers a JPG instead of HEIC. */
const PHOTO_TYPES = 'image/jpeg,image/png';

const MEGABYTE = 1024 * 1024;

/** What the server would say too, without sending the bytes first. */
export function photoProblem(file: { name: string; size: number; type: string }): string | null {
  if (file.size > MAX_PHOTO_BYTES) {
    return `This photo is ${Math.ceil(file.size / MEGABYTE)} MB. The limit is 25 MB.`;
  }

  return PHOTO_TYPES.split(',').includes(file.type)
    ? null
    : `${file.name} can’t be read. Use a JPG or PNG up to 25 MB.`;
}

@Component({
  selector: 'app-photo-field',
  imports: [ErrorText, Icon],
  host: { class: 'field' },
  template: `
    <span class="lab">Photo (optional)</span>

    <input
      #picker
      class="sr"
      type="file"
      tabindex="-1"
      aria-hidden="true"
      [accept]="types"
      (change)="pick($event)"
    />

    @if (isUploading()) {
      <p class="row g8 s" role="status">
        <span class="spin"></span>
        Uploading
      </p>
    } @else if (photo(); as chosen) {
      <div class="row g12">
        <div class="grow">
          <p class="b">{{ chosen.kind === 'upload' ? chosen.name : 'The camera picture' }}</p>

          <p class="s m">Only kept on your server</p>
        </div>

        <button
          type="button"
          class="btn icon quiet"
          aria-label="Remove photo"
          [attr.aria-disabled]="locked() || null"
          (click)="remove()"
        >
          <app-icon name="x" />
        </button>
      </div>
    } @else {
      <div class="row g8 flex-wrap">
        <button
          type="button"
          class="btn sm"
          [attr.aria-disabled]="locked() || null"
          (click)="open()"
        >
          <app-icon name="photo" />
          Add photo
        </button>

        @if (hasCamera()) {
          <button
            type="button"
            class="btn sm"
            [attr.aria-disabled]="locked() || !cameraPicture() || null"
            [attr.aria-describedby]="cameraPicture() ? null : 'no-camera-picture'"
            (click)="useCamera()"
          >
            <app-icon name="cam" />
            Use the camera picture
          </button>
        }
      </div>

      @if (hasCamera() && !cameraPicture()) {
        <p class="s m" id="no-camera-picture">No camera picture of this print.</p>
      }
    }

    @if (problem()) {
      <app-error-text role="alert">{{ problem() }}</app-error-text>
    }
  `,
})
export class PhotoField {
  readonly photo = input<PhotoAnswer | undefined>(undefined);

  /** A print that the printer reported can use its camera. */
  readonly hasCamera = input(false);

  readonly cameraPicture = input(false);

  readonly locked = input(false);

  readonly changed = output<PhotoAnswer | undefined>();

  /** Resolves to false when the upload failed. */
  readonly uploading = output<Promise<boolean> | null>();

  private readonly api = inject(ApiClient);

  private readonly picker = viewChild.required<ElementRef<HTMLInputElement>>('picker');

  protected readonly types = PHOTO_TYPES;

  protected readonly isUploading = signal(false);

  protected readonly problem = signal<string | null>(null);

  protected open(): void {
    if (!this.locked()) {
      this.picker().nativeElement.click();
    }
  }

  protected useCamera(): void {
    if (!this.locked() && this.cameraPicture()) {
      this.changed.emit({ kind: 'camera' });
    }
  }

  protected remove(): void {
    const photo = this.photo();

    if (this.locked() || !photo) {
      return;
    }

    if (photo.kind === 'upload') {
      discardPhoto(this.api, photo.uploadId);
    }

    this.changed.emit(undefined);
  }

  protected pick(event: Event): void {
    const field = event.target as HTMLInputElement;
    const file = field.files?.[0];

    // The same file can be chosen again after a mistake.
    field.value = '';

    if (!file || this.locked()) {
      return;
    }

    this.problem.set(photoProblem(file));

    if (!this.problem()) {
      this.uploading.emit(this.upload(file));
    }
  }

  private async upload(file: File): Promise<boolean> {
    const body = new FormData();

    body.append('photo', file);
    this.isUploading.set(true);

    try {
      // No time limit: a large photo takes a while on a phone.
      const { id } = await firstValueFrom(
        this.api.post('/api/v1/printer/uploads/print-photos', { body, idempotencyKey: randomId() }),
      );

      this.changed.emit({ kind: 'upload', uploadId: id, name: file.name, sizeBytes: file.size });

      return true;
    } catch (error) {
      this.problem.set(ApiProblem.from(error).detail);

      return false;
    } finally {
      this.isUploading.set(false);
    }
  }
}
