/** The parts of a model with several, and what is on each of its plates (D10, Q4 as Q32). */
import { NgTemplateOutlet } from '@angular/common';
import {
  Component,
  DestroyRef,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  output,
  untracked,
  viewChild,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router } from '@angular/router';
import { map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { createResource } from '../../../core/data/resource';
import { SaveAction, SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { ModelChange, ModelSaves } from '../data/model-saves';
import { ModelStore } from '../data/model-store';
import { modelPlates } from '../plates/plate-data';
import { PlateFigureList } from '../plates/plate-figures';
import { EDIT_PARTS_FRAGMENT, openEditParts } from './edit-parts';
import { PartEdit, PartNow, editOf, editsWith } from './part-changes';
import {
  ContentsSaid,
  PlateContentsRecord,
  PlateRow,
  askPartChoice,
  askPlateContents,
  openPartValues,
} from './part-dialogs';
import {
  PURPOSE_TEXT,
  Part,
  Plate,
  countWords,
  failedText,
  nameKey,
  partStatus,
  splitRefusal,
} from './part-words';

type PartsBlock = components['schemas']['PartsBlock'];

const NO_CONNECTION = 'No connection.';

const UNLISTED_PART = 'A part that isn’t in this list';

@Component({
  selector: 'app-model-parts',
  imports: [Button, Icon, NgTemplateOutlet, PlateFigureList],
  host: { class: 'col g20' },
  template: `
    @for (group of groups(); track group.title) {
      <section class="col g8" [attr.aria-label]="group.title">
        <h2 class="t3">{{ group.title }}</h2>

        <ul class="panel divide-y divide-line">
          @for (row of group.rows; track row.part.id) {
            <li class="row g8 p-3">
              <div class="col g4 grow min-w-0">
                <p class="b [overflow-wrap:anywhere]">{{ row.part.name }}</p>

                <p class="s m">{{ row.facts }}</p>

                <p class="s">{{ row.status }}</p>
              </div>

              <button
                appButton
                icon
                kind="quiet"
                [attr.aria-label]="'More for ' + row.part.name"
                (click)="openPartMenu(row.part, $event.currentTarget)"
              >
                <app-icon name="more" />
              </button>
            </li>
          }
        </ul>
      </section>
    }

    <div class="row wrap g8">
      <button
        #editPartsButton
        appButton
        small
        [unavailable]="isOffline()"
        (click)="editAll($event.currentTarget)"
      >
        Edit parts
      </button>

      <button appButton small [unavailable]="isOffline()" (click)="addPart($event.currentTarget)">
        Add a part
      </button>

      @if (parts().removed.length > 0) {
        <button
          appButton
          small
          [unavailable]="isOffline()"
          (click)="bringBack($event.currentTarget)"
        >
          Bring back a removed part
        </button>
      }
    </div>

    <section class="col g8" aria-label="Plates">
      <div class="row g8 wrap">
        <h2 class="t3">Plates</h2>

        @if (plateCount(); as count) {
          <span class="s m">{{ count }}</span>
        }
      </div>

      @if (plates.data()) {
        @if (plateRows().length === 0) {
          <p class="s m">This model has no plates yet.</p>
        } @else {
          <ul class="panel divide-y divide-line">
            @for (row of plateRows(); track row.plate.plate_id) {
              <li class="col g4 px-3 py-2">
                <h3 class="b [overflow-wrap:anywhere]">{{ row.title }}</h3>

                @if (row.failure) {
                  <p class="s text-bad">{{ row.failure }}</p>
                }

                @if (row.attention) {
                  <p class="s text-warn">{{ row.attention }}</p>
                }

                <ng-template #contents>
                  <p class="s wrap-anywhere">{{ row.contents }}</p>

                  <button
                    appButton
                    small
                    class="self-start"
                    [unavailable]="isOffline() || !hasRevisions()"
                    [attr.aria-label]="'Change what is on ' + row.title"
                    (click)="changeContents(row.plate, $event.currentTarget)"
                  >
                    Change what is on it
                  </button>
                </ng-template>

                @if (row.figures; as figures) {
                  <app-plate-figure-list
                    [modelId]="modelId()"
                    [revisionId]="null"
                    [plate]="figures"
                    [compact]="true"
                    [files]="figureData.data()!.files"
                    (changed)="reload()"
                  >
                    <ng-container [ngTemplateOutlet]="contents" />
                  </app-plate-figure-list>
                } @else {
                  @if (figureData.problem()) {
                    <p class="s m">The figures didn’t load.</p>

                    <button
                      type="button"
                      class="link min-h-11 self-start"
                      (click)="figureData.reload()"
                    >
                      Try again
                    </button>
                  } @else {
                    <p class="s m">Loading figures…</p>
                  }

                  <details>
                    <summary class="link min-h-11 content-center">Details</summary>
                    <div class="col g8">
                      <ng-container [ngTemplateOutlet]="contents" />
                    </div>
                  </details>
                }
              </li>
            }
          </ul>
        }
      } @else if (plates.problem()) {
        <p class="s">The plates didn’t load.</p>

        <button appButton small (click)="plates.reload()">Try again</button>
      } @else {
        <p class="s m" role="status">Loading</p>
      }
    </section>
  `,
})
export class ModelParts {
  readonly modelId = input.required<string>();

  readonly parts = input.required<PartsBlock>();

  /** Something of the model was saved: the page reads it again. */
  readonly changed = output<void>();

  private readonly api = inject(ApiClient);

  private readonly saves = inject(ModelSaves);

  private readonly actions = inject(SaveActions);

  private readonly printResults = inject(PrintResultForms);

  private readonly toasts = inject(Toasts);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  private readonly destroyed = inject(DestroyRef);

  private readonly fragment = toSignal(inject(ActivatedRoute).fragment);

  private readonly editPartsButton = viewChild<ElementRef<HTMLButtonElement>>('editPartsButton');

  private readonly connection = inject(Connection);

  private readonly store = inject(ModelStore);

  /** Read again with the page: a file that was added can bring a plate. */
  protected readonly plates = createResource({
    params: () => ({ id: this.modelId(), at: this.store.page?.updatedAt() ?? 0 }),
    load: ({ id }) =>
      this.api.get('/api/v1/imports/models/{model_id}/plates', { path: { model_id: id } }),
    keepPrevious: true,
  });

  protected readonly figureData = modelPlates(() => this.modelId());

  /** Use the plate of the print itself. The same part can be on more than one plate. */
  private readonly plateFailures = computed(() => {
    const seen = new Set<string>();
    const failures = new Map<string, string>();

    for (const print of this.store.printerHistory.data() ?? []) {
      const plate = print.plate_id;

      if (!plate || seen.has(plate) || !print.result || print.result === 'unknown') {
        continue;
      }

      seen.add(plate);

      if (print.result === 'failed') {
        failures.set(plate, failedText(print.ended_at));
      } else if (print.result === 'partly_good') {
        failures.set(plate, 'Partly good');
      }
    }

    return failures;
  });

  protected readonly isOffline = computed(() => this.connection.isOffline());

  /** Without the revisions nobody can tell which parts are on a plate. */
  protected readonly hasRevisions = computed(() => !!this.store.detail.data());

  /** Which part every revision is of: the contents of a plate name revisions. */
  private readonly partOfRevision = computed(
    () =>
      new Map(
        (this.store.detail.data()?.parts ?? []).flatMap((part) =>
          part.revisions.map((revision) => [revision.id, part.id] as const),
        ),
      ),
  );

  protected readonly groups = computed(() => {
    const rows = this.parts().parts.map((part) => {
      const plates = this.platesOf(part.id);
      const facts = [
        `${part.quantity} needed`,
        ...(part.kind === 'optional' ? [PURPOSE_TEXT.optional] : []),
        ...(plates.length > 0
          ? [`${plates.length === 1 ? 'Plate' : 'Plates'} ${plates.join(', ')}`]
          : []),
      ];

      return { part, facts: facts.join(' · '), status: partStatus(part) };
    });
    const needed = rows.filter((row) => row.part.kind === 'needed');
    const extras = rows.filter((row) => row.part.kind !== 'needed');

    return [
      { title: 'Parts', rows: needed },
      { title: 'Test prints and extras', rows: extras },
    ].filter((group) => group.rows.length > 0);
  });

  protected readonly plateRows = computed(() =>
    (this.plates.data()?.plates ?? []).map((plate) => {
      const partsOnPlate = plate.contents.map((content) => {
        const partId = this.partOfRevision().get(content.revision_id);

        return this.parts().parts.find((part) => part.id === partId);
      });
      const onIt = plate.contents.map(
        (content, index) =>
          `${content.copies} × ${partsOnPlate[index]?.name ?? 'a part that isn’t in this list'}`,
      );

      if (plate.unassigned_objects.length > 0) {
        onIt.push(`${countWords(plate.unassigned_objects.length, 'piece')} not recognised`);
      }

      const number = `Plate ${plate.slicer_plate_id}`;
      const title = plate.name && plate.name !== number ? `${number}, ${plate.name}` : number;
      const contents = plate.contents_known ? onIt.join(', ') : 'Not set';

      const figures = this.figureData.data()?.plates.find((one) => one.plate_id === plate.plate_id);

      const attention = !plate.contents_known
        ? 'Say what’s on this plate.'
        : plate.unassigned_objects.length > 0
          ? `${countWords(plate.unassigned_objects.length, 'piece')} not recognised.`
          : plate.holds_older_version
            ? 'An older revision is on this plate.'
            : null;
      const knowsParts =
        plate.contents_known &&
        !plate.unassigned_objects.length &&
        partsOnPlate.length > 0 &&
        partsOnPlate.every(Boolean);
      const isOptional = knowsParts
        ? partsOnPlate.every((part) => part?.kind === 'optional')
        : null;

      return {
        plate,
        title,
        contents: contents || 'Nothing yet',
        figures,
        attention,
        isOptional,
        failure: this.plateFailures().get(plate.plate_id),
      };
    }),
  );

  protected readonly plateCount = computed(() => {
    const rows = this.plateRows();
    const optional = rows.filter((row) => row.isOptional === true).length;

    if (!rows.length) {
      return null;
    }

    if (!optional) {
      return countWords(rows.length, 'plate');
    }

    if (rows.some((row) => row.isOptional === null)) {
      return `${countWords(rows.length, 'plate')}, ${optional} known optional`;
    }

    return rows.length === optional
      ? countWords(optional, 'optional plate')
      : `${countWords(rows.length - optional, 'plate')}, ${optional} optional`;
  });

  protected openPartMenu(part: Part, origin: EventTarget | null): void {
    const element = origin as HTMLElement;

    openMenu(this.surfaces, {
      title: `More for ${part.name}`,
      origin: element,
      entries: this.entries(part, element),
    });
  }

  constructor() {
    effect(() => {
      const button = this.editPartsButton()?.nativeElement;
      if (button && this.fragment() === EDIT_PARTS_FRAGMENT) {
        untracked(() => void this.reopenEditParts(button));
      }
    });
  }

  private async reopenEditParts(button: HTMLButtonElement): Promise<void> {
    const address = this.router.url.split('#')[0];
    if (
      (await this.router.navigateByUrl(address, { replaceUrl: true })) &&
      !this.destroyed.destroyed
    ) {
      await this.editAll(button);
    }
  }

  protected async editAll(origin: EventTarget | null): Promise<void> {
    const done = await openEditParts(
      this.surfaces,
      {
        modelId: this.modelId(),
        parts: this.parts().parts,
        savedLater: (result) => this.saves.saved(result, 'Parts saved', () => this.reload()),
      },
      origin as HTMLElement,
    );

    if (done !== undefined) {
      this.saves.saved(done, 'Parts saved', () => this.reload());
    }
  }

  protected addPart(origin: EventTarget | null): void {
    const modelId = this.modelId();
    const { parts, removed } = this.parts();
    const names = new Set([...parts, ...removed].map((part) => nameKey(part.name ?? '')));
    let number = parts.length + 1;
    while (names.has(nameKey(`Part ${number}`))) {
      number += 1;
    }

    openPartValues(
      this.surfaces,
      'Add a part',
      {
        modelId,
        partId: null,
        values: { name: `Part ${number}`, quantity: 1, kind: 'needed' },
        button: 'Add part',
        send: (values, idempotencyKey) =>
          this.api.post('/api/v1/library/models/{model_id}/parts', {
            path: { model_id: modelId },
            body: values,
            idempotencyKey,
          }),
        saved: (done, name) => this.saves.saved(done, `${name} added`, () => this.reload()),
      },
      origin as HTMLElement,
    );
  }

  protected async bringBack(origin: EventTarget | null): Promise<void> {
    const removed = this.parts().removed;
    const partId = await askPartChoice(
      this.surfaces,
      'Bring back a removed part',
      {
        label: 'Part',
        text: 'Its revisions and prints come back with it.',
        button: 'Bring back',
        choices: removed.map((part) => ({ value: part.id, text: part.name ?? 'Part' })),
      },
      origin as HTMLElement,
    );
    const part = removed.find((one) => one.id === partId);

    if (part) {
      await this.run({
        doing: `bringing back ${part.name}`,
        notDone: `${part.name} isn’t back.`,
        done: `${part.name} is back`,
        send: (idempotencyKey) =>
          this.api.patch('/api/v1/library/parts/{part_id}', {
            path: { part_id: part.id },
            body: { version: part.version, archived: false },
            idempotencyKey,
          }),
      });
    }
  }

  protected changeContents(plate: Plate, origin: EventTarget | null): void {
    if (!this.hasRevisions()) {
      return;
    }

    const title = `plate ${plate.slicer_plate_id}`;
    const button = origin as HTMLElement;
    const modelId = this.modelId();
    askPlateContents(
      this.surfaces,
      {
        plateName: title,
        record: this.contentsRecord(plate),
        send: (rows, version, idempotencyKey, dismissUnassigned) =>
          this.api.put('/api/v1/catalogue/plates/{plate_id}/contents', {
            path: { plate_id: plate.plate_id },
            body: {
              version,
              ...(dismissUnassigned && { dismiss_unassigned: true }),
              contents: rows.map((row) => ({
                part_id: row.partId,
                revision_id: row.revisionId,
                copies: row.copies,
              })),
            },
            idempotencyKey,
          }),
        readLatest: () =>
          this.api
            .get('/api/v1/imports/models/{model_id}/plates', { path: { model_id: modelId } })
            .pipe(
              map(({ plates }) => {
                const latest = plates.find((one) => one.plate_id === plate.plate_id);
                if (!latest) {
                  throw new ApiProblem({
                    kind: 'problem',
                    status: 404,
                    code: 'not_found',
                    detail: 'This plate was removed.',
                  });
                }
                return this.contentsRecord(latest);
              }),
            ),
        saved: (result) => void this.contentsSaved(title, result, button),
      },
      button,
    );
  }

  private contentsRecord(plate: Plate): PlateContentsRecord {
    const listed: PlateRow[] = this.parts().parts.map((part) => ({
      partId: part.id,
      revisionId: null,
      name: part.name ?? 'Part',
      copies: plate.contents
        .filter((content) => this.partOfRevision().get(content.revision_id) === part.id)
        .reduce((sum, content) => sum + content.copies, 0),
    }));
    // Removed parts and parts of other models: only the line on this plate says which one it is.
    const unlisted: PlateRow[] = plate.contents
      .filter(
        (content) =>
          !listed.some((row) => row.partId === this.partOfRevision().get(content.revision_id)),
      )
      .map((content, index) => ({
        partId: null,
        revisionId: content.revision_id,
        name: index === 0 ? UNLISTED_PART : `${UNLISTED_PART} (${index + 1})`,
        copies: content.copies,
      }));
    return {
      rows: [...listed, ...unlisted],
      version: plate.version,
      unrecognised: plate.unassigned_objects.length,
    };
  }

  private async contentsSaved(
    title: string,
    result: ContentsSaid | null,
    origin: HTMLElement,
  ): Promise<void> {
    this.reload();
    const undo = result && this.undoContents(result);
    this.toasts.success(`What is on ${title} is saved`, {
      action: undo ? { label: 'Undo', run: () => this.actions.run(undo) } : undefined,
    });

    for (const print of result?.to_count ?? []) {
      const outcome = await this.printResults.open(
        { use: 'change', printId: print.attempt_id, version: print.version, focus: 'pieces' },
        origin,
      );
      if (outcome.kind !== 'saved') {
        return;
      }
    }
  }

  /** Saving may also have filled in confirmed prints, which have an undo of their own. */
  private undoContents(said: ContentsSaid): SaveAction<unknown> | undefined {
    const eventId = said.event_id;
    const printsUndoId = said.prints_undo_id;
    const undone = () => {
      this.reload();

      return { text: 'Undone' };
    };
    const plate: SaveAction<unknown> | undefined = eventId
      ? {
          doing: 'the undo',
          notDone: printsUndoId
            ? 'The prints are changed back, but what is on the plate isn’t.'
            : 'Couldn’t undo this.',
          send: (idempotencyKey) =>
            this.api.post('/api/v1/library/undo/{event_id}', {
              path: { event_id: eventId },
              idempotencyKey,
            }),
          refused: () => this.reload(),
          done: undone,
        }
      : undefined;

    if (!printsUndoId) {
      return plate;
    }

    return {
      doing: 'the undo of the prints',
      notDone: 'Nothing is undone.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/printer/undo', {
          body: { undo_id: printsUndoId },
          idempotencyKey,
        }),
      done: () => {
        if (!plate) {
          return undone();
        }

        void this.actions.run(plate);

        return undefined;
      },
    };
  }

  private entries(part: Part, origin: HTMLElement): MenuEntry[] {
    const offline = this.isOffline() ? NO_CONNECTION : undefined;
    const others = this.parts().parts.filter((one) => one.id !== part.id);
    const refusal = splitRefusal(part, this.platesOf(part.id).length);

    return [
      {
        text: 'Change name, purpose or number',
        unavailable: offline,
        run: () => void this.changePart(part, origin),
      },
      {
        text: 'Merge with another part',
        unavailable: offline ?? (others.length === 0 ? 'There is no other part' : undefined),
        run: () => void this.merge(part, origin),
      },
      {
        text: 'Split into one part per plate',
        unavailable: offline ?? refusal ?? undefined,
        run: () => void this.split(part),
      },
      {
        text: 'Remove part',
        hint: 'You can undo this',
        danger: true,
        unavailable:
          offline ?? (others.length === 0 ? 'A model keeps at least one part' : undefined),
        run: () =>
          void this.savePart(part, { is_removed: true }, `${part.name} removed`, 'removing'),
      },
    ];
  }

  private changePart(part: Part, origin: HTMLElement): void {
    let parts: readonly PartNow[] = this.parts().parts;
    const modelId = this.modelId();
    openPartValues(
      this.surfaces,
      `Change ${part.name}`,
      {
        modelId,
        partId: part.id,
        version: part.version,
        values: { name: part.name ?? '', quantity: part.quantity, kind: part.kind },
        button: 'Save',
        send: (values, idempotencyKey) =>
          this.api.put('/api/v1/catalogue/models/{model_id}/parts', {
            path: { model_id: modelId },
            body: { parts: editsWith(parts, part.id, values) },
            idempotencyKey,
          }),
        readCurrent: () =>
          this.api.get('/api/v1/library/models/{model_id}', { path: { model_id: modelId } }).pipe(
            map((model) => {
              const found = model.parts.find((candidate) => candidate.id === part.id);
              if (!found) {
                throw new ApiProblem({
                  kind: 'problem',
                  status: 404,
                  code: 'not_found',
                  detail: 'This part was removed.',
                });
              }

              parts = model.parts;
              return {
                values: { name: found.name ?? '', quantity: found.quantity, kind: found.kind },
                version: found.version,
                changedAt: null,
              };
            }),
          ),
        saved: (done, name) => this.saves.saved(done, `${name} saved`, () => this.reload()),
      },
      origin,
    );
  }

  private savePart(
    part: Part,
    change: Partial<PartEdit>,
    done: string,
    doing: string,
  ): Promise<unknown> {
    const edits = editsWith(this.parts().parts, part.id, editOf(part, change));

    return this.run({
      doing: `${doing} ${part.name}`,
      notDone: `${part.name} isn’t changed.`,
      done,
      send: (idempotencyKey) =>
        this.api.put('/api/v1/catalogue/models/{model_id}/parts', {
          path: { model_id: this.modelId() },
          body: { parts: edits },
          idempotencyKey,
        }),
    });
  }

  private async merge(part: Part, origin: HTMLElement): Promise<void> {
    const others = this.parts().parts.filter((one) => one.id !== part.id);
    const intoId = await askPartChoice(
      this.surfaces,
      `Merge ${part.name}`,
      {
        label: 'Into',
        text: 'The numbers are added up. The name and purpose of the other part are kept. Only parts with the same shape can be merged.',
        button: 'Merge',
        choices: others.map((one) => ({ value: one.id, text: one.name ?? 'Part' })),
      },
      origin,
    );
    const into = others.find((one) => one.id === intoId);

    if (into) {
      await this.run({
        doing: `merging ${part.name}`,
        notDone: `${part.name} isn’t merged.`,
        done: `${part.name} is merged into ${into.name}`,
        send: (idempotencyKey) =>
          this.api.post('/api/v1/catalogue/parts/{part_id}/merge', {
            path: { part_id: part.id },
            body: { into_part_id: into.id },
            idempotencyKey,
          }),
      });
    }
  }

  private split(part: Part): Promise<unknown> {
    // A refusal, such as one object on several plates, shows the server's reason.
    return this.run({
      doing: `splitting ${part.name}`,
      notDone: `${part.name} isn’t split.`,
      done: `${part.name} is split`,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/catalogue/parts/{part_id}/split', {
          path: { part_id: part.id },
          idempotencyKey,
        }),
    });
  }

  /** The numbers of the plates that print this part. */
  private platesOf(partId: string): string[] {
    return (this.plates.data()?.plates ?? [])
      .filter((plate) =>
        plate.contents.some((content) => this.partOfRevision().get(content.revision_id) === partId),
      )
      .map((plate) => plate.slicer_plate_id);
  }

  private run(change: ModelChange) {
    return this.saves.run(change, () => this.reload());
  }

  protected reload(): void {
    this.plates.reload();
    this.figureData.reload();
    this.changed.emit();
  }
}
