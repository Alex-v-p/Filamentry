/** The file to print, or what to slice first (D2, "The file to print"). Nothing is ever sent. */
import { Component, inject, input, output } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import { Clipboard } from '../../../shared/ui/feedback';
import { formatWhen } from '../../../shared/ui/numbers';
import { Toasts } from '../../../shared/ui/toast';
import type { FileToPrint, PrintAgain, SliceNote } from './print-types';
import { plateTitle, sliceReason } from './print-words';

interface Fact {
  name: string;

  value: string;
}

@Component({
  selector: 'app-print-files',
  template: `
    @if (answer().files.files.length > 0) {
      <section class="col g8" aria-labelledby="print-file-title">
        <div class="row sp">
          <h3 class="t3" id="print-file-title">File to print</h3>

          @if (answer().files.choices.length > 1) {
            <button
              type="button"
              class="link"
              (click)="chooseFile.emit($any($event.currentTarget))"
            >
              Change file
            </button>
          }
        </div>

        @for (file of answer().files.files; track file.model_file_id) {
          <div class="panel col g8 p-4">
            <p class="b [overflow-wrap:anywhere]">{{ file.name }}</p>

            <dl class="col g4 s">
              @for (fact of factsOf(file); track fact.name) {
                <div class="flex gap-3">
                  <dt class="m w-24 flex-none">{{ fact.name }}</dt>

                  <dd class="min-w-0 [overflow-wrap:anywhere]">{{ fact.value }}</dd>
                </div>
              }
            </dl>

            @if (file.missing_since) {
              <p class="s">
                It’s gone from the watched folder. The copy in Filamentry can be downloaded.
              </p>
            }

            <div class="row wrap g8">
              <a class="btn sm" download [href]="urlOf(file.model_file_id)">Download</a>

              <button
                type="button"
                class="btn sm"
                (click)="copy(file.name ?? '', 'File name copied')"
              >
                Copy file name
              </button>

              @if (file.place; as place) {
                <button
                  type="button"
                  class="btn sm"
                  (click)="copy(pathOf(place), 'Folder path copied')"
                >
                  Copy folder path
                </button>
              }
            </div>
          </div>
        }

        <p class="s m">
          Open this file in OrcaSlicer{{ onComputer() }} and start the print there. Filamentry never
          sends anything to the printer.
        </p>
      </section>
    }

    @for (note of answer().files.slice_first; track $index) {
      <section class="panel col g8 p-4">
        @if (note.slice_first; as file) {
          <h3 class="t3 [overflow-wrap:anywhere]">Slice {{ file.name }} first{{ onComputer() }}</h3>

          <p class="s">{{ reasonOf(note) }}</p>

          <div class="row wrap g8">
            @if (file.can_be_downloaded) {
              <a class="btn sm" download [href]="urlOf(file.model_file_id)">Download</a>
            }

            <button
              type="button"
              class="btn sm"
              (click)="copy(file.name ?? '', 'File name copied')"
            >
              Copy file name
            </button>

            @if (file.place && note.reason !== 'other_filament') {
              <button
                type="button"
                class="btn sm"
                (click)="copy(pathOf(file.place), 'Folder path copied')"
              >
                Copy folder path
              </button>
            }
          </div>
        } @else {
          <h3 class="t3">There is no file to open here</h3>

          <p class="s">{{ reasonOf(note) }}</p>
        }
      </section>
    }
  `,
  host: { class: 'col g16' },
})
export class PrintFilesBlock {
  readonly answer = input.required<PrintAgain>();

  readonly chooseFile = output<HTMLElement>();

  private readonly clipboard = inject(Clipboard);

  private readonly toasts = inject(Toasts);

  private readonly viewport = inject(Viewport);

  protected pathOf(place: { folder_name?: string | null; path?: string | null }): string {
    return `${place.folder_name}/${place.path}`;
  }

  protected reasonOf(note: SliceNote): string {
    return sliceReason(note);
  }

  protected onComputer(): string {
    return this.viewport.isPhone() ? ' on your computer' : '';
  }

  protected urlOf(fileId: string): string {
    return `/api/v1/library/files/${fileId}/download`;
  }

  protected factsOf(file: FileToPrint): Fact[] {
    const plates = file.plates.map((plate) => plate.number).join(' and ');
    const known = this.answer().plates.filter((plate) =>
      file.plates.some((one) => one.plate_id === plate.plate_id),
    );
    const plateText = plates
      ? `${file.plates.length > 1 ? 'plates' : 'plate'} ${plates} of ${file.plates_in_file ?? '?'}`
      : known.map(plateTitle).join(', ') || 'Unknown';
    const printer = [file.printer_model, file.nozzle_mm ? `${file.nozzle_mm} mm` : null]
      .filter(Boolean)
      .join(', ');
    const sliced = file.sliced_at
      ? formatWhen(file.sliced_at.at ?? file.sliced_at.day, Date.now())?.text
      : null;

    return [
      { name: 'Revision', value: file.revision_label ?? 'Unknown' },
      { name: 'Plate', value: plateText },
      { name: 'Size', value: `${(file.size_bytes / 1_000_000).toFixed(1)} MB` },
      { name: 'Sliced', value: sliced ?? 'Unknown' },
      { name: 'With', value: file.slicer ?? 'Unknown' },
      { name: 'Set up for', value: printer || 'Unknown' },
      {
        name: 'In folder',
        value: file.place ? `${file.place.folder_name}/${file.place.path}` : 'Kept in Filamentry',
      },
    ];
  }

  protected async copy(text: string, message: string): Promise<void> {
    if (await this.clipboard.write(text)) {
      this.toasts.success(message);
    } else {
      this.toasts.error(`Couldn’t copy. Copy it by hand: ${text}`);
    }
  }
}
