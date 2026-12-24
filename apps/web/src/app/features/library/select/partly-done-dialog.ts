/** Board G48.6: every model with what happened to it, and another try for those that can. */
import { Component } from '@angular/core';

import { Status } from '../../../shared/ui/feedback';
import { SurfaceFrame, SurfaceMain, SurfaceOther, injectSurface } from '../../../shared/ui/surface';
import { BulkItemAnswer, BulkKind, retryable, stateWord } from './bulk-words';

export interface PartlyDoneData {
  action: BulkKind;

  items: readonly BulkItemAnswer[];

  /** Why the last "Try again" was refused as a whole. */
  reason?: string;

  retry: (modelIds: string[]) => void;
}

@Component({
  selector: 'app-partly-done-dialog',
  imports: [Status, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      @if (reason) {
        <p class="s mb-3" role="alert">Trying again didn’t work. {{ reason }}</p>
      }

      <ul class="col">
        @for (item of items; track item.id) {
          <li class="row sp border-line py-3 not-first:border-t">
            <span class="min-w-0 [overflow-wrap:anywhere]">
              <b>{{ item.name ?? 'Deleted model' }}</b>

              @if (item.problem; as problem) {
                <span class="s m block">{{ problem.detail }}</span>
              }
            </span>

            <app-status
              [kind]="item.state === 'done' ? 'ok' : 'warn'"
              [icon]="item.state === 'done' ? 'check' : 'warn'"
              [words]="word(item)"
            />
          </li>
        }
      </ul>

      @if (retryIds.length > 0) {
        <button surfaceOther type="button" class="btn" (click)="surface.requestClose()">
          Leave it
        </button>
      }

      @if (retryIds.length > 0) {
        <button surfaceMain type="button" class="btn pri" (click)="tryAgain()">
          Try again for {{ retryIds.length }}
        </button>
      }

      @if (retryIds.length === 0) {
        <button surfaceMain type="button" class="btn pri" (click)="surface.requestClose()">
          Leave it
        </button>
      }
    </app-surface-frame>
  `,
})
export class PartlyDoneDialog {
  protected readonly surface = injectSurface<PartlyDoneData>();

  protected readonly items = this.surface.data.items;

  protected readonly reason = this.surface.data.reason;

  protected readonly retryIds = retryable(this.items);

  protected word(item: BulkItemAnswer): string {
    return stateWord(this.surface.data.action, item.state === 'done');
  }

  protected tryAgain(): void {
    this.surface.close();
    this.surface.data.retry(this.retryIds);
  }
}
