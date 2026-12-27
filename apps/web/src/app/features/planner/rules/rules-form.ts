import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { takeUntilDestroyed, toObservable } from '@angular/core/rxjs-interop';
import { FormField, SchemaFn, validate } from '@angular/forms/signals';
import { Router } from '@angular/router';
import { Observable, catchError, debounceTime, map, of, switchMap, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import {
  ChangedElsewhereNote,
  EditFormDirective,
  HoursField,
  SaveProblem,
  SwitchField,
  TimeField,
  askConflictsInDialog,
  createEditForm,
} from '../../../shared/ui/forms';
import { Toasts } from '../../../shared/ui/toast';
import { DatesSection } from '../../settings/planning/dates-section';
import { NumberField } from '../../settings/planning/number-field';
import { PlanningRecord } from '../../settings/planning/planning-record';
import { awakeMistake, sleepMistake } from '../../settings/planning/sleep-rules';
import { SettingRow } from '../../settings/setting-row';
import { plannerLinks } from '../data/planner-links';
import { CalculationOutcome, noPlanWords } from './calculation-outcome';
import { CalculationRun } from './calculation-run';
import { PlateView, createWhen, durationText, plateName } from './plan-words';
import { RULES_FIELDS, RulesValues, rulesRequestOf, rulesValuesOf } from './rules-values';

type SettingsSaved = components['schemas']['SettingsSaved'];

type Preview = components['schemas']['PreviewView'];

type PreviewState =
  { kind: 'none' } | { kind: 'busy' } | { kind: 'failed' } | { kind: 'found'; view: Preview };

const PREVIEW_DELAY_MS = 500;

@Component({
  selector: 'app-planner-rules-form',
  imports: [
    Button,
    CalculationOutcome,
    ChangedElsewhereNote,
    DatesSection,
    EditFormDirective,
    FormField,
    HoursField,
    Note,
    NumberField,
    SaveProblem,
    SettingRow,
    SwitchField,
    TimeField,
  ],
  templateUrl: './rules-form.html',
  host: { class: 'block' },
})
export class RulesForm {
  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  private readonly router = inject(Router);

  private readonly record = inject(PlanningRecord);

  private readonly run = inject(CalculationRun);

  protected readonly connection = inject(Connection);

  protected readonly when = createWhen();

  protected readonly duration = durationText;

  protected readonly plateName = plateName;

  protected readonly noPlanWords = noPlanWords;

  protected readonly weekdays = [0, 1, 2, 3, 4];

  protected readonly weekend = [5, 6];

  protected readonly view = computed(() => this.record.view());

  protected readonly fieldsOff = computed(() => (this.connection.isOffline() ? '' : null));

  protected readonly hasNoHours = computed(
    () => this.view().weekday_hours === null && this.view().weekend_hours === null,
  );

  /** Plates that can never fit between two nights, also once their exception is on. */
  protected readonly longPlates = signal<readonly PlateView[]>([]);

  protected readonly longestSeconds = signal<number | null>(null);

  protected readonly preview = signal<PreviewState>({ kind: 'none' });

  protected readonly editForm = createEditForm<RulesValues, SettingsSaved>({
    id: 'planner-rules',
    fields: RULES_FIELDS,
    whatStays: 'New plans keep using the old ones.',
    record: { values: rulesValuesOf(this.record.view()), version: this.record.view().version },
    rules: this.rules(),
    send: ({ values, version, idempotencyKey }) => {
      const body = rulesRequestOf(values, this.record.view(), version!);

      return this.api.put('/api/v1/planner/settings', { body, idempotencyKey }).pipe(
        tap((view) => this.record.accept(view)),
        switchMap((view) => this.saveExceptions(values, idempotencyKey).pipe(map(() => view))),
      );
    },
    readStored: () => this.record.read().pipe(map((view) => ({ ...view, event_id: null }))),
    readCurrent: () =>
      this.record.read().pipe(
        map((view) => ({
          values: rulesValuesOf(view),
          version: view.version,
          changedAt: view.updated_at,
        })),
      ),
    readSaved: (view) => ({ values: rulesValuesOf(view), version: view.version }),
    explain: () => null,
    onSaved: (view) => this.saved(view),
    whenClosed: {
      name: () => 'Your rules',
      about: 'Settings',
      address: plannerLinks.rules,
      reopen: () => void this.router.navigateByUrl(plannerLinks.rules),
      saved: () => this.toasts.success('Rules saved'),
    },
  });

  protected readonly canSave = computed(
    () => this.editForm.changed() && !this.connection.isOffline() && !this.run.busy(),
  );

  constructor() {
    askConflictsInDialog(this.editForm, {
      title: 'These settings changed on another device',
      what: 'The settings',
    });

    effect(() => {
      const view = this.record.view();

      untracked(() =>
        this.editForm.refresh({
          values: rulesValuesOf(view),
          version: view.version,
          changedAt: view.updated_at,
        }),
      );
    });

    toObservable(this.editForm.values)
      .pipe(
        tap(() => this.preview.set(this.canPreview() ? { kind: 'busy' } : { kind: 'none' })),
        debounceTime(PREVIEW_DELAY_MS),
        // A newer change drops the answer that is on its way.
        switchMap(() => this.askPreview()),
        takeUntilDestroyed(),
      )
      .subscribe((state) => this.preview.set(state));
  }

  protected set(change: Partial<RulesValues>): void {
    for (const [name, value] of Object.entries(change)) {
      this.editForm.fields[name as 'overnight']().value.set(value as boolean);
    }
  }

  protected isException(plate: PlateView): boolean {
    return this.editForm.values().alwaysOvernight.includes(plate.plate_id);
  }

  protected setException(plate: PlateView, isOn: boolean): void {
    const others = this.editForm.values().alwaysOvernight.filter((id) => id !== plate.plate_id);

    this.editForm.fields
      .alwaysOvernight()
      .value.set(isOn ? [...others, plate.plate_id] : others);
  }

  protected compareNights(): void {
    const values = this.editForm.values();
    const current = this.view();
    const settings = this.editForm.fields().invalid()
      ? null
      : rulesRequestOf(values, current, current.version);

    void this.router.navigateByUrl(plannerLinks.nights, { state: { settings } });
  }

  private canPreview(): boolean {
    return this.editForm.changed() && !this.editForm.fields().invalid();
  }

  private askPreview(): Observable<PreviewState> {
    if (!this.canPreview()) {
      return of({ kind: 'none' });
    }

    const values = this.editForm.values();
    const current = this.view();
    const change = {
      kind: 'rules' as const,
      settings: rulesRequestOf(values, current, current.version),
      always_overnight_plate_ids: [...values.alwaysOvernight],
    };

    return this.api.post('/api/v1/planner/previews', { body: { change } }).pipe(
      tap((view) => this.rememberLongPlates(view)),
      map((view): PreviewState => ({ kind: 'found', view })),
      catchError(() => of<PreviewState>({ kind: 'failed' })),
    );
  }

  private rememberLongPlates(view: Preview): void {
    if (view.longest_between_nights_s !== null) {
      this.longestSeconds.set(view.longest_between_nights_s);
    }

    const known = new Map(
      this.longPlates()
        .filter((plate) => this.isException(plate))
        .map((plate) => [plate.plate_id, plate]),
    );

    for (const plate of view.too_long_for_a_day) {
      known.set(plate.plate_id, plate);
    }

    this.longPlates.set([...known.values()]);
  }

  /**
   * The exception belongs to the plate in its project; the server keeps it in the draft, which the
   * calculation that follows counts.
   */
  private saveExceptions(values: RulesValues, idempotencyKey: string): Observable<unknown> {
    const changes = this.longPlates().flatMap((plate) =>
      values.alwaysOvernight.includes(plate.plate_id) && plate.project_id !== null
        ? [
            {
              kind: 'overnight' as const,
              project_id: plate.project_id,
              plate_id: plate.plate_id,
              overnight: 'always' as const,
            },
          ]
        : [],
    );

    if (changes.length === 0) {
      return of(null);
    }

    return this.api.patch('/api/v1/planner/draft', {
      body: { changes },
      idempotencyKey: `${idempotencyKey}-draft`,
    });
  }

  private saved(view: SettingsSaved): void {
    this.record.accept(view);
    this.toasts.success('Rules saved');

    this.run.start((idempotencyKey) =>
      this.api.post('/api/v1/planner/calculations', { body: { cause: 'rules' }, idempotencyKey }),
    );
  }

  private rules(): SchemaFn<RulesValues> {
    return (path) => {
      for (const group of [path.weekday, path.weekend]) {
        validate(group, ({ value, valueOf }) => {
          const { from, to } = valueOf(path.sleep);
          const message = from && to ? awakeMistake(value(), { from, to }) : null;

          return message ? { kind: 'asleep', message } : null;
        });
      }

      validate(path.sleep.from, ({ value }) =>
        value() === null ? { kind: 'required', message: 'Enter a time.' } : null,
      );

      validate(path.sleep.to, ({ value, valueOf }) => {
        const from = valueOf(path.sleep.from);
        const to = value();

        if (to === null) {
          return { kind: 'required', message: 'Enter a time.' };
        }

        if (from === to) {
          return { kind: 'same', message: 'Start and end are the same.' };
        }

        const message = from
          ? sleepMistake(valueOf(path.weekday), valueOf(path.weekend), { from, to })
          : null;

        return message ? { kind: 'covers', message } : null;
      });
    };
  }
}
