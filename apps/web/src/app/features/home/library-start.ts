import { cardFacts, displayedSpools } from '../../shared/prints/result-form/card-facts';
import { ResultReceipt } from '../../shared/prints/result-form/result-receipt';
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { timeout } from 'rxjs';

import type { ForecastRow } from '../../core/api/quick-contracts';
import { ApiClient } from '../../core/api/api-client';
import { keepFresh } from '../../core/data/freshness';
import { createResource } from '../../core/data/resource';
import { Clock } from '../../core/format/clock';
import { formatDuration } from '../../core/format/duration';
import { formatTime } from '../../core/format/instant';
import { SaveActions } from '../../core/saves/save-actions';
import { Connection } from '../../core/shell/connection';
import { plannedName } from '../../shared/prints/result-form/planned-words';
import { PrintResultForms } from '../../shared/prints/result-form/print-result-forms';
import { QuickPrintActions } from '../../shared/prints/result-form/quick-print-actions';
import { QuickResultCard } from '../../shared/prints/result-form/quick-result-port';
import type {
  ResultAction,
  ResultFormInput,
  ResultFormOutcome,
  UndoRef,
} from '../../shared/prints/result-form/result-form-types';
import { SavedMessages } from '../../shared/prints/result-form/saved-messages';
import { grams, printName } from '../../shared/prints/result-form/words';
import { Button } from '../../shared/ui/button/button';
import { Icon } from '../../shared/ui/icon/icon';
import { DemoMark } from '../../shared/ui/numbers/demo-mark';
import { Surfaces } from '../../shared/ui/surface';
import { keepFocusNear } from '../../shared/ui/surface/focus-return';
import { AddFilesButton } from '../../shared/adding/add-files-button';
import { UploadTransfers } from '../../shared/adding/upload-transfers';
import { alertLinks } from '../alerts/data/alert-links';
import { openAddSpoolDrawer } from '../filament/add/add-spool-drawer';
import { openWeighDrawer } from '../filament/weigh/weigh-drawer';
import { libraryLinks } from '../library/data/library-links';
import { plannerLinks } from '../planner/data/planner-links';
import { plateName } from '../planner/edit/plate-words';
import { printerLinks } from '../printer/printer-links';
import { type Print, printerSituation } from './printer-situation';
import { receiptUsage } from './receipt-usage';

const PRINTER_REFRESH_MS = 5_000;
const READ_TIMEOUT_MS = 10_000;

@Component({
  selector: 'app-library-start',
  imports: [
    ResultReceipt,
    AddFilesButton,
    Button,
    DemoMark,
    Icon,
    NgTemplateOutlet,
    QuickPrintActions,
    QuickResultCard,
    RouterLink,
    UploadTransfers,
  ],
  host: { class: 'block mb-5' },
  templateUrl: './library-start.html',
})
export class LibraryStart {
  private readonly api = inject(ApiClient);
  private readonly connection = inject(Connection);
  private readonly forms = inject(PrintResultForms);
  private readonly savedMessages = inject(SavedMessages);
  private readonly saves = inject(SaveActions);
  private readonly clock = inject(Clock);
  private readonly surfaces = inject(Surfaces);

  protected readonly library = libraryLinks;
  protected readonly printerLink = printerLinks.printer;
  protected readonly plannerLink = plannerLinks.plan;
  protected readonly offline = this.connection.isOffline;

