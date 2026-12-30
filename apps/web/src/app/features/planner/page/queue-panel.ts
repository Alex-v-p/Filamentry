import { cardFacts, displayedSpools } from '../../../shared/prints/result-form/card-facts';
import { ResultReceipt } from '../../../shared/prints/result-form/result-receipt';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import type { ForecastRow } from '../../../core/api/quick-contracts';
import { createResource } from '../../../core/data/resource';
import { formatDuration } from '../../../core/format/duration';
import { SaveActions } from '../../../core/saves/save-actions';
import { SavedMessages } from '../../../shared/prints/result-form/saved-messages';
import { QueueActions, waitingWords } from '../add-models/queue-actions';
import type { QueueItem } from '../../../core/api/quick-contracts';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import type {
  ResultAction,
  ResultFormInput,
} from '../../../shared/prints/result-form/result-form-types';
import { Button } from '../../../shared/ui/button/button';
import { SubmitFeedback, SubmitFeedbackDirective, SubmitSummary } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { formatWhen } from '../../../shared/ui/numbers/times';
import { EnterFiguresDialog, type EnterFiguresData } from '../figures/enter-figures-dialog';
import { PlateMenus } from '../menus/plate-menus';
import { PlanPageStore } from '../data/plan-page-store';
import { plannerLinks } from '../data/planner-links';
import { PlannerStore } from '../data/planner-store';
import { ProjectChanges } from '../data/project-changes';
import { ChangePlanMenu } from '../menus/change-plan-menu';
import { plateName } from '../plates/plate-row';

type FitPlate = components['schemas']['FitPlateView'];
type Verdict = 'fits' | 'does_not_fit';
interface Card {
  row: ForecastRow;
  title: string;
  demo: boolean;
  plateId?: string;
  name?: string;
  attempt: string | null;
  snapshot?: Pick<ResultFormInput, 'basis' | 'displayed' | 'version'>;
  spools: string[];
  fallback: ReturnType<typeof displayedSpools>;
  pieces: number | null;
}

@Component({
  selector: 'app-queue-panel',
  imports: [
    ResultReceipt,
    Button,
    QueueActions,
    DemoMark,
    RouterLink,
    SubmitFeedbackDirective,
    SubmitSummary,
  ],
  templateUrl: './queue-panel.html',
})
export class QueuePanel {
  private readonly api = inject(ApiClient);
  private readonly forms = inject(PrintResultForms);
  private readonly changes = inject(ProjectChanges);
  private readonly list = inject(PlannerStore).list;
  private readonly saves = inject(SaveActions);
  private readonly surfaces = inject(Surfaces);
  protected readonly menu = inject(ChangePlanMenu);
  protected readonly plan = inject(PlanPageStore).plan;
  protected readonly links = plannerLinks;
  protected readonly formatDuration = formatDuration;
  protected readonly plateMenus = inject(PlateMenus);
  protected formatWhen(value: string): string {
    return (
      formatWhen(value, Date.parse(this.plan.data()!.page.now), {
        style: 'moment',
        withTime: true,
      })?.text ?? 'time unknown'
    );
  }
  protected readonly plateName = plateName;

  private readonly messages = inject(SavedMessages);
  protected readonly forecast = createResource({
    params: () =>
      this.plan.updatedAt() == null
        ? undefined
        : [this.plan.updatedAt(), this.messages.revision(), this.messages.lastSaved()?.version],
    load: () => this.api.get('/api/v1/planner/queue/forecast'),
    keepPrevious: true,
  });

  protected readonly check = createResource({
    params: () => {
      const open = this.plan.data()?.page.open_fit_checks;
      const waiting = this.forecast
        .data()
        ?.rows.some((row) => row.reasons.some((reason) => reason.includes('fit check')));

      return open || waiting
        ? [this.plan.updatedAt(), this.messages.revision(), this.messages.lastSaved()?.version]
        : undefined;
    },
    load: () => this.api.get('/api/v1/planner/fit'),
  });

  // The forecast carries quantities and identity. Read the actual plate and its choices
  // separately so a hold is never displayed as a suggested use.
  private readonly selectedId = computed(() => {
    const queue = this.forecast.data();
    return (
      queue?.rows.find((row) => row.state === 'running')?.run_id ??
      queue?.rows.find((row) => row.state === 'waiting' && row.attempt_id)?.run_id ??
      queue?.next_run_id ??
      queue?.rows.find((row) => row.state === 'waiting' && row.run_id)?.run_id
    );
  });

