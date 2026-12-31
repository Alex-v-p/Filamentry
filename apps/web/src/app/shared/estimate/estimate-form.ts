import { Component, computed, input, linkedSignal, signal, untracked } from '@angular/core';

import type { components } from '../../core/api/generated/api';
import {
  EstimateLine,
  EstimatePlate,
  MAX_LINES,
  PlateTyping,
  colourWords,
  gramsMistake,
  plateMistake,
  startTyping,
  tidyTime,
  timeMistake,
  totalWords,
  typedEstimate,
} from './estimate-values';
import { SubmitFieldDirective, type SubmitIssue } from '../ui/forms';
import { ErrorText } from '../ui/forms/fields/field-frame';

type TypedEstimate = components['schemas']['TypedEstimateIn'];

const MATERIALS = ['PETG', 'PLA', 'ABS', 'ASA', 'TPU'];

/**
 * Grams per colour and print time, one block per plate (B7, B31). It saves nothing: the page or
 * drawer around it calls `read()` from its own button and asks before closing while `isChanged()`.
 */
@Component({
  selector: 'app-estimate-form',
  imports: [ErrorText, SubmitFieldDirective],
  host: { class: 'col g24' },
  templateUrl: './estimate-form.html',
})
export class EstimateForm {
  readonly plates = input.required<readonly EstimatePlate[]>();

  /** What was typed before, to change it. */
  readonly typed = input<readonly TypedEstimate[]>([]);

  protected readonly materials = MATERIALS;

  protected readonly words = colourWords;

  protected readonly mistakeOf = gramsMistake;

  protected readonly timeMistakeOf = timeMistake;

  protected readonly totalOf = totalWords;

  /** Only after `read()`: while typing, the grams may still be on their way. */
  protected plateMistakeOf(plate: PlateTyping): string {
    return this.isChecked() ? plateMistake(plate) : '';
  }

  /** Set by `read()`: from then on mistakes show also where nothing was left yet. */
  private readonly isChecked = signal(false);

  private readonly plateKeys = computed(() =>
    this.plates()
      .map((plate) => plate.key)
      .join('|'),
  );

  // Keyed on the plates only: a fresh answer of the server keeps what is being typed.
  private readonly started = linkedSignal({
    source: this.plateKeys,
    computation: () =>
      untracked(() =>
        this.plates().map((plate) =>
          startTyping(
            plate,
            this.typed().find((one) => one.plate === plate.key),
          ),
        ),
      ),
  });

  protected readonly typing = linkedSignal(() => this.started());

  protected readonly includesWaste = linkedSignal<boolean | null>(
    () => untracked(this.typed)[0]?.grams_include_waste ?? null,
  );

  /** The plate whose "Add a colour" is open. */
  protected readonly addingTo = signal<string | null>(null);

  protected readonly newName = signal('');

  protected readonly newMaterial = signal('');

  protected readonly asksWaste = computed(() =>
    this.typing().some((plate) => plate.lines.filter((line) => line.isUsed).length > 1),
  );

  readonly isChanged = computed(
    () =>
      JSON.stringify(this.typing()) !== JSON.stringify(this.started()) ||
      this.includesWaste() !== (this.typed()[0]?.grams_include_waste ?? null),
  );

  protected titleOf(key: string): string {
    return this.plates().find((plate) => plate.key === key)?.title ?? '';
  }

  /** Only a dedicated estimate dialog requires at least one figure. */
  readonly issues = computed<SubmitIssue[]>(() => {
    const issues: SubmitIssue[] = [];
    for (const plate of this.typing()) {
      for (const line of plate.lines) {
        const message = gramsMistake(line);
        if (message) {
          issues.push({ field: this.gramsKey(plate, line), message });
        }
      }

      const message = timeMistake(plate) || plateMistake(plate);
      if (message) {
        issues.push({ field: this.timeKey(plate), message });
      }
    }

    return issues;
  });

  readonly requiredIssues = computed<SubmitIssue[]>(() => {
    const issues = this.issues();
    const [plate] = this.typing();
    if (issues.length || !plate || this.typing().some((one) => typedEstimate(one, null))) {
      return issues;
    }
    const first = plate.lines.find((line) => line.isUsed);
    return [
      {
        field: first ? this.gramsKey(plate, first) : this.timeKey(plate),
        message: 'Enter the grams of a colour or the print time.',
      },
    ];
  });

  protected gramsKey(plate: PlateTyping, line: EstimateLine): string {
    return `plate-${plate.key}-grams-${line.colour.channel}`;
  }

  protected timeKey(plate: PlateTyping): string {
    return `plate-${plate.key}-time`;
  }

  /** The estimates of the plates that say something; null while there is a mistake. */
  read(): TypedEstimate[] | null {
    this.isChecked.set(true);

    const hasMistake = this.typing().some(
      (plate) =>
        timeMistake(plate) || plateMistake(plate) || plate.lines.some((line) => gramsMistake(line)),
    );

    if (hasMistake) {
      return null;
    }

    const waste = this.asksWaste() ? this.includesWaste() : null;

    return this.typing()
      .map((plate) => typedEstimate(plate, waste))
      .filter((one) => one !== null);
  }

  protected setGrams(plate: PlateTyping, line: EstimateLine, event: Event): void {
    this.changeLine(plate, line, { grams: (event.target as HTMLInputElement).value });
  }

  protected setUsed(plate: PlateTyping, line: EstimateLine, isUsed: boolean): void {
    if (!isUsed && line.isAdded) {
      this.changePlate(plate, { lines: plate.lines.filter((one) => one !== line) });
      return;
    }

    this.changeLine(plate, line, { isUsed });
  }

  protected canLeaveOut(plate: PlateTyping, line: EstimateLine): boolean {
    return line.isAdded || plate.lines.filter((one) => one.isUsed).length > 1;
  }

  protected setTime(plate: PlateTyping, field: 'hours' | 'minutes', event: Event): void {
    this.changePlate(plate, { [field]: (event.target as HTMLInputElement).value });
  }

  protected leaveTime(plate: PlateTyping): void {
    const current = this.typing().find((one) => one.key === plate.key)!;

    this.changePlate(plate, tidyTime(current));
  }

  protected canAddColour(plate: PlateTyping): boolean {
    return plate.lines.length < MAX_LINES;
  }

  protected openColour(plate: PlateTyping): void {
    this.newName.set('');
    this.newMaterial.set('');
    this.addingTo.set(plate.key);
  }

  protected addColour(plate: PlateTyping): void {
    const channel = Math.max(0, ...plate.lines.map((line) => line.colour.channel)) + 1;
    const colour = {
      channel,
      colour_name: this.newName().trim() || null,
      material: this.newMaterial() || null,
    };

    this.changePlate(plate, {
      lines: [...plate.lines, { colour, grams: '', isUsed: true, isAdded: true }],
    });
    this.addingTo.set(null);
  }

  private changeLine(plate: PlateTyping, line: EstimateLine, changes: Partial<EstimateLine>): void {
    this.changePlate(plate, {
      lines: plate.lines.map((one) => (one === line ? { ...one, ...changes } : one)),
    });
  }

  private changePlate(plate: PlateTyping, changes: Partial<PlateTyping>): void {
    this.typing.update((plates) =>
      plates.map((one) => (one.key === plate.key ? { ...one, ...changes } : one)),
    );
  }
}
