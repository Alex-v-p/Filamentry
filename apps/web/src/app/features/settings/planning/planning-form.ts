import {
  Component,
  EnvironmentInjector,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { FormField, SchemaFn, validate } from '@angular/forms/signals';
import { Router, RouterLink } from '@angular/router';
import { Observable, map, of, switchMap, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { DemoState } from '../../../core/demo/demo-state';
import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import {
  ChangedElsewhereNote,
  EditFormDirective,
  FieldRefusals,
  HoursField,
  SubmitFieldDirective,
  SubmitSummary,
  SwitchField,
  TimeField,
  askConflictsInDialog,
  createEditForm,
  createImmediateSave,
} from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { MovesFocusOn } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { EstimateReality } from '../../planner/figures/estimate-reality';
import { SectionTitle } from '../section-title';
import { SettingRow } from '../setting-row';
import { shortRange } from './date-words';
import { DatesSection } from './dates-section';
import { NumberField } from './number-field';
import { PlanEffect, namesOfPlates } from './plan-effect';
import { PlanningRecord } from './planning-record';
import {
  PLANNING_FIELDS,
  PlanSwitches,
  PlanningValues,
  SettingsView,
  countChanges,
  requestOf,
  switchesOf,
  valuesOf,
} from './planning-values';
import { awakeMistake, sleepMistake } from './sleep-rules';
import { createUndo } from './undo-settings';

type SettingsSaved = components['schemas']['SettingsSaved'];

const ADDRESS = '/settings/planning';

const MOST_LINES = 4;

const LONGEST_SLEEP_MIN = 16 * 60;

/** Which field of the form a refusal of the server belongs to. */
const SERVER_FIELDS: Readonly<Record<string, keyof PlanningValues>> = {
  weekday_hours: 'weekday',
  weekend_hours: 'weekend',
  sleep_hours: 'sleep',
  finish_later_s: 'finishLaterMin',
  swap_time_s: 'swapMin',
  extra_percent: 'extraPercent',
  extra_g: 'extraGrams',
  weigh_old_after_days: 'oldAfterDays',
};

/** Weekly hours, how plans are made and spare filament, with the bar that saves typed values. */
@Component({
  selector: 'app-planning-form',
  imports: [
    Button,
    ChangedElsewhereNote,
    DatesSection,
    DemoMark,
    EditFormDirective,
    EstimateReality,
    FormField,
    HoursField,
    Icon,
    MovesFocusOn,
    NumberField,
    RouterLink,
    SubmitFieldDirective,
    SubmitSummary,
    SectionTitle,
    SettingRow,
    SwitchField,
    TimeField,
  ],
  templateUrl: './planning-form.html',
  host: { class: 'block' },
})
export class PlanningForm {
  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  private readonly record = inject(PlanningRecord);

  private readonly planEffect = inject(PlanEffect);

  private readonly undo = createUndo();

  private readonly router = inject(Router);

  private readonly environment = inject(EnvironmentInjector);

  protected readonly connection = inject(Connection);

  protected readonly demoState = inject(DemoState);

  protected readonly viewportIsPhone = inject(Viewport).isPhone;

  protected readonly weekdays = [0, 1, 2, 3, 4];

  protected readonly weekend = [5, 6];

  protected readonly view = computed(() => this.record.view());

  protected readonly saved = computed(() => valuesOf(this.view()));

  protected readonly editForm = createEditForm<PlanningValues, SettingsSaved>({
    id: 'settings-planning',
    fields: PLANNING_FIELDS,
    whatStays: 'New plans keep using the old ones.',
    record: { values: valuesOf(this.record.view()), version: this.record.view().version },
    rules: this.rules(),
    send: ({ values, version, idempotencyKey }) =>
      this.whenSwitchesAreSent().pipe(
        switchMap(() => {
          const current = this.record.view();
          const body = requestOf(values, switchesOf(current), current, version!);

          return this.api.put('/api/v1/planner/settings', { body, idempotencyKey });
        }),
        tap((view) => this.record.accept(view)),
      ),
    readStored: (result) =>
      this.record.read().pipe(
        map((view) => ({
          ...view,
          event_id: (result as { event_id?: string | null } | null)?.event_id ?? null,
        })),
      ),
    readCurrent: () => this.record.read().pipe(map((view) => this.currentOf(view))),
    readSaved: (view) => ({ values: valuesOf(view), version: view.version }),
    explain: (problem) => this.explain(problem),
    onSaved: (view) => {
      this.confirmSaved(view);
      void this.planEffect.tell(view);
    },
    whenClosed: {
      name: () => 'Your settings',
      about: 'Settings',
      address: ADDRESS,
      reopen: () => void this.router.navigateByUrl(ADDRESS),
      saved: (view) => this.confirmSaved(view),
    },
  });

  /** Both switches in one queue, so that one never overtakes the other on the same version. */
  protected readonly switches = createImmediateSave<PlanSwitches>({
    id: 'settings-plan-switches',
    name: 'Your settings',
    current: () => switchesOf(this.record.view()),
    version: () => this.record.view().version,
    same: (first, second) =>
      first.overnight === second.overnight && first.avoidNightEnds === second.avoidNightEnds,
    send: (state, idempotencyKey) => {
      const current = this.record.view();
      const body = requestOf(valuesOf(current), state, current, current.version);

      const turnsOvernightOff = current.prints_may_run_overnight && !state.overnight;

      return this.api.put('/api/v1/planner/settings', { body, idempotencyKey }).pipe(
        tap((view) => {
          this.record.accept(view);

          if (turnsOvernightOff && view.plan_effect?.reason === 'prints_at_night') {
            void this.planEffect.tell(view);
          }
        }),
      );
    },
    readNewest: () => this.record.read().pipe(map(switchesOf)),
  });

  /** Fields that save on the server are off without a connection; the banner says why. */
  protected readonly fieldsOff = computed(() => (this.connection.isOffline() ? '' : null));

  /** Plates that are longer than a night allows, while no print may run overnight. */
  protected readonly neverFit = computed(() => namesOfPlates(this.view().never_fit));

  /** The hours can be right while the server refuses them together, such as over dates at home. */
  protected readonly sleepRefusal = computed(
    () => this.editForm.fields.sleep().errors()[0]?.message ?? null,
  );

  protected readonly changes = computed(() =>
    Math.max(1, countChanges(this.saved(), this.editForm.values())),
  );

  protected readonly showsBar = computed(() => this.editForm.changed() || this.editForm.saving());

  protected readonly showsDemoHours = computed(
    () => this.view().hours_owner === 'demo' && this.demoState.showsMarks(),
  );

  /** "A 12.7 g print then reserves 17 g." (D9: rounded up to whole grams). */
  protected readonly fixedExample = computed(() => {
    const { extraPercent, extraGrams } = this.editForm.values();

    if (extraPercent === null || extraGrams === null) {
      return '';
    }

    // Rounded first, so that floating point can't push a whole number up by one.
    const exact = Math.round((12.7 * (1 + extraPercent / 100) + extraGrams) * 1000) / 1000;

    return `A 12.7 g print then reserves ${Math.ceil(exact)} g.`;
  });

  /** "Discard" while a save has no answer: done as soon as the result is known. */
  private readonly discardWanted = signal(false);

  constructor() {
    askConflictsInDialog(this.editForm, {
      title: 'These settings changed on another device',
      what: 'The settings',
    });

    effect(() => {
      const view = this.record.view();

      untracked(() => this.editForm.refresh(this.currentOf(view)));
    });

    effect(() => {
      if (this.discardWanted() && !this.editForm.noAnswer()) {
        untracked(() => {
          this.discardWanted.set(false);
          this.editForm.discard();
        });
      }
    });
  }

  protected discard(): void {
    if (this.editForm.noAnswer()) {
      this.discardWanted.set(true);
    } else {
      this.editForm.discard();
    }
  }

  protected setSwitch(change: Partial<PlanSwitches>): void {
    this.switches.set({ ...this.switches.state(), ...change });
  }

  /**
   * Switches and typed values are one record. If the typed values were stored first, the server
   * would refuse a switch that is on its way. The other way round the form combines both by itself.
   * While the form is saving, the switches are locked like its fields.
   */
  private whenSwitchesAreSent(): Observable<void> {
    const areSent = () => this.switches.status() !== 'saving';

    if (untracked(areSent)) {
      return of(undefined);
    }

    return new Observable<void>((waiting) => {
      // Not tied to the page: the save goes on when the owner leaves it.
      const watching = effect(
        () => {
          if (areSent()) {
            untracked(() => {
              waiting.next();
              waiting.complete();
            });
          }
        },
        { injector: this.environment },
      );

      return () => watching.destroy();
    });
  }

  private currentOf(view: SettingsView) {
    return { values: valuesOf(view), version: view.version, changedAt: view.updated_at };
  }

  private confirmSaved(view: SettingsSaved): void {
    this.record.accept(view);

    const eventId = view.event_id;

    this.toasts.success('Settings saved. New plans use them.', {
      ...(eventId && {
        action: {
          label: 'Undo',
          run: () => this.undo(eventId, () => this.record.read().subscribe()),
        },
      }),
    });
  }

  private rules(): SchemaFn<PlanningValues> {
    const savedSleep = () => this.record.view().sleep_hours;
    const sleepChanged = (from: string | null, to: string | null) =>
      from !== savedSleep().start || to !== savedSleep().end;

    return (path) => {
      for (const group of [path.weekday, path.weekend]) {
        validate(group, ({ value, valueOf }) => {
          const { from, to } = valueOf(path.sleep);

          if (value().length > MOST_LINES) {
            return { kind: 'too-many', message: `Use at most ${MOST_LINES} lines.` };
          }

          if (from === null || to === null || sleepChanged(from, to)) {
            return null;
          }

          const message = awakeMistake(value(), { from, to });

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

        if (from !== null && minutesAsleep(from, to) > LONGEST_SLEEP_MIN) {
          return { kind: 'long', message: 'Sleep at most 16 hours.' };
        }

        if (from === null || !sleepChanged(from, to)) {
          return null;
        }

        const message = sleepMistake(valueOf(path.weekday), valueOf(path.weekend), { from, to });

        return message ? { kind: 'covers', message } : null;
      });
    };
  }

  private explain(problem: ApiProblem): FieldRefusals<PlanningValues> | null {
    const mistakes = problem.fieldErrors.flatMap(({ field }) => {
      const key = SERVER_FIELDS[field.split('.')[0]];

      return key ? [[key, { message: messageOf(problem) }] as const] : [];
    });

    return mistakes.length > 0 ? Object.fromEntries(mistakes) : null;
  }
}

function messageOf({ code, context, detail }: ApiProblem): string {
  const { first_day: firstDay } = context;

  if (code === 'sleep_over_dates' && typeof firstDay === 'string') {
    const day = shortRange(firstDay, firstDay);

    return `Your hours at home on ${day} fall in these sleep hours. Change those first, or choose other times.`;
  }

  return detail;
}

function minutesAsleep(from: string, to: string): number {
  const minutes = (time: string) => {
    const [hours, rest] = time.split(':').map(Number);

    return hours * 60 + rest;
  };
  const length = minutes(to) - minutes(from);

  return length > 0 ? length : length + 24 * 60;
}