  private readonly choices = createResource({
    params: () => {
      const run = this.selectedId();
      return run ? { run, basis: this.forecast.data()?.basis } : undefined;
    },
    load: ({ run }) =>
      this.api.get('/api/v1/planner/plates/{run_id}/spools', { path: { run_id: run } }),
  });

  private readonly selectedFacts = cardFacts(() => {
    const run = this.selectedId();
    const queue = this.forecast.data();
    const row = queue?.rows.find((one) => one.run_id === run);
    return run && row && !row.reasons.includes('Waiting for this copy to be saved.')
      ? { run, attempt: row.attempt_id, revision: queue?.basis }
      : undefined;
  });
  private readonly nextFacts = cardFacts(() => {
    const queue = this.forecast.data();
    const run = queue?.next_run_id;
    return run && run !== this.selectedId() ? { run, revision: queue.basis } : undefined;
  });
  protected readonly cards = computed(() => {
    const names = new Map<string, Pick<Card, 'title' | 'demo' | 'plateId' | 'name'>>();
    for (const project of this.list.data()?.items ?? []) {
      for (const plate of project.plates) {
        for (const print of plate.prints) {
          const label = [project.model_name, plate.number, plate.name].filter(Boolean).join(' · ');
          names.set(print.run_id, {
            title: label + (plate.prints.length > 1 ? `, copy ${print.copy_number}` : ''),
            demo: print.is_demo,
            plateId: plate.plate_id,
            name: plate.name ?? undefined,
          });
        }
      }
    }

    const accepted = new Map(this.plan.data()?.rows.map((row) => [row.plate.run_id, row]));
    return (this.forecast.data()?.rows ?? []).map((row): Card => {
      const one = row.run_id ? accepted.get(row.run_id) : undefined;
      const known = row.run_id ? names.get(row.run_id) : undefined;
      const choices = row.run_id === this.selectedId() ? this.choices.data() : undefined;
      const plate = one?.plate ?? choices?.plates.find((p) => p.run_id === row.run_id);
      const snapshot = [this.selectedFacts.data(), this.nextFacts.data()].find(
        (one) => one?.run === row.run_id && (one?.attempt ?? null) === (row.attempt_id ?? null),
      );
      const spools = choices?.groups.map((group) => {
        const picked =
          group.choices.find((s) => s.is_chosen) ?? group.choices.find((s) => s.is_planned);
        return {
          id: picked?.spool.spool_id ?? '',
          label: picked?.spool.label ?? '',
          channel: group.channel,
        };
      });
      const fallback = displayedSpools(
        spools?.length
          ? spools
          : (one?.lines.map((line) => ({
              id: line.spool?.spool_id ?? '',
              label: line.spool?.label ?? '',
              channel: line.channel,
            })) ?? []),
      );
      return {
        fallback,
        row,
        snapshot,
        title: known?.title || (plate ? plateName(plate) : (row.plate_name ?? 'Queued work')),
        demo: row.is_demo ?? plate?.is_demo ?? known?.demo ?? false,
        plateId: row.plate_id ?? plate?.plate_id ?? known?.plateId,
        name: plate?.name ?? known?.name,
        attempt: row.attempt_id === undefined ? (one?.attempt_id ?? null) : row.attempt_id,
        spools: (snapshot?.displayed ?? fallback).spools.filter(Boolean),
        pieces: snapshot?.displayed.pieces ?? (row as ForecastRow).pieces ?? one?.pieces ?? null,
      };
    });
  });

  protected readonly current = computed(() =>
    this.cards().find((card) => card.row.run_id && card.row.run_id === this.selectedId()),
  );

  private readonly contents = createResource({
    params: () => {
      const card = this.current();
      return card?.pieces === null && card.plateId ? card.plateId : undefined;
    },
    load: (plateId) =>
      this.api.get('/api/v1/imports/plates/{plate_id}', { path: { plate_id: plateId } }),
  });

  protected readonly doneText = computed(() => {
    const plate = this.contents.data();
    const count =
      this.current()?.pieces ??
      (plate?.contents_known && plate.contents.length
        ? plate.contents.reduce((sum, item) => sum + item.copies, 0)
        : null);
    return count ? `${count} good ${count === 1 ? 'piece' : 'pieces'}` : 'a good print';
  });

