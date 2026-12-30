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
  SubmitFieldDirective,
  SubmitSummary,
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
import { KeptRules } from './kept-rules';
import { ExceptionPlate, PlateExceptions } from './plate-exceptions';
import { PlateView, createWhen, durationText } from './plan-words';
import { RULES_FIELDS, RulesValues, rulesRequestOf, rulesValuesOf } from './rules-values';

type SettingsSaved = components['schemas']['SettingsSaved'];

type Preview = components['schemas']['PreviewView'];

/** A plate that gets a switch: it is too long for a night, or has its exception already. */
interface OfferedPlate extends ExceptionPlate {
  isTooLong: boolean;
}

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
    SubmitFieldDirective,
    SubmitSummary,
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

  private readonly exceptions = inject(PlateExceptions);

  private readonly kept = inject(KeptRules);

  protected readonly connection = inject(Connection);

  protected readonly when = createWhen();

  protected readonly duration = durationText;

  protected readonly noPlanWords = noPlanWords;

  protected readonly weekdays = [0, 1, 2, 3, 4];

  protected readonly weekend = [5, 6];

  protected readonly view = computed(() => this.record.view());

  protected readonly fieldsOff = computed(() => (this.connection.isOffline() ? '' : null));

  protected readonly hasNoHours = computed(
    () => !this.view().weekday_hours?.length && !this.view().weekend_hours?.length,
  );

  /** Plates that can never fit between two nights, also once their exception is on. */
  protected readonly longPlates = signal<readonly PlateView[]>([]);

  protected readonly longestSeconds = signal<number | null>(null);

  protected readonly offeredPlates = computed<OfferedPlate[]>(() => {
    const longest = this.longestSeconds();
    const saved = this.exceptions.savedIds();
    const offered = new Map<string, OfferedPlate>();

    for (const plate of this.exceptions.plates()) {
      if (saved.includes(plate.plate_id)) {
        const isTooLong =
          longest !== null && plate.duration_s !== null && plate.duration_s > longest;

        offered.set(plate.plate_id, { ...plate, isTooLong });
      }
    }

    for (const plate of this.longPlates()) {
      offered.set(plate.plate_id, {
        plate_id: plate.plate_id,
        project_id: plate.project_id,
        name: plate.name,
        duration_s: null,
        isTooLong: true,
      });
    }

    return [...offered.values()];
  });

  protected readonly preview = signal<PreviewState>({ kind: 'none' });

  protected readonly editForm = createEditForm<RulesValues, SettingsSaved>({
    id: 'planner-rules',
    fields: RULES_FIELDS,
    whatStays: 'New plans keep using the old ones.',
    record: {
      values: rulesValuesOf(this.record.view(), this.exceptions.savedIds()),
      version: this.record.view().version,
    },
    rules: this.rules(),
    send: ({ values, version, idempotencyKey }) => {
      const body = rulesRequestOf(values, this.record.view(), version!);

      // The exceptions first: the key of the save is the record's, so a look-up that finds it
      // done proves that both are stored.
      return this.saveExceptions(values, idempotencyKey).pipe(
        switchMap(() => this.api.put('/api/v1/planner/settings', { body, idempotencyKey })),
        tap((view) => this.record.accept(view)),
      );
    },
    readStored: () => this.record.read().pipe(map((view) => ({ ...view, event_id: null }))),
    readCurrent: () =>
      this.record.read().pipe(
        map((view) => ({
          values: rulesValuesOf(view, this.exceptions.savedIds()),
          version: view.version,
          changedAt: view.updated_at,
        })),
      ),
    readSaved: (view) => ({
      values: rulesValuesOf(view, this.exceptions.savedIds()),
      version: view.version,
    }),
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

  protected readonly runBusy = this.run.busy;

  constructor() {
    askConflictsInDialog(this.editForm, {
      title: 'These settings changed on another device',
      what: 'The settings',
    });

    effect(() => {
      const view = this.record.view();

      untracked(() =>
        this.editForm.refresh({
          values: rulesValuesOf(view, this.exceptions.savedIds()),
          version: view.version,
          changedAt: view.updated_at,
        }),
      );
    });

    this.set(this.kept.take());

    toObservable(this.editForm.values)
      .pipe(
        tap(() => this.preview.set(this.canPreview() ? { kind: 'busy' } : { kind: 'none' })),
        debounceTime(PREVIEW_DELAY_MS),
        // A newer change drops the answer that is on its way.
        switchMap(() => this.askPreview()),
        takeUntilDestroyed(),
      )
      .subscribe((state) => this.preview.set(state));

    // D5: the page names the plates that are too long without a calculation being asked for.
    if (!this.editForm.values().overnight && !this.editForm.changed()) {
      this.askPreview({ evenUnchanged: true }).pipe(takeUntilDestroyed()).subscribe();
    }
  }

  protected set(change: Partial<RulesValues>): void {
    for (const [name, value] of Object.entries(change)) {
      this.editForm.fields[name as 'overnight']().value.set(value as boolean);
    }
  }

  protected isException(plate: { plate_id: string }): boolean {
    return this.editForm.values().alwaysOvernight.includes(plate.plate_id);
  }

  protected setException(plate: { plate_id: string }, isOn: boolean): void {
    const others = this.editForm.values().alwaysOvernight.filter((id) => id !== plate.plate_id);

    this.editForm.fields
      .alwaysOvernight()
      .value.set(isOn ? [...others, plate.plate_id].sort() : others);
  }

  protected compareNights(): void {
    const values = this.editForm.values();
    const current = this.view();
    const settings = this.editForm.fields().invalid()
      ? null
      : rulesRequestOf(values, current, current.version);
    const isUnsaved = settings !== null && this.editForm.changed();

    this.keepChanges();

    void this.router.navigateByUrl(plannerLinks.nights, { state: { settings, isUnsaved } });
  }

  /** Over the visit to the nights page, without the question about leaving. */
  private keepChanges(): void {
    if (!this.editForm.changed() || this.editForm.saving() || this.editForm.noAnswer()) {
      return;
    }

    const values = this.editForm.values();
    const saved = rulesValuesOf(this.view(), this.exceptions.savedIds());
    const changed = (Object.keys(values) as (keyof RulesValues)[]).filter(
      (key) => JSON.stringify(values[key]) !== JSON.stringify(saved[key]),
    );

    this.kept.keep(Object.fromEntries(changed.map((key) => [key, values[key]])));
    this.editForm.discard();
  }

  private canPreview(): boolean {
    const values = this.editForm.values();
    return (
      !!(values.weekday.length || values.weekend.length) &&
      this.editForm.changed() &&
      !this.editForm.fields().invalid()
    );
  }

  private askPreview({ evenUnchanged = false } = {}): Observable<PreviewState> {
    if (!evenUnchanged && !this.canPreview()) {
      return of({ kind: 'none' });
    }

    const values = this.editForm.values();
    const current = this.view();
    const isSwitchedOff = this.exceptions
      .savedIds()
      .some((id) => !values.alwaysOvernight.includes(id));

    // A preview can only add exceptions, so it would still count the one that was switched off.
    if (isSwitchedOff) {
      return of({ kind: 'failed' });
    }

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
    const before = this.exceptions.savedIds();
    const places = [...this.exceptions.plates(), ...this.longPlates()];
    const changes = new Map(
      places.flatMap((plate) => {
        const isOn = values.alwaysOvernight.includes(plate.plate_id);

        if (isOn === before.includes(plate.plate_id) || plate.project_id === null) {
          return [];
        }

        const change = {
          kind: 'overnight' as const,
          project_id: plate.project_id,
          plate_id: plate.plate_id,
          overnight: isOn ? ('always' as const) : ('as_rules' as const),
        };

        return [[`${plate.project_id} ${plate.plate_id}`, change] as const];
      }),
    );

    if (changes.size === 0) {
      return of(null);
    }

    return this.api
      .patch('/api/v1/planner/draft', {
        body: { changes: [...changes.values()] },
        idempotencyKey: `${idempotencyKey}-draft`,
      })
      .pipe(tap(() => this.exceptions.stored(values.alwaysOvernight)));
  }

  private saved(view: SettingsSaved): void {
    this.record.accept(view);
    this.toasts.success('Rules saved');
    if (!view.weekday_hours?.length && !view.weekend_hours?.length) {
      return;
    }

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
