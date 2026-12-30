import {
  Component,
  Injector,
  afterNextRender,
  computed,
  effect,
  inject,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { FormField } from '@angular/forms/signals';
import { catchError, firstValueFrom, map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { randomId } from '../../../core/api/random-id';
import { createResource } from '../../../core/data/resource';
import { Clock } from '../../../core/format/clock';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { Button } from '../../../shared/ui/button/button';
import {
  DateField,
  EditFormDirective,
  SubmitFieldDirective,
  SubmitSummary,
  TimeField,
  localMoment,
} from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { AddedSpool, openAddSpoolDrawer } from '../add/add-spool-drawer';
import { FilamentStore } from '../data/filament-store';
import type { SlotAddress } from '../data/filament-types';
import { SpoolChanges } from '../forms/spool-changes';
import { PickedSpool, SpoolPicker } from '../picker/spool-picker';
import { findRows, offeredRows, slotDetail } from '../picker/spool-options';
import { FilamentDot } from '../../../shared/ui/filament';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { onSpoolText } from '../text/amount-text';
import { UndoFilamentEntry } from '../weigh/undo-entry';
import { lateSwapQuestion } from './late-swap-question';
import { openSlotReviews } from './slot-reviews';
import { createSlotForm, slotRequest, type SlotValues } from './slot-form';
import { createSlotPreview } from './slot-preview';
import { printNotes, stayingNotes } from './slot-notes';
import { SinceWhen, earlierInstant } from './slot-since';
import type { SlotChangeRequest, SlotChanged } from './slot-types';
import { momentWords, savedSlotText, shortMoment, slotName, slotTitle } from './slot-words';

export interface SlotDrawerData {
  slot: SlotAddress;
  detailed?: boolean;
}

/** "Change a slot" (H8, H9, H27). */
@Component({
  selector: 'app-slot-drawer',
  imports: [
    Button,
    DateField,
    EditFormDirective,
    FormField,
    FilamentDot,
    Icon,
    SpoolPicker,
    SubmitFieldDirective,
    SubmitSummary,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    TimeField,
  ],
  templateUrl: './slot-drawer.html',
})
export class SlotDrawer {
  protected readonly surface = injectSurface<SlotDrawerData>();

  private readonly api = inject(ApiClient);

  private readonly clock = inject(Clock);

  private readonly injector = inject(Injector);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly store = inject(FilamentStore);

  private readonly changes = inject(SpoolChanges);

  private readonly undo = inject(UndoFilamentEntry);
  private readonly printForms = inject(PrintResultForms);

  private readonly slot = this.surface.data.slot;

  /** For an add from this drawer's picker, see `SpoolAsker`. */
  private readonly askerKey = randomId();

  protected readonly slotWords = slotName(this.slot).toLowerCase();

  protected readonly slots = this.store.slots;
  protected readonly slotsProblem = this.store.slotsProblem;
  protected readonly detailed = signal(this.surface.data.detailed ?? false);
  protected readonly typed = signal('');
  protected readonly receipt = signal<{
    text: string;
    changed: SlotChanged;
    evidence: string | null;
  } | null>(null);

  protected readonly place = computed(() => {
    const slots = this.slots();

    if (!slots) {
      return null;
    }

    return this.slot === 'holder'
      ? slots.holder
      : (slots.slots.find((place) => place.channel === this.slot) ?? null);
  });

  protected readonly heading = computed(() => {
    const place = this.place();

    return place ? slotTitle(place) : null;
  });

  protected readonly offers = computed(() => (this.slots()?.source === 'demo' ? 'demo' : 'own'));

  /** Rules can read the last preview while the form is being created. */
  private readonly preview = createSlotPreview(computed(() => this.previewRequest()));
  private readonly rejectedBasis = signal<string | null>(null);

  protected readonly form = createSlotForm({
    slot: this.slot,
    now: () => this.slots()?.now ?? null,
    lastChange: (selection) => this.lastChange(selection),
    needsMove: () => this.detailed() && !!this.preview.answer()?.leaves,
    rejectedBasis: this.rejectedBasis,
    slotsChanged: () => {
      this.rejectedBasis.set(this.values().basis);
      this.preview.forget();
      this.reloadSlots();
      this.preview.refresh();
    },
    send: (body, idempotencyKey) =>
      this.api.put('/api/v1/filament/slots', { body, idempotencyKey }),
    reopen: () => openSlotDrawer(this.surfaces, { slot: this.slot, detailed: this.detailed() }),
    saved: (changed) => this.stored(changed),
  });

  protected readonly values = this.form.values;

  /** What was sent may not change under it. */
  protected readonly locked = computed(() => this.form.saving() || this.form.noAnswer());

  private readonly editForm = viewChild(EditFormDirective);

  private readonly stock = createResource({
    params: () => (this.detailed() || this.receipt() ? undefined : true),
    load: () => this.api.get('/api/v1/filament'),
  });

  protected readonly stockState = this.stock.status;

  protected readonly quickOptions = computed(() => {
    const board = this.slots();
    const current = this.place();
    if (!board || !current) {
      return [];
    }

    const places = [...board.slots, board.holder];
    const colour = current.colour_note ?? current.spool?.colour_name;
    const rows = findRows(offeredRows(this.stock.data()?.items ?? [], this.offers()), this.typed());
    const matches = (row: (typeof rows)[number]) =>
      Number(!!colour && row.spool.colour_name?.toLowerCase() === colour.toLowerCase());

    return [...rows]
      .sort(
        (a, b) =>
          matches(b) - matches(a) ||
          (b.last_weighing?.measured_at ?? '').localeCompare(a.last_weighing?.measured_at ?? ''),
      )
      .map((row) => {
        const from = places.find((place) => place !== current && place.spool?.id === row.spool.id);
        const label = row.spool.label;
        const when = this.values().when;
        const action =
          when === 'now' ? 'put in now' : when === 'unknown' ? 'time unknown' : 'put in earlier';

        return {
          spool: row.spool,
          move: !!from,
          label: from
            ? `Move ${label} here and empty ${slotName(from.channel ?? 'holder').toLowerCase()}`
            : `${label} · ${action}`,
          detail: slotDetail(row, true),
          unknownWeight: row.amount.net_g === null,
        };
      });
  });

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() && !this.receipt()
      ? 'You haven’t saved this slot.'
      : null,
  );

  /** What is in the slot now, for the lines on top. */
  protected readonly current = computed(() => {
    const place = this.place();

    if (!place?.spool) {
      return null;
    }

    const row = this.store.list.data()?.items.find((item) => item.spool.id === place.spool!.id);
    const amount = place.amount && onSpoolText(place.amount);
    const left = amount && place.amount!.net_g !== null ? `${amount} left` : amount;
    const running = row?.is_before_running_print ? ' before the print running now' : '';

    return {
      spool: place.spool,
      since: place.since ? this.sinceText(place.since) : null,
      detail: `${place.spool.material ?? 'Material unknown'}, ${left ?? 'Unknown'}${running}`,
    };
  });

  /** The chosen spool is in another slot. */
  protected readonly taken = computed(() => {
    const leaves = this.preview.answer()?.leaves;

    if (!leaves || this.values().content !== 'spool') {
      return null;
    }

    const other = leaves.channel === null ? 'holder' : leaves.channel;
    const name = this.values().spoolName;
    const reports =
      this.slots()?.active_is_fresh && this.slots()?.active_channel === leaves.channel;
    const also = reports
      ? ` The printer also reports that ${slotName(other).toLowerCase()} is in use, so check ` +
        'the label on the spool.'
      : '';

    return {
      title: `${name} is already in ${slotName(other).toLowerCase()}`,
      text: `A spool can only be in one slot.${also}`,
      pickOther: `Pick another spool for ${this.slotWords}`,
      move: `Move ${name} to ${this.slotWords}`,
      emptied: `${slotName(other)} becomes empty`,
    };
  });

  /** "Earlier" without a time that can be used: what the prints do then isn't known yet. */
  private readonly lacksTime = computed(() => {
    const { when, day, time } = this.values();
    const hasMistake = this.form.fields.time().errors().length > 0;

    return when === 'earlier' && (earlierInstant(day, time) === null || hasMistake);
  });

  protected readonly notes = computed(() => {
    const preview = this.preview.answer();

    if (this.lacksTime() || !preview) {
      return [];
    }

    const { when, day, time } = this.values();
    const since = when === 'earlier' ? earlierInstant(day, time) : (this.slots()?.now ?? null);

    return [
      ...printNotes(preview.prints, this.slotWords, since),
      ...stayingNotes(preview.confirmed_prints_that_stay),
    ];
  });

  protected readonly today = computed(() => {
    const now = this.slots()?.now;

    return now ? localMoment(Date.parse(now)).day : null;
  });

  constructor() {
    this.store.watchSlots();

    this.forgetRefusal();
    this.readAgainWhenRefused();

    effect(() => {
      const printerId = this.slots()?.printer_id;

      if (printerId && !this.locked() && this.values().content === null) {
        untracked(() => this.form.fields.printerId().value.set(printerId));
      }
    });
  }

  /** What the server refused is no longer said once something else is chosen. */
  private forgetRefusal(): void {
    const chosen = computed(() => {
      const { content, spoolId, move, when, day, time } = this.values();

      return JSON.stringify([content, spoolId, move, when, day, time]);
    });

    let chosenBefore = untracked(chosen);

    effect(() => {
      const chosenNow = chosen();

      if (chosenNow !== chosenBefore) {
        chosenBefore = chosenNow;
        // A save without an answer keeps its values locked, so only a refusal gets here.
        untracked(() => this.form.dismissQuestion());
      }
    });
  }

  /** Another device may have moved the spool, and only a new preview offers to move it here. */
  private readAgainWhenRefused(): void {
    effect(() => {
      if (this.form.problem()) {
        untracked(() => {
          this.store.reload();
          this.preview.refresh();
        });
      }
    });
  }

  /** Null while there is nothing to ask about. */
  private previewRequest(): SlotChangeRequest | null {
    if (!this.detailed()) {
      return null;
    }

    const printerId = this.slots()?.printer_id ?? null;
    // Where the spool is now doesn't depend on the time, so it is asked also before there is
    // one. Otherwise "already in slot 1" and the answer to it would go away meanwhile.
    const when = this.lacksTime() ? 'now' : this.values().when;

    return slotRequest({ ...this.values(), when, printerId, move: 'move' }, this.slot);
  }

  private sinceText(since: string): string {
    return momentWords(since, this.nowMs());
  }

  /** Slots go by the clock of the printer source, which the server's "now" is on. */
  private nowMs(): number {
    const now = this.slots()?.now;

    return now ? Date.parse(now) : this.clock.now();
  }

  private lastChange({ content, spoolId }: Pick<SlotValues, 'content' | 'spoolId'>): string | null {
    const leaves = this.preview.answer()?.leaves;
    const slots = this.slots();
    const other = leaves
      ? [...(slots?.slots ?? []), ...(slots ? [slots.holder] : [])].find(
          (place) => place.slot_kind === leaves.slot_kind && place.channel === leaves.channel,
        )
      : null;
    const place = this.place();
    const sameContent = place?.content === content && (place.spool?.id ?? null) === spoolId;
    const changes = [sameContent ? null : place?.since, other?.since].filter(
      (since): since is string => !!since,
    );

    return changes.sort().at(-1) ?? null;
  }

  protected readonly pendingCode = computed(
    () => this.quickOptions().find((one) => one.spool.id === this.values().spoolId)?.spool.code,
  );
  protected picked(choice: PickedSpool, move = false): void {
    // Also from a list that was opened before the save.
    if (this.locked()) {
      return;
    }

    const fields = this.form.fields;
    this.preview.forget();
    this.takeSnapshot();

    fields.content().value.set(choice.kind);
    fields.spoolId().value.set(choice.kind === 'spool' ? choice.spool.id : null);
    fields.spoolName().value.set(choice.kind === 'spool' ? choice.spool.label : '');
    fields.move().value.set(move ? 'move' : null);
    this.clearChoiceFeedback();
  }

  private clearChoiceFeedback(): void {
    const feedback = this.editForm()?.submission;
    if (feedback) {
      feedback.corrected('content');
      feedback.corrected('spoolId');
      feedback.corrected('move');
      feedback.announcement.set('');
    }
  }

  protected placeNow(choice: PickedSpool, move = false): void {
    if (this.locked()) {
      return;
    }

    this.picked(choice, move);
    this.save();
  }

  private takeSnapshot(): void {
    const board = this.slots();

    if (board) {
      if (board.basis && board.basis === this.rejectedBasis()) {
        this.reloadSlots();
      }

      this.form.fields.printerId().value.set(board.printer_id);
      this.form.fields.basis().value.set(board.basis ?? null);
    }
  }

  protected retryStock(): void {
    this.stock.reload();
  }

  protected reloadSlots(): void {
    this.store.reload();
  }

  protected reviewMessage(changed: SlotChanged): string {
    const [first] = changed.confirmed_prints;
    const count = new Set(changed.confirmed_prints.map((print) => print.attempt_id)).size;
    const spool = first.from_spool.label;

    return count === 1
      ? `1 print may have used a different spool. It’s still linked to ${spool}.`
      : `${count} prints may have used a different spool.`;
  }

  protected addSpool(name: string): void {
    openAddSpoolDrawer(this.surfaces, {
      name,
      asker: {
        key: this.askerKey,
        isOpen: () => this.surface.isOpen(),
        take: (added) => void this.chooseAdded(added, name),
      },
    });
  }

  private async chooseAdded(added: AddedSpool, name: string): Promise<void> {
    if (this.locked()) {
      return;
    }

    const { content, spoolId, spoolName } = this.form.fields;
    this.preview.forget();
    this.takeSnapshot();
    this.form.fields.move().value.set(null);

    // Chosen at once, so that Save never sends the spool that stood there before.
    content().value.set('spool');
    spoolId().value.set(added.spoolId);
    spoolName().value.set(name);
    this.clearChoiceFeedback();

    const label = await this.nameOf(added.spoolId, name);

    // Not over a choice that was made meanwhile, nor under a save that is on its way.
    if (spoolId().value() === added.spoolId && !this.locked()) {
      spoolName().value.set(label);
    }
  }

  /** It can differ from what was typed into the picker, which is what is left without an answer. */
  private nameOf(spoolId: string, typed: string): Promise<string> {
    const spool = this.api.get('/api/v1/spools/{spool_id}', { path: { spool_id: spoolId } });

    return firstValueFrom(
      withAnswerLimit(spool).pipe(
        map(({ label }) => label),
        catchError(() => of(typed)),
      ),
    );
  }

  protected chooseWhen(when: SinceWhen): void {
    this.form.fields.when().value.set(when);

    if (when === 'earlier' && !this.values().day) {
      this.form.fields.day().value.set(this.today());
    }
  }

  protected chooseMove(move: 'move' | 'other', picker: SpoolPicker): void {
    if (move === 'move') {
      this.form.fields.move().value.set(move);
      return;
    }

    this.form.fields.content().value.set(null);
    this.form.fields.spoolId().value.set(null);
    this.form.fields.spoolName().value.set('');
    this.clearChoiceFeedback();
    afterNextRender(() => void picker.open(), { injector: this.injector });
  }

  protected save(): void {
    void this.editForm()?.save();
  }

  protected undoSlot(eventId: string): void {
    this.surface.close();
    this.undo.run(`undoing the change of ${this.slotWords}`, eventId);
  }

  protected review(): void {
    this.surface.close();
    const event = this.receipt()?.changed.event_id;
    if (event)
      void this.surface.closed.then(() =>
        openSlotReviews(this.surfaces, undefined, undefined, event),
      );
  }

  protected correctUsage(attemptId: string, event: MouseEvent): void {
    void this.printForms.open(
      { use: 'change', printId: attemptId, focus: 'grams' },
      event.currentTarget as HTMLElement,
    );
  }

  private stored(changed: SlotChanged): void {
    const values = this.values();
    const nowMs = this.nowMs();
    const left = changed.left ? (changed.left.channel ?? 'holder') : null;

    this.changes.changed();

    const eventId = changed.event_id;

    if (!changed.changed) {
      this.surface.close();
      this.toasts.success('Nothing changed.');
      return;
    }

    const saved = savedSlotText(
      this.slot,
      {
        content: values.content!,
        spoolName: values.spoolName,
        since: values.when === 'unknown' ? null : changed.since,
        left,
      },
      nowMs,
    );
    const text = values.when === 'unknown' ? `${saved} · Time unknown` : saved;

    if (
      this.surface.isOpen() &&
      (changed.confirmed_prints.length || changed.reopened_prints.length)
    ) {
      const evidence = lateSwapQuestion(changed, values, this.slotWords, nowMs)?.since ?? null;
      this.receipt.set({ changed, text, evidence });
      return;
    }

    this.surface.close();
    const message = changed.confirmed_prints.length
      ? `${text}. ${this.reviewMessage(changed)}`
      : text;
    this.toasts.success(message, {
      action: eventId
        ? {
            label: 'Undo',
            run: () => this.undo.run(`undoing the change of ${this.slotWords}`, eventId),
          }
        : undefined,
    });
  }
}

export function openSlotDrawer(surfaces: Surfaces, data: SlotDrawerData): SurfaceRef<void> {
  const title = data.slot === 'holder' ? 'Change the spool holder' : 'Change a slot';

  return surfaces.open<SlotDrawer, SlotDrawerData>(SlotDrawer, { kind: 'drawer', title, data });
}