  private readonly printer = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/printer/page').pipe(timeout(READ_TIMEOUT_MS)),
  });

  protected readonly startNotice = signal<string | null>(null);
  protected readonly forecast = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/planner/queue/forecast').pipe(timeout(READ_TIMEOUT_MS)),
  });

  private readonly weigh = createResource({
    params: () => true,
    load: () => this.api.get('/api/v1/filament/weigh/next').pipe(timeout(READ_TIMEOUT_MS)),
  });

  private readonly stock = createResource({
    // No suggestion can mean all the spools are up to date.
    params: () => (this.weigh.data()?.spool === null ? true : undefined),
    load: () => this.api.get('/api/v1/filament').pipe(timeout(READ_TIMEOUT_MS)),
  });

  private readonly attention = createResource({
    params: () => true,
    load: () =>
      this.api
        .get('/api/v1/alerts', { query: { to_look_at: true, limit: 20 } })
        .pipe(timeout(READ_TIMEOUT_MS)),
  });

  private readonly lastSave = signal<{ printId: string; undo: UndoRef | null } | null>(null);

  private readonly recorded = createResource({
    params: () => this.lastSave()?.printId,
    load: (attempt_id) =>
      this.api
        .get('/api/v1/printer/attempts/{attempt_id}', { path: { attempt_id } })
        .pipe(timeout(READ_TIMEOUT_MS)),
  });

  protected readonly situation = computed(() => {
    const page = this.printer.data();
    const seen = this.printer.updatedAt();
    const isOld = seen !== null && this.clock.now() - seen >= READ_TIMEOUT_MS;

    return printerSituation(page, this.offline() || isOld || this.printer.problem() !== null);
  });

  protected readonly alert = computed(() =>
    this.offline() || this.attention.problem()
      ? null
      : this.attention
          .data()
          ?.items.find(
            (alert) =>
              alert.severity !== 'info' && !['folders', 'filament', 'hours'].includes(alert.kind),
          ),
  );

  protected readonly resultInput = computed<ResultFormInput | undefined>(() => {
    const situation = this.situation();

    return situation?.action === 'log' && situation.print
      ? { use: 'confirm', printId: situation.print.id }
      : undefined;
  });

  protected readonly resultFacts = createResource({
    params: () => {
      const input = this.resultInput();

      return input?.use === 'confirm' ? input.printId : undefined;
    },
    load: (attempt_id) =>
      this.api
        .get('/api/v1/printer/attempts/{attempt_id}/form', { path: { attempt_id } })
        .pipe(timeout(READ_TIMEOUT_MS)),
  });

  protected readonly manualPrints = computed(() => {
    const recorded = this.recorded.data();
    const waiting = this.printer.data()?.needs_you_print;
    const candidates = [recorded?.id === this.lastSave()?.printId ? recorded : null, waiting];

    const active =
      (this.printer.data() as { active_manual?: Print[] } | undefined)?.active_manual ?? [];
    return [
      ...new Map(
        [...candidates, ...active]
          .filter(
            (print): print is Print =>
              !!print && print.origin === 'manual' && print.state === 'running',
          )
          .map((print) => [print.id, print]),
      ).values(),
    ];
  });
  protected readonly manualPrint = computed(() => this.manualPrints()[0]);

  protected readonly receipt = computed(() => {
    const saved = this.lastSave();
    const print = this.recorded.data();

    return saved && print?.id === saved.printId && print.state !== 'running' ? print : null;
  });

  protected readonly lastSavedPrintId = computed(() => this.lastSave()?.printId);

  protected readonly undoId = computed(() => {
    const undo = this.lastSave()?.undo;

    return undo?.kind === 'printer' ? undo.id : null;
  });

  protected readonly waiting = computed(() => this.forecast.data()?.waiting ?? 0);

  private readonly nextRunId = computed(() => {
    const forecast = this.forecast.data();

    return forecast ? forecast.next_run_id : this.printer.data()?.next_in_plan?.planned_run_id;
  });

  private readonly nextFacts = createResource({
    params: () => {
      const runId = this.nextRunId();

      const row = this.forecast.data()?.rows.find((item) => item.run_id === runId);
      // Start facts only exist for scheduled plates. An unscheduled copy has its own forecast.
      return runId &&
        row?.reserved_g != null &&
        this.printer.data()?.next_in_plan?.planned_run_id !== runId
        ? runId
        : undefined;
    },
    load: (run_id) =>
      this.api
        .get('/api/v1/planner/runs/{run_id}/started', { path: { run_id } })
        .pipe(timeout(READ_TIMEOUT_MS)),
  });

  private readonly plateFacts = cardFacts(() => {
    const run = this.nextRunId();
    return run && this.manualPrint()?.planned_run_id !== run
      ? { run, revision: this.forecast.data()?.basis }
      : undefined;
  });
  protected readonly next = computed(() => {
    const runId = this.nextRunId();

    if (!runId || this.manualPrint()?.planned_run_id === runId) {
      return null;
    }

    const row = this.forecast.data()?.rows.find((item) => item.run_id === runId);
    const planned = this.printer.data()?.next_in_plan;
    const plate = planned?.planned_run_id === runId ? planned : null;
    const facts = this.nextFacts.data();
    const detail = facts?.plate.run_id === runId ? facts : null;
    const fallback = displayedSpools(
      plate
        ? plate.lines.map((line) => ({
            id: line.spool_id ?? '',
            label: line.spool_label ?? '',
            channel: line.channel,
          }))
        : (detail?.spools
            .filter((line) => line.is_planned)
            .map((line) => ({
              id: line.spool.spool_id,
              label: line.spool.label,
              channel: line.channel,
            })) ?? []),
    );
    const snapshot = this.plateFacts.data();
    const seen = snapshot?.run === runId ? snapshot : null;
    const spools = (seen?.displayed ?? fallback).spools.filter(Boolean);
    const amount = seen ? seen.displayed.grams : row?.estimate_g;
    const pieces = (row as ForecastRow | undefined)?.pieces;
    const duration = formatDuration(row?.duration_s ?? detail?.duration_s);

    return {
      runId,
      plateId: row?.plate_id ?? plate?.plate_id ?? detail?.plate.plate_id,
      name: plate
        ? plannedName(plate)
        : detail
          ? plateName(detail.plate)
          : (row?.plate_name ?? 'Next plate'),
      copy: row?.copy_number ?? plate?.copy_number ?? detail?.plate.copy_number,
      demo: row?.is_demo ?? plate?.is_demo ?? detail?.plate.is_demo ?? false,
      basis: seen?.basis,
      displayed: seen?.displayed ?? {
        ...fallback,
        grams: row?.estimate_g,
        ...(pieces == null ? {} : { pieces }),
      },
      material: spools.length > 0 ? spools.join(', ') : 'Spool unknown',
      estimate: amount != null ? `≈${grams(amount)}` : 'Grams unknown',
      duration: duration ? `≈${duration}` : 'Time unknown',
    };
  });

  protected readonly addsSpool = computed(
    () =>
      this.weigh.data()?.spool === null &&
      !this.stock.problem() &&
      this.stock.data()?.spools_in_use === 0,
  );

  protected readonly printName = printName;
  protected readonly receiptUsage = receiptUsage;
  protected readonly formatTime = formatTime;
  protected readonly marking = signal<ResultAction | null>(null);
  protected readonly undoing = signal(false);

  constructor() {
    keepFresh(this.printer, { everyMs: PRINTER_REFRESH_MS });
    keepFresh(this.forecast);
    keepFresh(this.nextFacts);
    keepFresh(this.attention, { everyMs: PRINTER_REFRESH_MS });
    keepFresh(this.weigh);
    keepFresh(this.stock);
    keepFresh(this.recorded);

    effect(() => {
      if (this.connection.restored() > 0) {
        untracked(() => this.refresh());
      }
    });

    effect(() => {
      if (this.savedMessages.revision() > 0) {
        untracked(() => {
          this.lastSave.set(null);
          this.refresh();
        });
      }
    });
  }

  protected checkPrinter(origin?: HTMLElement): void {
    if (origin) {
      keepFocusNear(origin, '[data-library-log]');
    }

    this.printer.reload();
    this.attention.reload();
  }

  protected knownGood(print: Print): number | null {
    if (!print.contents_known || print.contents.some((part) => part.good === null)) {
      return null;
    }

    return print.contents.reduce((sum, part) => sum + (part.good ?? 0), 0);
  }

  protected alertLink(id: string): string {
    return alertLinks.review(id);
  }

  protected openResult(input: ResultFormInput, origin: HTMLElement): void {
    void this.forms.open(input, origin).then((outcome) => this.completed(outcome));
  }

  protected async record(
    action: ResultAction,
    origin: HTMLElement,
    subject: {
      runId: string;
      plateId?: string;
      basis?: string;
      displayed?: ResultFormInput['displayed'];
    },
  ): Promise<void> {
    if (this.marking()) {
      return;
    }

    const input: ResultFormInput = {
      use: 'log',
      displayed: subject.displayed,
      ...(subject.basis ? { basis: subject.basis } : {}),
      about: {
        plannedRunId: subject.runId,
        ...(subject.plateId ? { plateId: subject.plateId } : {}),
      },
    };

    this.marking.set(action);
    keepFocusNear(origin, '[data-library-log]');

    try {
      const outcome = await this.forms.commit(input, action, origin);
      this.completed(outcome);
    } finally {
      this.marking.set(null);
    }
  }

  protected completed(outcome: ResultFormOutcome): void {
    this.startNotice.set(outcome.notice ?? null);
    if (outcome.kind === 'saved' || outcome.kind === 'merged' || outcome.kind === 'not-counted') {
      this.lastSave.set({ printId: outcome.printId, undo: outcome.undo ?? null });
      this.refresh();
    }
  }

  protected undoPrint(origin: HTMLElement): void {
    const undoId = this.undoId();

    if (!undoId || this.undoing()) {
      return;
    }

    this.undoing.set(true);
    keepFocusNear(origin, '[data-library-log]');

    void this.saves
      .run({
        doing: 'undoing the print change',
        notDone: 'Couldn’t undo the print change.',
        about: origin,
        send: (idempotencyKey) =>
          this.api.post('/api/v1/printer/undo', { body: { undo_id: undoId }, idempotencyKey }),
        done: () => {
          if (this.undoId() === undoId) {
            this.lastSave.set(null);
          }

          this.refresh();

          return { text: 'Print change undone' };
        },
      })
      .finally(() => this.undoing.set(false));
  }

  protected weighOrAdd(origin: HTMLElement): void {
    origin.focus();

    const drawer = this.addsSpool()
      ? openAddSpoolDrawer(this.surfaces, { name: '' })
      : openWeighDrawer(this.surfaces, { spoolId: this.weigh.data()?.spool?.id ?? null });

    void drawer.closed.then(() => {
      this.weigh.reload();
      this.stock.reload();
    });
  }

  private refresh(): void {
    this.checkPrinter();
    this.forecast.reload();
    this.nextFacts.reload();
    this.weigh.reload();
    this.stock.reload();
    if (this.recorded.data()?.id === this.lastSave()?.printId) {
      this.recorded.reload();
    }
    this.resultFacts.reload();
  }
}
