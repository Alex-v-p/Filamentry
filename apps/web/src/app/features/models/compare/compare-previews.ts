import { _IdGenerator } from '@angular/cdk/a11y';
import {
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
  viewChild,
} from '@angular/core';

import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { Tooltip } from '../../../shared/ui/surface';
import { MeshLoad } from '../../../shared/viewer/mesh-load';
import { injectOnScreen } from '../../../shared/viewer/on-screen';
import { PreviewMeshSource } from '../../../shared/viewer/preview-mesh-source';
import { handleViewKey } from '../../../shared/viewer/view-keys';
import { AS_SAVED, CompareMode, MeshInfo } from '../../../shared/viewer/viewer-types';
import { ViewerSession } from '../../../shared/viewer/viewer-session';
import type { CompareShown, Comparison } from './compare-types';
import { isTwoModels, overlayWords, sideName } from './compare-words';
import { SideState, drawingFactors, overlayProblem, sideState } from './side-state';

const GAP_PX = 24;

const SHARED = { layout: AS_SAVED, shown: null, dimensions: false, holes: false, roomBelow: 0 };

/** Loads and draws one side. */
interface SideView {
  load: MeshLoad;
  info: ReturnType<typeof signal<MeshInfo | null>>;
  /** Raised to load it once more. */
  attempt: ReturnType<typeof signal<number>>;
}

/**
 * Both shapes with one camera, beside each other or on the same corner (boards A8, M23 to M26). It
 * always uses the light meshes: two full ones at once would be twice too much.
 */
@Component({
  selector: 'app-compare-previews',
  imports: [Button, Icon, Tooltip],
  templateUrl: './compare-previews.html',
  host: { class: 'block' },
  styles: `
    .edge {
      position: absolute;
      top: 0;
      bottom: 0;
      width: 24px;
      touch-action: pan-y;
    }
  `,
})
export class ComparePreviews {
  readonly comparison = input.required<Comparison>();

  readonly shown = input.required<CompareShown>();

  /** One view with a switch, instead of two places. */
  readonly isPhone = input(false);

  /** 0 is the left one, 100 the right one. */
  readonly standsOut = input(80);

  /** Why Overlay can't be used now; `null` when it can. */
  readonly overlayBlocked = output<string | null>();

  /** Both shapes are there, so that the page may say at what scale they stand. */
  readonly bothShown = output<boolean>();

  protected readonly gap = GAP_PX;

  /** Addresses of saved pictures that didn't load. */
  protected readonly brokenPictures = signal<ReadonlySet<string>>(new Set());

  protected pictureFailed(url: string): void {
    this.brokenPictures.update((broken) => new Set([...broken, url]));
  }

  protected readonly keysId = inject(_IdGenerator).getId('compare-keys-');

  private readonly canvas = viewChild<ElementRef<HTMLCanvasElement>>('canvas');

  protected readonly session = new ViewerSession(this.canvas);

  private readonly source = inject(PreviewMeshSource);

  private readonly isOnScreen = injectOnScreen();

  private readonly left = this.createSide('primary');

  private readonly right = this.createSide('comparison');

  private readonly canDraw = computed(
    () => this.session.hasWebGl() && !this.session.isContextLost(),
  );

  private readonly states = computed<readonly [SideState, SideState]>(() => {
    const { left, right } = this.comparison();
    const isBothWithoutFile = !left.view && !right.view;
    const canDraw = this.canDraw();

    return [
      sideState({ side: left, isBothWithoutFile, load: this.left.load.state(), canDraw }),
      sideState({ side: right, isBothWithoutFile, load: this.right.load.state(), canDraw }),
    ];
  });

  private readonly problem = computed(() => {
    const { left, right } = this.comparison();

    return overlayProblem([left, right], this.states(), this.session.hasWebGl());
  });

  protected readonly isOverlay = computed(() => this.shown() === 'overlay' && !this.problem());

  private readonly mode = computed<CompareMode>(() => {
    if (this.isOverlay()) {
      return 'overlay';
    }

    if (!this.isPhone()) {
      return 'side_by_side';
    }

    return this.shown() === 'b' ? 'comparison' : 'primary';
  });

  protected readonly name = computed(() => {
    const { left, right } = this.comparison();
    const withModel = isTwoModels(this.comparison());
    const names = { primary: [left], comparison: [right], overlay: [left, right] };
    const sides = names[this.mode() as keyof typeof names] ?? [left, right];

    return sides.map((side) => sideName(side, withModel)).join(', ');
  });

