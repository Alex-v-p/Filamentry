/** Save a link (B35, B36). The address is never opened, checked or fetched. */
import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { withAnswerLimit } from '../../../core/saves/answer-limit';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { TrackedSave } from '../../../core/saves/tracked-save';
import { Note } from '../../../shared/ui/feedback';
import { protectChanges } from '../../../shared/ui/surface/leave-page';
import { Toasts } from '../../../shared/ui/toast';
import { TagPicker } from '../fields/tag-picker';
import { linkMistake, nameFromLink, normaliseLink } from './link-words';

type LinkMatch = components['schemas']['LinkMatch'];

type ModelCreated = components['schemas']['ModelCreated'];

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

@Component({
  selector: 'app-link-page',
  imports: [Note, RouterLink, TagPicker],
  templateUrl: './link-page.html',
  host: { class: 'col g16 max-w-xl' },
})
export class LinkPage {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly pending = inject(PendingSaves);

  /** The address that was asked about last, so that Save waits for that same question. */
  private asked: { link: string; answer: Promise<void> } | null = null;

  private isGone = false;

  /** The save that got no answer yet; the fields are locked meanwhile. */
  protected readonly waiting = signal<TrackedSave<ModelCreated | null> | null>(null);

  protected readonly licences = LICENCES;

  protected readonly other = OTHER;

  protected readonly values = signal(EMPTY);

  protected readonly tags = signal<string[]>([]);

  protected readonly mistake = signal('');

  protected readonly problem = signal('');

  protected readonly isSaving = signal(false);

  /** A model that has this link already; null when none or not asked yet. */
  protected readonly known = signal<LinkMatch | null>(null);

  private readonly nameWasTyped = signal(false);

  private readonly isDirty = computed(
    () => Object.values(this.values()).some(Boolean) || this.tags().length > 0,
  );

  constructor() {
    inject(DestroyRef).onDestroy(() => (this.isGone = true));
    protectChanges(() => {
      // Without an answer, leaving asks nothing.
      if (!this.isDirty() || this.waiting()) {
        return null;
      }

      const name = this.values().name.trim();

      return name ? `The link to ${name} isn’t saved yet.` : 'The link isn’t saved yet.';
    });
  }

  protected type(field: Field, event: Event): void {
    const value = (event.target as HTMLInputElement).value;

    this.values.update((before) => ({ ...before, [field]: value }));

    if (field === 'name') {
      this.nameWasTyped.set(value.trim() !== '');
    }

    if (field === 'link') {
      this.mistake.set('');
      this.known.set(null);
      this.asked = null;
    }
  }

  /** On leaving the address: tidy it, take a name from it and look whether it is saved. */
  protected async leaveLink(): Promise<void> {
    const link = normaliseLink(this.values().link);
    const name = this.nameWasTyped() ? this.values().name : nameFromLink(link);

    this.values.update((before) => ({ ...before, link, name }));

    if (!link) {
      return;
    }

    const mistake = linkMistake(link);

    this.mistake.set(mistake ?? '');

    if (!mistake) {
      await this.check(link);
    }
  }

  protected async save(andAnother: boolean): Promise<void> {
    if (this.isSaving()) {
      return;
    }

    const values = this.values();
    const link = normaliseLink(values.link);
    const mistake = linkMistake(link);
    const name = values.name.trim();

    if (mistake || !name) {
      this.mistake.set(mistake ?? '');
      this.problem.set(mistake ? '' : 'Give it a name.');
      return;
    }

    const licence = values.licence === OTHER ? values.otherLicence : values.licence;
    const body = {
      name,
      source_url: link,
      creator: values.creator.trim() || null,
      licence: licence.trim() || null,
      notes: values.notes.trim() || null,
      tags: this.tags(),
      aliases: [],
      collections: values.collection.trim() ? [values.collection.trim()] : [],
    };
    const wasWarned = this.known() !== null;

    this.isSaving.set(true);
    this.problem.set('');

    if (!wasWarned) {
      await this.check(link);

      // The warning shows now, with "Save it again anyway".
      if (this.known()) {
        this.isSaving.set(false);
        return;
      }
    }

    const save = this.pending.start<ModelCreated | null>({
      send: (key) => this.api.post('/api/v1/library/models', { body, idempotencyKey: key }),
      readSaved: (result) => of(result as ModelCreated | null),
    });
    let end = await save.send();

    if (!end) {
      this.waiting.set(save);
      this.problem.set('No answer. It may have worked.');
      end = await save.ended;
      this.waiting.set(null);
      this.problem.set('');
    }

    this.isSaving.set(false);

    if (end.kind === 'refused' || end.kind === 'closed') {
      this.problem.set(`The link isn’t saved. ${end.problem.detail}`);
      return;
    }

    const modelId = end.kind === 'done' ? end.saved?.model_id : undefined;

    this.clear();

    if (!andAnother && modelId && !this.isGone) {
      await this.router.navigateByUrl(`/models/${modelId}`);
    }

    this.toasts.success(`${name} was saved to your library`);
  }

  protected checkAgain(): void {
    void this.pending.lookUp(this.waiting()!);
  }

  /** Looks whether a model has this link already. Only a warning: it never blocks a save. */
  private check(link: string): Promise<void> {
    if (this.asked?.link !== link) {
      this.asked = { link, answer: this.ask(link) };
    }

    return this.asked.answer;
  }

  private async ask(link: string): Promise<void> {
    try {
      const found = await firstValueFrom(
        withAnswerLimit(this.api.get('/api/v1/library/links/check', { query: { url: link } })),
      );

      if (link === normaliseLink(this.values().link)) {
        this.known.set(found.matches[0] ?? null);
      }
    } catch {
      // Saving says so itself when the server is away. The next time it is asked again.
      this.asked = null;
    }
  }

  private clear(): void {
    this.values.set(EMPTY);
    this.tags.set([]);
    this.known.set(null);
    this.mistake.set('');
    this.nameWasTyped.set(false);
    this.asked = null;
  }
}
