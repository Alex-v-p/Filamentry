/** The small questions about parts and plates. Each one only answers; the block saves. */
import { Component, computed, signal } from '@angular/core';

import { Button } from '../../../shared/ui/button/button';
import { SelectField, StepperField } from '../../../shared/ui/forms';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { PURPOSE_CHOICES, PartKind } from './part-words';

export interface PartValues {
  name: string;

  quantity: number;

  kind: PartKind;
}

interface PartData {
  values: PartValues;

  button: string;

  unsaved: string;
}

@Component({
  selector: 'app-part-values-dialog',
  imports: [Button, SelectField, StepperField, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame [unsaved]="isChanged() ? surface.data.unsaved : null">
      <form class="col g16" (submit)="$event.preventDefault(); save()">
        <label class="field">
          <span class="lab">Name</span>

          <span class="input">
            <input
              type="text"
              maxlength="120"
              [value]="name()"
              (input)="name.set($any($event.target).value)"
            />
          </span>
        </label>

        @if (isTried() && !name().trim()) {
          <p class="err-t" role="alert">Give this part a name.</p>
        }

        <app-select-field
          label="Purpose"
          failedText="The purposes didn’t load"
          [options]="purposes"
          [value]="kind()"
          (valueChange)="kind.set($event ?? kind())"
        />

        <app-stepper-field label="Needed" [least]="1" [most]="999" [(value)]="quantity" />

        <button type="submit" class="sr-only" tabindex="-1" aria-hidden="true">Save</button>
      </form>

      <button surfaceOther appButton (click)="surface.requestClose()">Cancel</button>

      <button surfaceMain appButton kind="primary" (click)="save()">
        {{ surface.data.button }}
      </button>
    </app-surface-frame>
  `,
})
class PartValuesDialog {
  protected readonly surface = injectSurface<PartData, PartValues>();

  private readonly start = this.surface.data.values;

  protected readonly purposes = PURPOSE_CHOICES;

  protected readonly name = signal(this.start.name);

  protected readonly kind = signal(this.start.kind);

  protected readonly quantity = signal<number | null>(this.start.quantity);

  protected readonly isTried = signal(false);

  protected readonly isChanged = computed(
    () =>
      this.name() !== this.start.name ||
      this.kind() !== this.start.kind ||
      this.quantity() !== this.start.quantity,
  );

  protected save(): void {
    const quantity = this.quantity();
    const name = this.name().trim();

    this.isTried.set(true);

    // The number field says itself what is wrong with a number.
    if (name && quantity !== null && quantity >= 1 && quantity <= 999) {
      this.surface.close({ name, quantity, kind: this.kind() });
    }
  }
}

export function askPartValues(
  surfaces: Surfaces,
  title: string,
  data: PartData,
  origin: HTMLElement,
): Promise<PartValues | undefined> {
  return surfaces.open<PartValuesDialog, PartData, PartValues>(PartValuesDialog, {
    kind: 'dialog',
    title,
    origin,
    data,
  }).closed;
}

interface ChoiceData {
  label: string;

  text: string;

  button: string;

  choices: { value: string; text: string }[];
}

@Component({
  selector: 'app-part-choice-dialog',
  imports: [Button, SelectField, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame>
      <div class="col g16">
        <p class="m">{{ surface.data.text }}</p>

        <app-select-field
          [label]="surface.data.label"
          failedText="The parts didn’t load"
          [options]="surface.data.choices"
          [(value)]="chosen"
        />
      </div>

      <button surfaceOther appButton (click)="surface.close()">Cancel</button>

      <button
        surfaceMain
        appButton
        kind="primary"
        [unavailable]="!chosen()"
        (click)="chosen() && surface.close(chosen()!)"
      >
        {{ surface.data.button }}
      </button>
    </app-surface-frame>
  `,
})
class PartChoiceDialog {
  protected readonly surface = injectSurface<ChoiceData, string>();

  protected readonly chosen = signal<string | null>(null);
}

export function askPartChoice(
  surfaces: Surfaces,
  title: string,
  data: ChoiceData,
  origin: HTMLElement,
): Promise<string | undefined> {
  return surfaces.open<PartChoiceDialog, ChoiceData, string>(PartChoiceDialog, {
    kind: 'dialog',
    title,
    origin,
    data,
  }).closed;
}

export interface PlateRow {
  partId: string;

  name: string;

  copies: number;
}

interface ContentsData {
  plateName: string;

  rows: PlateRow[];

  unrecognised: number;

  /** What is on the plate, when it holds something that the rows can't list. Then no saving. */
  blocked: string | null;
}

/** Saving names everything on the plate, so the owner has to know about the unnamed pieces. */
function unrecognisedText(count: number): string {
  if (count === 0) {
    return '';
  }

  const pieces =
    count === 1 ? '1 piece on this plate isn’t' : `${count} pieces on this plate aren’t`;

  return `${pieces} recognised. Saving counts everything as named, so include it in the numbers below.`;
}

/** "What's on plate 06" (D10, Q20.5). */
@Component({
  selector: 'app-plate-contents-dialog',
  imports: [Button, StepperField, SurfaceFrame, SurfaceMain, SurfaceOther],
  template: `
    <app-surface-frame
      [unsaved]="isChanged() ? 'What’s on ' + surface.data.plateName + ' isn’t saved.' : null"
    >
      <div class="col g16">
        @if (surface.data.blocked; as onIt) {
          <p class="m">On this plate: {{ onIt }}.</p>

          <p class="err-t">
            It holds a part that was removed, or a part of another model. Saving here would take
            that off the plate, so this plate can’t be changed yet.
          </p>
        } @else {
          <p class="m">How many of each part are on this plate? 0 means it isn’t on it.</p>

          @if (unrecognisedText) {
            <p class="m">{{ unrecognisedText }}</p>
          }

          @for (row of surface.data.rows; track row.partId) {
            <app-stepper-field
              [label]="row.name"
              [least]="0"
              [most]="99"
              [value]="copies()[row.partId]"
              (valueChange)="set(row.partId, $event)"
            />
          }

          @if (isTried() && !chosen()) {
            <p class="err-t" role="alert">Say at least one part, with 0 to 99 of each.</p>
          }
        }
      </div>

      <button surfaceOther appButton (click)="surface.requestClose()">Cancel</button>

      <button
        surfaceMain
        appButton
        kind="primary"
        [unavailable]="!!surface.data.blocked"
        (click)="save()"
      >
        Save
      </button>
    </app-surface-frame>
  `,
})
class PlateContentsDialog {
  protected readonly surface = injectSurface<ContentsData, PlateRow[]>();

  protected readonly copies = signal<Record<string, number | null>>(
    Object.fromEntries(this.surface.data.rows.map((row) => [row.partId, row.copies])),
  );

  protected readonly isChanged = computed(() =>
    this.surface.data.rows.some((row) => this.copies()[row.partId] !== row.copies),
  );

  protected readonly isTried = signal(false);

  protected readonly unrecognisedText = unrecognisedText(this.surface.data.unrecognised);

  /** Null while a number is missing or nothing is on the plate. */
  protected readonly chosen = computed<PlateRow[] | null>(() => {
    const rows = this.surface.data.rows.map((row) => ({
      ...row,
      copies: this.copies()[row.partId] ?? -1,
    }));
    const isValid = rows.every((row) => row.copies >= 0 && row.copies <= 99);
    const onPlate = rows.filter((row) => row.copies > 0);

    return isValid && onPlate.length > 0 ? onPlate : null;
  });

  protected set(partId: string, value: number | null): void {
    this.copies.update((copies) => ({ ...copies, [partId]: value }));
  }

  protected save(): void {
    this.isTried.set(true);

    const chosen = this.chosen();

    if (chosen && !this.surface.data.blocked) {
      this.surface.close(chosen);
    }
  }
}

export function askPlateContents(
  surfaces: Surfaces,
  data: ContentsData,
  origin: HTMLElement,
): Promise<PlateRow[] | undefined> {
  return surfaces.open<PlateContentsDialog, ContentsData, PlateRow[]>(PlateContentsDialog, {
    kind: 'dialog',
    title: `What’s on ${data.plateName}`,
    origin,
    data,
  }).closed;
}
