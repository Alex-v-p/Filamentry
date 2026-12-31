import { Component, computed, input, signal } from '@angular/core';

@Component({
  selector: 'app-print-photo',
  host: { '[class.hidden]': 'failed() && !showFallback()' },
  template: `
    @if (failed()) {
      @if (showFallback()) {
        <p class="s m" role="status">Photo saved. No preview available.</p>
      }
    } @else {
      <img
        class="max-h-full w-full rounded-lg object-cover"
        alt="Your photo of this print"
        [src]="url()"
        (error)="failedUrl.set(url())"
      />
    }
  `,
})
export class PrintPhoto {
  readonly attemptId = input.required<string>();

  readonly version = input.required<number>();

  readonly showFallback = input(true);

  protected readonly url = computed(
    () => `/api/v1/printer/attempts/${this.attemptId()}/photo#${this.version()}`,
  );

  protected readonly failedUrl = signal<string | null>(null);

  protected readonly failed = computed(() => this.url() === this.failedUrl());
}
