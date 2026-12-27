import { Component, computed, input, output } from '@angular/core';

import { ProgressBar } from '../ui/feedback/progress-bar';
import { Icon } from '../ui/icon/icon';
import { formatFileSize } from './file-size';

export interface UploadRow {
  id: number;
  name: string;
  size: number;
  state: 'waiting' | 'uploading' | 'retrying' | 'stopped' | 'done';
  loaded: number;

  /** What the page says about it: "Uploaded. Reading plates and shapes.", a refusal, a reason. */
  line: string;

  /** The short state on the right: "Checking", "Turned down". */
  word: string;

  isBad: boolean;

  /** The button of this row, such as "Review" or "Try again"; null for none. */
  action: string | null;
}

/** One row per file that is being added (B21, B24). The page decides the words. */
@Component({
  selector: 'app-upload-list',
  imports: [Icon, ProgressBar],
  template: `
    <ul class="col">
      @for (row of shown(); track row.id) {
        <li class="col g8 border-line py-4 not-first:border-t">
          <div class="row g12">
            <app-icon [name]="row.isBad ? 'warn' : 'file'" />

            <span class="min-w-0 grow [overflow-wrap:anywhere]">
              <b class="block">{{ row.name }}</b>

              <span class="s block" [class.m]="!row.isBad">{{ row.line }}</span>
            </span>

            @if (row.state !== 'uploading') {
              <span class="s nw">{{ row.word }}</span>
            }

            @if (row.action) {
              <button type="button" class="btn sm" (click)="act.emit(row.id)">
                {{ row.action }}
              </button>
            }

            <button
              type="button"
              class="btn quiet icon"
              [attr.aria-label]="(row.state === 'done' ? 'Take out ' : 'Cancel ') + row.name"
              (click)="remove.emit(row.id)"
            >
              <app-icon name="x" />
            </button>
          </div>

          @if (row.state === 'uploading') {
            <app-progress-bar [label]="row.sizeText" [percent]="row.percent" />
          }
        </li>
      }
    </ul>
  `,
})
export class UploadList {
  readonly rows = input.required<readonly UploadRow[]>();

  readonly act = output<number>();

  readonly remove = output<number>();

  protected readonly shown = computed(() =>
    this.rows().map((row) => ({
      ...row,
      percent: row.size > 0 ? (row.loaded / row.size) * 100 : null,
      sizeText: `${formatFileSize(row.loaded)} of ${formatFileSize(row.size)}`,
    })),
  );
}