  protected readonly summary = computed(() => {
    const groups = new Map<string, number>();
    for (const row of this.forecast.data()?.rows ?? []) {
      if (row.state === 'waiting') {
        const reason = row.reasons[0] ?? 'Check this plate.';
        groups.set(reason, (groups.get(reason) ?? 0) + 1);
      }
    }
    return [...groups].map(([reason, count]) => waitingWords(count, reason)).join(' · ');
  });

  protected readonly item = computed(() =>
    (this.forecast.data() as { items?: QueueItem[] } | undefined)?.items?.find(
      (item) => item.item_id === this.current()?.row.item_id,
    ),
  );
  protected readonly alsoPrinting = computed(() =>
    this.cards().filter(
      (card) =>
        card !== this.current() &&
        (card.row.state === 'running' || card.row.run_id === this.forecast.data()?.next_run_id),
    ),
  );
  protected readonly others = computed(() =>
    this.cards().filter(
      (card) =>
        card !== this.current() &&
        !this.alsoPrinting().includes(card) &&
        ['ready', 'waiting'].includes(card.row.state),
    ),
  );

  private readonly lastSaved = signal<ForecastRow | null>(null);
  protected readonly savedFit = signal<string | null>(null);
  protected readonly saving = signal(false);
  protected readonly feedback = new SubmitFeedback({
    submit: () => this.intent?.(),
    review: () => this.plan.reload(),
  });
  private intent?: () => Promise<void>;

  protected enter(card: Card, origin: HTMLElement): void {
    this.surfaces.open<EnterFiguresDialog, EnterFiguresData>(EnterFiguresDialog, {
      kind: 'dialog',
      title: 'Enter an estimate',
      origin,
      data: { plateId: card.plateId!, name: card.title },
    });
  }

  protected choose(card: Card, action: ResultAction | 'change', origin: HTMLElement): void {
    if (!this.feedback.busy()) {
      this.intent = () => this.record(card, action, origin);
      void this.feedback.submit();
    }
  }

  private async record(
    card: Card,
    action: ResultAction | 'change',
    origin: HTMLElement,
  ): Promise<void> {
    if (this.lastSaved() === card.row) {
      this.feedback.notice.set('Already saved. Refreshing the queue.');
      this.forecast.reload();
      return;
    }
    const input: ResultFormInput = card.attempt
      ? { use: 'confirm', printId: card.attempt }
      : {
          use: 'log',
          about: { plannedRunId: card.row.run_id!, plateId: card.plateId, name: card.name },
        };

    if (card.snapshot) {
      input.basis = card.snapshot.basis;
      input.version = card.snapshot.version;
      input.displayed = card.snapshot.displayed;
    } else
      input.displayed = {
        ...card.fallback,
        grams: card.attempt ? undefined : card.row.estimate_g,
        pieces: card.pieces,
      };
    const result =
      action === 'change'
        ? await this.forms.open(input, origin)
        : await this.forms.commit(input, action, origin);

    if (result.kind !== 'cancelled' && result.kind !== 'later') {
      this.lastSaved.set(card.row);
      this.changes.changed();
    }
  }

  protected fit(plate: FitPlate, partId: string, answer: Verdict): void {
    if (!this.feedback.busy() && !this.saving()) {
      this.intent = () => this.saveFit(plate, partId, answer);
      void this.feedback.submit();
    }
  }

  private async saveFit(plate: FitPlate, partId: string, answer: Verdict): Promise<void> {
    const body = {
      plates: [
        {
          run_id: plate.plate.run_id,
          parts: [{ part_id: partId, answer }],
          note: plate.note,
          photo_id: plate.photo_id,
        },
      ],
    };
    this.saving.set(true);
    await this.saves.run({
      doing: 'saving the fit',
      notDone: 'Fit wasn’t saved.',
      send: (idempotencyKey) => this.api.post('/api/v1/planner/fit', { body, idempotencyKey }),
      done: () => {
        this.saving.set(false);
        this.changes.changed();
        this.savedFit.set(plate.plate.plate_id);
        return { text: 'Fit saved' };
      },
      refused: (problem) => {
        this.saving.set(false);
        this.feedback.refuse(problem);
        this.feedback.present(false);
      },
    });
  }
}
