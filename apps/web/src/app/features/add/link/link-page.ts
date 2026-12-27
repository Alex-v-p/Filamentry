/** Save a link (B35, B36). The address is never opened, checked or fetched. */
import { Component, computed, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import type { components } from '../../../core/api/generated/api';
import { Note } from '../../../shared/ui/feedback';
import { protectChanges } from '../../../shared/ui/surface/leave-page';
import { Toasts } from '../../../shared/ui/toast';
import { TagPicker } from '../fields/tag-picker';
import { linkMistake, nameFromLink, normaliseLink } from './link-words';

type LinkMatch = components['schemas']['LinkMatch'];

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

  private readonly key = new RequestKey();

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
    protectChanges(() => {
      if (!this.isDirty()) {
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

    if (mistake) {
      return;
    }

    try {
      const found = await firstValueFrom(
        this.api.get('/api/v1/library/links/check', { query: { url: link } }),
      );

      if (link === this.values().link) {
        this.known.set(found.matches[0] ?? null);
      }
    } catch {
      // Only a warning; saving says so itself when the server is away.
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

    this.isSaving.set(true);
    this.problem.set('');

    try {
      const created = await firstValueFrom(
        this.api.post('/api/v1/library/models', { body, idempotencyKey: this.key.keyFor(body) }),
      );

      this.key.reset();
      this.clear();

      if (!andAnother) {
        await this.router.navigateByUrl(`/models/${created.model_id}`);
      }

      this.toasts.success(`${name} was saved to your library`);
    } catch (error) {
      const problem = ApiProblem.from(error);

      if (!problem.isConnectionProblem) {
        this.key.reset();
      }

      this.problem.set(`The link isn’t saved. ${problem.detail}`);
    } finally {
      this.isSaving.set(false);
    }
  }

  private clear(): void {
    this.values.set(EMPTY);
    this.tags.set([]);
    this.known.set(null);
    this.mistake.set('');
    this.nameWasTyped.set(false);
  }
}
