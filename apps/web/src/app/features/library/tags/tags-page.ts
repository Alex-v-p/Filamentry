/** Tags and names (boards G53 to G55): rename, merge or delete them for all models at once. */
import { Component, computed, inject, linkedSignal, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Observable, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { Resource, createResource } from '../../../core/data/resource';
import { Connection } from '../../../core/shell/connection';
import { PageChrome } from '../../../core/shell/page-chrome';
import { Viewport } from '../../../core/shell/viewport';
import { LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import { ShowMore } from '../../../shared/ui/lists/show-more';
import { SampleMark } from '../../../shared/ui/numbers/sample-mark';
import { MenuEntry, MovesFocusOn, Surfaces, openMenu } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { ContentsList } from '../contents/contents-list';
import { libraryLinks } from '../data/library-links';
import { LibraryStore } from '../data/library-store';
import { modelsText } from '../select/bulk-words';
import { LibraryChanges } from './library-changes';
import { openMergeDialog } from './merge-dialog';
import { NamedThings } from './named-things';
import { OtherNamesData, OtherNamesDialog } from './other-names-dialog';

type OtherName = components['schemas']['OtherName'];

type Tab = 'tags' | 'names' | 'collections';

interface Row {
  id: string;

  name: string;

  /** "2" models, or the model that has the name. */
  second: string;

  /** Only for tags: who added it. */
  addedBy: string;

  isSample: boolean;

  openMenu: (origin: HTMLElement) => void;
}

const ADDED_BY = {
  you: 'You',
  ai_accepted: 'AI, you accepted',
  ai_automatic: 'AI, by itself',
  you_and_ai: 'You and AI',
} as const;

const HEADINGS: Record<Tab, readonly string[]> = {
  tags: ['Tag', 'Models', 'Added by'],
  names: ['Name', 'Model'],
  collections: ['Collection', 'Models'],
};

const FIND: Record<Tab, string> = {
  tags: 'Find a tag',
  names: 'Find a name',
  collections: 'Find a collection',
};

const AT_ONCE = 24;

const NAMES_PER_REQUEST = 200;

/** "cable management, bracket and pyramid". */
function listWords(words: readonly string[]): string {
  return words.length === 1
    ? words[0]
    : `${words.slice(0, -1).join(', ')} and ${words[words.length - 1]}`;
}

@Component({
  selector: 'app-tags-page',
  imports: [
    ContentsList,
    Icon,
    LoadContent,
    LoadSkeleton,
    LoadState,
    MovesFocusOn,
    RouterLink,
    SampleMark,
    ShowMore,
  ],
  templateUrl: './tags-page.html',
  host: { class: 'block' },
})
export class TagsPage {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly changes = inject(LibraryChanges);

  private readonly named = inject(NamedThings);

  protected readonly viewport = inject(Viewport);

  protected readonly connection = inject(Connection);

  protected readonly allModels = libraryLinks.allModels;

  protected readonly links = libraryLinks;

  private readonly query = toSignal(inject(ActivatedRoute).queryParamMap);

  protected readonly tab = computed<Tab>(() => {
    const tab = this.query()?.get('tab');

    return tab === 'names' || tab === 'collections' ? tab : 'tags';
  });

  protected readonly search = linkedSignal({ source: this.tab, computation: () => '' });

  protected readonly limit = linkedSignal({
    source: () => `${this.tab()} ${this.search()}`,
    computation: () => AT_ONCE,
  });

  protected readonly tags = createResource({
    params: () => this.changes.revision(),
    load: () => this.api.get('/api/v1/library/tags'),
    keepPrevious: true,
  });

  private readonly collections = createResource({
    params: () => this.changes.revision(),
    load: () => this.api.get('/api/v1/library/collections'),
    keepPrevious: true,
  });

  private readonly otherNames = createResource({
    params: () => this.changes.revision(),
    load: () => this.readNames([]),
    keepPrevious: true,
  });

  /** Null without one waiting. Their words and whether the sample AI made any of them. */
  private readonly proposals = createResource({
    params: () => (this.tags.data()?.suggestions_waiting ? this.changes.revision() : undefined),
    load: () => {
      const query = { kind: 'tag', status: 'pending', limit: NAMES_PER_REQUEST } as const;

      return this.api.get('/api/v1/ai/proposals', { query });
    },
  });

  protected readonly suggested = computed(() => {
    const items = this.proposals.data()?.items ?? [];
    const words = [...new Set(items.map((one) => String(one.value['tag'])))];

    return {
      words: words.length ? listWords(words) : null,
      isSample: items.some((one) => one.sample),
    };
  });

  /** The list of the open tab. The template only needs to know whether it loaded. */
  protected readonly current = computed(() => {
    const lists = { tags: this.tags, names: this.otherNames, collections: this.collections };

    return lists[this.tab()] as unknown as Resource<unknown>;
  });

  protected readonly tabs = computed(() => [
    { id: 'tags' as const, text: 'Tags', count: this.tags.data()?.tags.length },
    { id: 'names' as const, text: 'Other names', count: this.otherNames.data()?.length },
    { id: 'collections' as const, text: 'Collections', count: this.collections.data()?.length },
  ]);

  protected readonly headings = computed(() => HEADINGS[this.tab()]);

  protected readonly findText = computed(() => FIND[this.tab()]);

  private readonly allRows = computed<Row[]>(() => {
    switch (this.tab()) {
      case 'tags':
        return this.tagRows();
      case 'names':
        return this.nameRows();
      default:
        return this.collectionRows();
    }
  });

  protected readonly found = computed(() => {
    const words = this.search().trim().toLocaleLowerCase('nl');

    return this.allRows().filter((row) => row.name.toLocaleLowerCase('nl').includes(words));
  });

  protected readonly rows = computed(() => this.found().slice(0, this.limit()));

  protected readonly hasNone = computed(() => this.allRows().length === 0);

  constructor() {
    const store = inject(LibraryStore);

    // The list beside the page shows the library's numbers.
    store.open();
    store.refreshContents();
    inject(PageChrome).describe(() => ({ title: 'Tags and names' }));
  }

  protected choose(tab: Tab): void {
    void this.router.navigate([], { queryParams: { tab: tab === 'tags' ? null : tab } });
  }

  protected showMore(): void {
    this.limit.update((limit) => limit + AT_ONCE);
  }

  private tagRows(): Row[] {
    const tags = this.tags.data()?.tags ?? [];

    return tags.map((tag) => ({
      id: tag.id,
      name: tag.name,
      second: String(tag.models),
      addedBy: ADDED_BY[tag.added_by],
      isSample: tag.is_sample,
      openMenu: (origin) =>
        this.menu(tag.name, origin, {
          noun: 'tag',
          show: `/?tag=${encodeURIComponent(tag.id)}`,
          rename: () => this.named.rename('tag', tag, origin),
          merge: tags.length > 1 ? () => this.named.merge('tag', tag, tags, origin) : null,
          remove: () => this.named.delete('tag', tag),
        }),
    }));
  }

  private collectionRows(): Row[] {
    const collections = this.collections.data() ?? [];

    return collections.map((collection) => ({
      id: collection.id,
      name: collection.name,
      second: String(collection.models),
      addedBy: '',
      isSample: false,
      openMenu: (origin) =>
        this.menu(collection.name, origin, {
          noun: 'collection',
          show: libraryLinks.collection(collection.id),
          rename: () => this.named.rename('collection', collection, origin),
          merge:
            collections.length > 1
              ? () => this.named.merge('collection', collection, collections, origin)
              : null,
          remove: () => this.named.delete('collection', collection),
        }),
    }));
  }

  private nameRows(): Row[] {
    const names = this.otherNames.data() ?? [];

    return names.map((name) => {
      const ofModel = names.filter((other) => other.model_id === name.model_id);

      return {
        id: name.id,
        name: name.name,
        second: name.model_name,
        addedBy: '',
        isSample: false,
        openMenu: (origin) =>
          this.menu(name.name, origin, {
            noun: 'name',
            // There is no filter for other names, so it is searched as words.
            show: `/?q=${encodeURIComponent(name.name)}`,
            rename: () => this.editNames(name.model_id, origin),
            merge: ofModel.length > 1 ? () => this.mergeName(name, ofModel, origin) : null,
            remove: () => this.deleteName(name),
          }),
      };
    });
  }

  private menu(
    name: string,
    origin: HTMLElement,
    actions: {
      noun: string;
      show: string;
      rename: () => void;
      merge: (() => void) | null;
      remove: () => void;
    },
  ): void {
    const offline = this.connection.isOffline() ? 'Needs a connection' : undefined;
    const entries: MenuEntry[] = [
      { text: 'Show its models', icon: 'search', link: actions.show },
      { text: 'Rename', icon: 'edit', unavailable: offline, run: actions.rename },
      {
        text: `Merge into another ${actions.noun}`,
        icon: 'swap',
        unavailable: offline ?? (actions.merge ? undefined : `There is no other ${actions.noun}`),
        run: () => actions.merge?.(),
      },
      'separator',
      {
        text: `Delete ${actions.noun}`,
        hint: 'The models stay',
        icon: 'x',
        danger: true,
        unavailable: offline,
        run: actions.remove,
      },
    ];

    openMenu(this.surfaces, { title: `More for ${name}`, origin, entries, width: 280 });
  }

  private editNames(modelId: string, origin?: HTMLElement): void {
    this.api.get('/api/v1/library/models/{model_id}', { path: { model_id: modelId } }).subscribe({
      next: (model) =>
        this.surfaces.open<OtherNamesDialog, OtherNamesData>(OtherNamesDialog, {
          kind: 'dialog',
          title: `Other names for ${model.name}`,
          origin,
          data: { model, reopen: () => this.editNames(modelId) },
        }),
      error: () => this.toasts.error('The names didn’t load.'),
    });
  }

  private mergeName(name: OtherName, ofModel: readonly OtherName[], origin?: HTMLElement): void {
    openMergeDialog(
      this.surfaces,
      'Merge other name',
      {
        id: `library-merge-name-${name.id}`,
        label: `Merge “${name.name}” into`,
        missing: 'Choose a name.',
        options: ofModel
          .filter((other) => other.id !== name.id)
          .map((other) => ({ value: other.id, text: other.name })),
        consequence: (into) =>
          `${name.model_name} keeps “${into}”. Searching for “${name.name}” won’t find it by ` +
          'that name any more.',
        send: (intoId, idempotencyKey) =>
          this.api.post('/api/v1/library/other-names/{name_id}/merge', {
            path: { name_id: name.id },
            body: { into_id: intoId },
            idempotencyKey,
          }),
        saved: (change) => this.changes.report(change, { text: () => 'Other names saved' }),
        reopen: () => this.mergeName(name, ofModel),
      },
      origin,
    );
  }

  private deleteName(name: OtherName): void {
    this.changes.run({
      doing: `deleting the name ${name.name}`,
      notDone: `${name.name} isn’t deleted.`,
      send: (idempotencyKey) =>
        this.api.delete('/api/v1/library/other-names/{name_id}', {
          path: { name_id: name.id },
          idempotencyKey,
        }),
      text: () => `“${name.name}” taken off ${modelsText(1)}`,
    });
  }

  /** All of them: the search and the choices to merge need the whole list. */
  private readNames(before: OtherName[]): Observable<OtherName[]> {
    const query = { offset: before.length, limit: NAMES_PER_REQUEST };

    return this.api.get('/api/v1/library/other-names', { query }).pipe(
      switchMap((page) => {
        const names = [...before, ...page.items];

        return page.items.length === 0 || names.length >= page.total
          ? of(names)
          : this.readNames(names);
      }),
    );
  }
}
