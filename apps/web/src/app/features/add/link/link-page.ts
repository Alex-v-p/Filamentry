/** Save a link (B35, B36). The address is never opened, checked or fetched. */
import { Component, DestroyRef, computed, inject, signal, viewChild } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { PendingSaves, type ClosedForm } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import {
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { protectChanges } from '../../../shared/ui/surface/leave-page';
import { Toasts } from '../../../shared/ui/toast';
import { TagPicker } from '../fields/tag-picker';
import { linkMistake, nameFromLink, normaliseLink } from './link-words';

type LinkMatch = components['schemas']['LinkMatch'];

type ModelCreated = components['schemas']['ModelCreated'] & {
  model_name?: string | null;
  already_saved?: boolean;
};

const LICENCES = [
  'CC BY',
  'CC BY-SA',
  'CC BY-NC',
  'CC BY-NC-SA',
  'CC BY-ND',
  'CC0',
  'For personal use only',
];

const OTHER = 'other';

const EMPTY = {
  link: '',
  name: '',
  creator: '',
  licence: '',
  otherLicence: '',
  collection: '',
  notes: '',
};

type Field = keyof typeof EMPTY;

/** What was typed when the page was left before it was known to be saved. */
interface KeptLink {
  values: typeof EMPTY;
  tags: string[];
  known: LinkMatch | null;
}

const KEPT_ID = 'add.link';

@Component({
  selector: 'app-link-page',
  imports: [
    Button,
    Note,
    RouterLink,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    TagPicker,
  ],
  templateUrl: './link-page.html',
  host: { class: 'col g16 max-w-xl' },
})
export class LinkPage {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly pending = inject(PendingSaves);

  private isGone = false;

  /** Sent, and without a result yet. */
  private underway: TrackedSave<ModelCreated | null> | null = null;

  /** The save that got no answer yet; the fields are locked meanwhile. */
  protected readonly waiting = signal<TrackedSave<ModelCreated | null> | null>(null);

  protected readonly licences = LICENCES;

  protected readonly other = OTHER;

  protected readonly values = signal(EMPTY);

  protected readonly tags = signal<string[]>([]);

  protected readonly known = signal<LinkMatch | null>(null);

  protected readonly title = computed(
    () => this.values().name.trim() || nameFromLink(normaliseLink(this.values().link)),
  );

  private readonly picker = viewChild(TagPicker);
  private nextAction: 'save' | 'another' | 'separate' = 'save';

  protected readonly feedback = new SubmitFeedback({
    revision: this.values,
    validate: () => {
      const mistake = linkMistake(normaliseLink(this.values().link));
      return mistake ? [{ field: 'source_url', message: mistake }] : [];
    },
    submit: () => this.send(this.nextAction),
    noAnswer: () => this.waiting() !== null,
    checkAgain: async () => {
      const save = this.waiting();
      if (save) {
        await this.pending.lookUp(save);
      }
    },
  });

  protected readonly isSaving = this.feedback.busy;

  private readonly isDirty = computed(
    () => Object.values(this.values()).some(Boolean) || this.tags().length > 0,
  );

  constructor() {
    inject(DestroyRef).onDestroy(() => {
      this.isGone = true;

      if (this.underway) {
        this.keep(this.underway);
      }
    });
    this.takeBack();
    protectChanges(() => {
      // Without an answer, leaving asks nothing.
      if (!this.isDirty() || this.waiting()) {
        return null;
      }

      const name = this.title();

      return name ? `The link to ${name} isn’t saved yet.` : 'The link isn’t saved yet.';
    });
  }

  protected type(field: Field, event: Event): void {
    const value = (event.target as HTMLInputElement).value;

    this.values.update((before) => ({ ...before, [field]: value }));

    if (field === 'link') {
      this.known.set(null);
    }
  }

  protected save(action: 'save' | 'another' | 'separate', event?: Event): void {
    event?.preventDefault();
    this.nextAction = action;
    void this.feedback.submit();
    this.nextAction = 'save';
  }

  private async send(action: 'save' | 'another' | 'separate'): Promise<void> {
    this.picker()?.commit();
    const values = this.values();
    const link = normaliseLink(values.link);
    const licence = values.licence === OTHER ? values.otherLicence : values.licence;
    const body = {
      name: values.name.trim() || null,
      source_url: link,
      creator: values.creator.trim() || null,
      licence: licence.trim() || null,
      notes: values.notes.trim() || null,
      tags: this.tags(),
      aliases: [],
      collections: values.collection.trim() ? [values.collection.trim()] : [],
      keep_separate: action === 'separate',
    };

    const save = this.pending.startQuick<typeof body, ModelCreated | null>(
      body,
      (snapshot, key) =>
        this.api.post('/api/v1/library/models', {
          // The generated request gains nullable name and keep_separate at the join.
          body: snapshot as unknown as components['schemas']['ModelCreate'],
          idempotencyKey: key,
        }),
      (result) => of(result as ModelCreated | null),
    );
    this.underway = save;
    const end = await save.send();

    if (end) {
      await this.follow(end, action === 'another', false);
    } else {
      this.waiting.set(save);
      void save.ended.then((result) => this.follow(result, action === 'another', true));
    }
  }

  private async follow(
    end: SaveEnd<ModelCreated | null>,
    andAnother: boolean,
    late: boolean,
  ): Promise<void> {
    // When the page is gone, PendingSaves reports the result.
    if (this.isGone) {
      return;
    }

    this.underway = null;
    this.waiting.set(null);

    if (end.kind === 'refused' || end.kind === 'closed') {
      this.feedback.refuse(end.problem);

      if (late) {
        this.feedback.present(false);
      }
      return;
    }

    const saved = end.kind === 'done' ? end.saved : null;
    if (!saved) {
      return;
    }

    const name = saved.model_name ?? this.title();
    if (saved.already_saved) {
      this.known.set({ model_id: saved.model_id, model_name: name, url: this.values().link });
      return;
    }

    this.clear();

    if (!andAnother) {
      await this.router.navigateByUrl(`/models/${saved.model_id}`);
    }

    this.toasts.success(`${name} was saved to your library`);
  }

  private keep(save: TrackedSave<ModelCreated | null>): void {
    const values = this.values();
    const name = this.title();

    const form: ClosedForm<KeptLink, ModelCreated | null> = {
      id: KEPT_ID,
      name: `the link to ${name}`,
      title: name,
      about: 'Save a link',
      reopen: () => void this.router.navigateByUrl('/add/link'),
      contents: { values, tags: this.tags(), known: null },
      save,
      problem: null,
      saved: (saved) => {
        if (saved?.already_saved) {
          const known = {
            model_id: saved.model_id,
            model_name: saved.model_name ?? name,
            url: values.link,
          };
          this.pending.keep({ ...form, contents: { ...form.contents, known }, save: null });
          this.toasts.success(`Already saved as ${known.model_name}`, {
            action: { label: 'Review', run: form.reopen },
          });
          return;
        }

        this.toasts.success(`${name} was saved to your library`);
      },
      released: () => undefined,
    };
    this.pending.keep(form);
  }

  /** Shows again what an earlier visit left behind, with its save while that has no answer. */
  private takeBack(): void {
    const left = this.pending.take<KeptLink, ModelCreated | null>(KEPT_ID);

    if (!left) {
      return;
    }

    this.values.set(left.contents.values);
    this.tags.set(left.contents.tags);
    this.known.set(left.contents.known);
    if (left.problem) {
      this.feedback.refuse(left.problem);
      this.feedback.present(false);
    } else if (left.save) {
      this.underway = left.save;
      this.waiting.set(left.save);
      void left.save.ended.then((end) => this.follow(end, false, true));
    }
  }

  private clear(): void {
    this.values.set(EMPTY);
    this.tags.set([]);
    this.known.set(null);
  }
}
