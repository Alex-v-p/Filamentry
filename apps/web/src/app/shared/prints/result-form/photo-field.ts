/** "Photo (optional)". `PhotoUpload` does the uploading. */
import { Component, input, output } from '@angular/core';

import { ErrorText } from '../../ui/forms';
import { Icon } from '../../ui/icon/icon';
import type { PhotoAnswer } from './answers';
import { PHOTO_FILE_TYPES, PHOTO_TYPES } from './photo-rules';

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

    <input
      #filePicker
      class="sr"
      type="file"
      tabindex="-1"
      aria-hidden="true"
      [accept]="fileTypes"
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
          (click)="open(picker)"
        >
          <app-icon name="photo" />
          Add photo
        </button>

        <button
          type="button"
          class="btn sm"
          [attr.aria-disabled]="locked() || null"
          (click)="open(filePicker)"
        >
          Choose photo file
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

  readonly isUploading = input(false);

  readonly problem = input<string | null>(null);

  readonly picked = output<File>();

  readonly cameraChosen = output<void>();

  readonly removed = output<void>();

  protected readonly types = PHOTO_TYPES;

  protected readonly fileTypes = PHOTO_FILE_TYPES;

  protected open(picker: HTMLInputElement): void {
    if (!this.locked()) {
      picker.click();
    }
  }

  protected useCamera(): void {
    if (!this.locked() && this.cameraPicture()) {
      this.cameraChosen.emit();
    }
  }

  protected remove(): void {
    if (!this.locked()) {
      this.removed.emit();
    }
  }

  protected pick(event: Event): void {
    const field = event.target as HTMLInputElement;
    const file = field.files?.[0];

    // The same file can be chosen again after a mistake.
    field.value = '';

    if (file && !this.locked()) {
      this.picked.emit(file);
    }
  }
}
