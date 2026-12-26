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
import { Clock } from '../../../core/format/clock';
import { formatTime } from '../../../core/format/instant';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { Button } from '../../../shared/ui/button/button';
import {
  DateField,
  EditFormDirective,
  SaveProblem,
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
import { onSpoolText } from '../text/amount-text';
import { UndoFilamentEntry } from '../weigh/undo-entry';
import { openLateSwapDialog } from './late-swap-dialog';
import { createSlotForm, slotRequest } from './slot-form';
import { printNotes } from './slot-notes';
import { SinceWhen, earlierInstant } from './slot-since';
import type { SlotChanged, SlotPreview } from './slot-types';
import { savedSlotText, shortMoment, slotName, slotTitle } from './slot-words';

export interface SlotDrawerData {
  slot: SlotAddress;
}

const PREVIEW_AFTER_MS = 250;

/** "Change a slot" (H8, H9, H27). */
@Component({
  selector: 'app-slot-drawer',
  imports: [
    Button,
    DateField,
    EditFormDirective,
    FormField,
    Icon,
    SaveProblem,
    SpoolPicker,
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

  private readonly slot = this.surface.data.slot;

  /** For an add from this drawer's picker, see `SpoolAsker`. */
  private readonly askerKey = randomId();

  protected readonly slotWords = slotName(this.slot).toLowerCase();

  protected readonly slots = this.store.slots;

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

  protected readonly preview = signal<SlotPreview | null>(null);

  protected readonly form = createSlotForm({
    slot: this.slot,
    now: () => this.slots()?.now ?? null,
    lastChange: () => this.lastChange(),
    send: (body, idempotencyKey) =>
      this.api.put('/api/v1/filament/slots', { body, idempotencyKey }),
    reopen: () => openSlotDrawer(this.surfaces, this.surface.data),
    saved: (changed) => this.stored(changed),
  });

  protected readonly values = this.form.values;

  /** What was sent may not change under it. */
  protected readonly locked = computed(() => this.form.saving() || this.form.noAnswer());

  private readonly editForm = viewChild(EditFormDirective);

  protected readonly unsaved = computed(() =>
    this.form.changed() && !this.form.noAnswer() ? 'You haven’t saved this slot.' : null,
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
      detail: `${place.spool.material}, ${left ?? 'Unknown'}${running}`,
    };
  });

  /** The chosen spool is in another slot. */
  protected readonly taken = computed(() => {
    const leaves = this.preview()?.leaves;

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

  protected readonly notes = computed(() =>
    this.lacksTime() ? [] : printNotes(this.preview()?.prints ?? [], this.slotWords),
  );

  protected readonly today = computed(() => {
    const now = this.slots()?.now;

    return now ? localMoment(Date.parse(now)).day : null;
  });

  protected readonly spoolProblem = computed(() =>
    this.form.attempts() > 0 ? (this.form.fields.content().errors()[0]?.message ?? null) : null,
  );

  /** A save without an answer can always be sent again: its values are the ones it had. */
  protected readonly saveUnavailable = computed(
    () => !this.form.noAnswer() && !!this.taken() && this.values().move !== 'move',
  );

  constructor() {
    this.store.watchSlots();

    this.followPreview();
    this.forgetRefusal();

    effect(() => {
      const printerId = this.slots()?.printer_id;

      if (printerId && !this.locked()) {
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

  /** "18:00" today, else "12 Jan, 19:10". */
  private sinceText(since: string): string {
    // Slots go by the clock of the printer source, which the server's "now" is on.
    const now = this.slots()?.now;
    const short = shortMoment(since, now ? Date.parse(now) : this.clock.now());
    const time = formatTime(since)!;

    return short === time ? time : `${short}, ${time}`;
  }

  private lastChange(): string | null {
    const leaves = this.preview()?.leaves;
    const slots = this.slots();
    const other = leaves
      ? [...(slots?.slots ?? []), ...(slots ? [slots.holder] : [])].find(
          (place) => place.slot_kind === leaves.slot_kind && place.channel === leaves.channel,
        )
      : null;
    const changes = [this.place()?.since, other?.since].filter((since) => !!since) as string[];

    return changes.sort().at(-1) ?? null;
  }

  /** Asks what the change would do, shortly after the latest choice. */
  private followPreview(): void {
    const body = computed(() => {
      const printerId = this.slots()?.printer_id ?? null;
      // Where the spool is now doesn't depend on the time, so it is asked also before there is
      // one. Otherwise "already in slot 1" and the answer to it would go away meanwhile.
      const when = this.lacksTime() ? 'now' : this.values().when;
      const request = slotRequest({ ...this.values(), when, printerId, move: 'move' }, this.slot);

      return request ? JSON.stringify(request) : null;
    });

    effect((onCleanup) => {
      const wanted = body();

      if (wanted === null) {
        this.preview.set(null);
        return;
      }

      let request: { unsubscribe(): void } | null = null;
      const timer = setTimeout(() => {
        request = this.api
          .post('/api/v1/filament/slots/preview', { body: JSON.parse(wanted) })
          .subscribe({
            next: (preview) => this.preview.set(preview),
            error: () => this.preview.set(null),
          });
      }, PREVIEW_AFTER_MS);

      onCleanup(() => {
        clearTimeout(timer);
        request?.unsubscribe();
      });
    });

    // Another spool makes an earlier answer about moving meaningless.
    let spoolBefore = untracked(this.values).spoolId;

    effect(() => {
      const { spoolId, move } = this.values();

      if (spoolId !== spoolBefore) {
        spoolBefore = spoolId;
        this.preview.set(null);

        // A reopened form restores the spool of an unanswered save: its answer stays with it.
        if (move !== null && !untracked(this.locked)) {
          untracked(() => this.form.fields.move().value.set(null));
        }
      }
    });
  }

  protected picked(choice: PickedSpool): void {
    // Also from a list that was opened before the save.
    if (this.locked()) {
      return;
    }

    const fields = this.form.fields;

    fields.content().value.set(choice.kind);
    fields.spoolId().value.set(choice.kind === 'spool' ? choice.spool.id : null);
    fields.spoolName().value.set(choice.kind === 'spool' ? choice.spool.label : '');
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

    // Chosen at once, so that Save never sends the spool that stood there before.
    content().value.set('spool');
    spoolId().value.set(added.spoolId);
    spoolName().value.set(name);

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
    afterNextRender(() => void picker.open(), { injector: this.injector });
  }

  protected save(): void {
    if (this.saveUnavailable()) {
      return;
    }

    // Not there before the slots are read, when there is nothing to save yet.
    void this.editForm()?.save();
  }

  private stored(changed: SlotChanged): void {
    const values = this.values();
    const nowMs = Date.parse(this.slots()?.now ?? new Date(this.clock.now()).toISOString());
    const left = changed.left ? (changed.left.channel ?? 'holder') : null;

    this.changes.changed();
    this.surface.close();

    const eventId = changed.event_id;

    if (changed.changed) {
      const text = savedSlotText(
        this.slot,
        {
          content: values.content!,
          spoolName: values.spoolName,
          since: values.when === 'unknown' ? null : changed.since,
          left,
        },
        nowMs,
      );

      this.toasts.success(text, {
        action: eventId
          ? {
              label: 'Undo',
              run: () => this.undo.run(`undoing the change of ${this.slotWords}`, eventId),
            }
          : undefined,
      });
    }

    if (changed.confirmed_prints.length && values.spoolId) {
      const toSpool = { id: values.spoolId, label: values.spoolName };
      const since = changed.since ? ` since ${shortMoment(changed.since, nowMs)}` : '';
      const prints = changed.confirmed_prints;

      void this.surface.closed.then(() =>
        openLateSwapDialog(this.surfaces, {
          prints,
          toSpool,
          since: `${toSpool.label} was in ${this.slotWords}${since}.`,
        }),
      );
    }
  }
}

export function openSlotDrawer(surfaces: Surfaces, data: SlotDrawerData): SurfaceRef<void> {
  const title = data.slot === 'holder' ? 'Change the spool holder' : 'Change a slot';

  return surfaces.open<SlotDrawer, SlotDrawerData>(SlotDrawer, { kind: 'drawer', title, data });
}