  /** The places behind the canvas: two, or the one that is shown. */
  protected readonly tiles = computed(() => {
    const { left, right } = this.comparison();
    const withModel = isTwoModels(this.comparison());
    const [leftState, rightState] = this.states();
    const first = { name: sideName(left, withModel), state: leftState };
    const second = { name: sideName(right, withModel), state: rightState };

    switch (this.mode()) {
      case 'side_by_side':
        return [first, second];
      case 'comparison':
        return [second];
      case 'primary':
        return [first];
      case 'overlay':
        return [leftState.kind === 'loading' ? first : second];
    }
  });

  protected readonly height = computed(() => {
    if (this.isPhone()) {
      return 320;
    }

    return this.isOverlay() ? 560 : 440;
  });

  protected readonly hasModel = computed(() =>
    this.tiles().some(({ state }) => state.kind === 'shown'),
  );

  protected readonly loadingCount = computed(
    () => this.states().filter((state) => state.kind === 'loading').length,
  );

  protected readonly canRetry = computed(
    () =>
      this.session.isContextLost() ||
      this.states().some((state) => state.kind === 'words' && state.canRetry),
  );

  protected readonly overlayWords = computed(() =>
    overlayWords(this.comparison(), this.standsOut()),
  );

  constructor() {
    this.loadWhenShown(this.left, () => this.comparison().left);
    this.loadWhenShown(this.right, () => this.comparison().right);

    effect(() => {
      const mode = this.mode();
      const factors = this.factors();

      if (this.left.info() || this.right.info()) {
        untracked(() => this.present(mode, factors));
      }
    });

    effect(() => {
      const standsOut = this.standsOut();

      untracked(() => this.session.current?.setStandsOut(standsOut));
    });

    effect(() => this.overlayBlocked.emit(this.problem()));

    effect(() => this.bothShown.emit(this.states().every((state) => state.kind === 'shown')));
  }

  protected tileClass(state: SideState): string {
    switch (state.kind) {
      case 'loading':
        return 'bg-selected';
      case 'words':
        return 'bg-hover';
      default:
        return 'bg-sunken';
    }
  }

  protected pressKey(event: KeyboardEvent): void {
    handleViewKey(event, this.session.current);
  }

  protected loadAgain(): void {
    if (this.session.isContextLost()) {
      // The new canvas starts the loading.
      this.session.startAfresh();
      return;
    }

    [this.left, this.right].forEach((side, index) => {
      const state = this.states()[index];

      if (state.kind === 'words' && state.canRetry) {
        side.attempt.update((attempt) => attempt + 1);
      }
    });
  }

  private factors() {
    const { left, right } = this.comparison();

    return drawingFactors(
      { factor: left.factor, info: this.left.info() },
      { factor: right.factor, info: this.right.info() },
    );
  }

  private present(mode: CompareMode, factors: { left: number; right: number }): void {
    const viewer = this.session.current;

    viewer?.setStandsOut(this.standsOut());
    viewer?.setCompareMode(mode, GAP_PX);
    viewer?.present({ ...SHARED, factor: factors.left }, factors.right);
  }

  private createSide(slot: 'primary' | 'comparison'): SideView {
    const info = signal<MeshInfo | null>(null);

    const load = new MeshLoad(
      this.source,
      async () => (await this.session.open()) !== null,
      async (data) => {
        const viewer = this.session.current;

        // Before loading, so that a model appears in its own half.
        this.present(this.mode(), this.factors());

        const loaded = await (slot === 'primary'
          ? viewer?.load(data)
          : viewer?.loadComparison(data));

        info.set(loaded ?? null);

        return !!loaded;
      },
    );

    return { load, info, attempt: signal(0) };
  }

  private loadWhenShown(side: SideView, facts: () => Comparison['left']): void {
    const slot = side === this.left ? 'primary' : 'comparison';
    const fileId = computed(() => {
      const { view } = facts();

      return view?.standing.kind === 'readable' && this.isOnScreen() ? view.fileId : null;
    });

    effect((onCleanup) => {
      const canvas = this.session.canvas();
      const id = fileId();

      side.attempt();

      untracked(() => {
        this.session.current?.clear([slot]);
        side.info.set(null);

        if (canvas && id) {
          side.load.start({ fileId: id, version: 'light' });
        }
      });

      onCleanup(() => side.load.reset());
    });
  }
}
