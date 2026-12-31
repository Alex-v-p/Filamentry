/** Loads what is compared, keeps the choices in the address and does what the page asks. */
import { Component, computed, effect, inject, linkedSignal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { ComparePage } from '../compare/compare-page';
import type { SideChosen } from '../compare/choose-sides';
import type { CompareRequest, CompareShown, CompareAction } from '../compare/compare-types';
import { modelLinks } from '../data/model-links';
import { ModelStore } from '../data/model-store';
import { RevisionActions } from '../revisions/revision-actions';
import { UnitPage, openUnitDialog } from '../units/unit-dialog';
import { comparisonOf, defaultSides, revisionChoices } from './compare-data';

const SHOWN: readonly CompareShown[] = ['side', 'overlay', 'a', 'b'];

@Component({
  selector: 'app-compare-view',
  imports: [ComparePage, RouterLink],
  providers: [RevisionActions],
  template: `
    @if (comparison(); as comparison) {
      <app-compare-page
        [comparison]="comparison"
        [leftChoices]="leftChoices()"
        [rightChoices]="rightChoices()"
        [shown]="shown()"
        [modelLink]="modelLink()"
        [actions]="actions"
        (chosen)="choose($event)"
        (swapped)="swap()"
        (shownChange)="show($event)"
        (requested)="ask($event)"
      />
    } @else if (answer.problem() || (store.data() && !sides())) {
      <p class="m" role="alert">
        {{ sides() ? 'The comparison didn’t load.' : 'There is nothing to compare yet.' }}
      </p>

      <a class="btn mt-3" [routerLink]="modelLink()">Back to the model</a>
    } @else {
      <div class="skel h-[360px] w-full" role="status" aria-label="Loading"></div>
    }
  `,
})
export class CompareView {
  protected readonly store = inject(ModelStore);

  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly revisionActions = inject(RevisionActions);

  private readonly query = toSignal(inject(ActivatedRoute).queryParamMap, { requireSync: true });

  protected readonly actions: readonly CompareAction[] = ['use', 'set_unit'];

  protected readonly modelLink = computed(() => modelLinks.model(this.store.modelId()!));

  protected readonly shown = computed(() => {
    const view = this.query().get('view') as CompareShown;

    return SHOWN.includes(view) ? view : 'side';
  });

  /** `b` can name another model as `modelId:revisionId`. */
  protected readonly sides = computed(() => {
    const data = this.store.data();

    if (!data) {
      return undefined;
    }

    const left = this.query().get('a');
    const [otherModel, right] = splitSide(this.query().get('b'));
    const own = new Set(data.revisions.map((one) => one.id));
    const isKnown = left && right && own.has(left) && (otherModel !== null || own.has(right));

    if (isKnown) {
      return { a: left, b: right, otherModel };
    }

    const defaults = defaultSides(data);

    return defaults ? { a: defaults[0], b: defaults[1], otherModel: null } : null;
  });

  /** `readAt`: read again whenever the page was, so also after a save, an Undo or a minute. */
  protected readonly answer = createResource({
    params: () => {
      const sides = this.sides();

      return sides ? { ...sides, readAt: this.store.page.updatedAt() } : undefined;
    },
    load: ({ a, b }) => this.api.get('/api/v1/catalogue/compare', { query: { a, b } }),
    keepPrevious: true,
  });

  private readonly otherPage = createResource({
    params: () => {
      const id = this.sides()?.otherModel;

      return id ? { id, readAt: this.store.page.updatedAt() } : undefined;
    },
    load: ({ id }) =>
      this.api.get('/api/v1/catalogue/models/{model_id}/page', { path: { model_id: id } }),
    keepPrevious: true,
  });

  /** Only the answer about the model that is on the right now. */
  private readonly otherModel: UnitPage = {
    modelId: linkedSignal(() => this.sides()?.otherModel ?? undefined),
    data: computed(() => {
      const page = this.otherPage.data();

      return page && page.model.id === this.sides()?.otherModel ? page : undefined;
    }),
    reload: () => this.store.reload(),
  };

  protected readonly comparison = computed(() => {
    const answer = this.answer.data();

    return answer ? comparisonOf(answer) : null;
  });

  protected readonly leftChoices = computed(() => {
    const data = this.store.data();

    return data ? revisionChoices(data) : [];
  });

  protected readonly rightChoices = computed(() => {
    const other = this.sides()?.otherModel ? this.otherModel.data() : this.store.data();

    return other ? revisionChoices(other) : [];
  });

  constructor() {
    let hasSaidGone = false;

    effect(() => {
      const sides = this.sides();
      const named = this.query().get('a') ?? this.query().get('b');

      if (sides && named && !hasSaidGone && !this.query().get('a')?.startsWith(sides.a)) {
        hasSaidGone = true;
        untracked(() => this.toasts.success('That revision isn’t there any more'));
      }
    });
  }

  protected choose({ side, revisionId }: SideChosen): void {
    this.change(side === 'left' ? { a: revisionId } : { b: this.named(revisionId) });
  }

  protected swap(): void {
    const sides = this.sides();

    if (sides) {
      this.change({ a: sides.b, b: sides.a });
    }
  }

  protected show(view: CompareShown): void {
    this.change({ view });
  }

  protected ask({ action, revisionId }: CompareRequest): void {
    const holds = (page: UnitPage) => page.data()?.revisions.find((one) => one.id === revisionId);
    const origin = document.activeElement as HTMLElement;
    const ownRevision = holds(this.store);

    if (action === 'use' && ownRevision) {
      void this.revisionActions.use(ownRevision, origin);
    }

    if (action === 'set_unit' && (ownRevision || holds(this.otherModel))) {
      const store = ownRevision ? this.store : this.otherModel;

      openUnitDialog(this.surfaces, { store, revisionId }, origin);
    }
  }

  private named(revisionId: string): string {
    const other = this.sides()?.otherModel;

    return other ? `${other}:${revisionId}` : revisionId;
  }

  private change(queryParams: Record<string, string>): void {
    const sides = this.sides();
    const current = sides ? { a: sides.a, b: this.named(sides.b) } : {};

    void this.router.navigate([], {
      queryParams: { ...current, ...queryParams },
      queryParamsHandling: 'merge',
      replaceUrl: true,
    });
  }
}

function splitSide(value: string | null): [string | null, string | null] {
  const [first, second] = (value ?? '').split(':');

  return second ? [first, second] : [null, first || null];
}
