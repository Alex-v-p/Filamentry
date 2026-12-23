import { _IdGenerator } from '@angular/cdk/a11y';
import {
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  output,
  signal,
  untracked,
  viewChild,
} from '@angular/core';

import { formatTime } from '../../../core/format/instant';
import { PreferenceStore } from '../../../core/preferences/preference-store';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { Tooltip } from '../../../shared/ui/surface';
import type { DimensionLine } from '../../../shared/viewer/dimension-lines';
import { MeshLoad, MeshRequest } from '../../../shared/viewer/mesh-load';
import { injectOnScreen } from '../../../shared/viewer/on-screen';
import { PreviewMeshSource } from '../../../shared/viewer/preview-mesh-source';
import { handleViewKey } from '../../../shared/viewer/view-keys';
import { AS_SAVED, MeshInfo, Presentation, ViewLayout } from '../../../shared/viewer/viewer-types';
import { ViewerSession } from '../../../shared/viewer/viewer-session';
import { FullScreen } from './full-screen';
import { isTooLarge } from './load-limits';
import { ShapesList } from './shapes-list';
import type { ModelViewSource, ViewAction, ViewShape } from './view-source';
import { ViewCommand, ViewStateCode, describeView } from './view-states';
import { shapeCountText, shapesOf } from './view-text';

/** The bar with buttons, and the space under it. */
const BUTTONS_HEIGHT_PX = 72;

/** What the page may want to know about the view. */
export interface ViewReport {
  /** Everything that is true now, the most important first. */
  codes: readonly ViewStateCode[];

  /** The file says how its parts fit together; `null` until the shape is there. */
  canAssemble: boolean | null;
}

/**
 * The 3D view of one file (docs/design/D2.md, "3D view", board G8). The saved picture comes first
 * and the shape follows once the view is on the screen. Everything around it works without it.
 *
 * It knows nothing of models, revisions or addresses: the page gives the facts and gets back which
 * shape was chosen, what state the view is in, and what the owner asked for.
 *
 * Two slots: `viewButtons` stand before "Dimensions"; `emptyView` is what a page says when there is
 * no shape at all.
 */
@Component({
  selector: 'app-model-view',
  imports: [Button, Icon, ShapesList, Tooltip],
  templateUrl: './model-view.html',
  host: { class: 'block' },
  styles: `
    /* In the page a plain box, on the whole screen a modal dialog. The browser scrolls to a dialog
       while it opens, so its place can't wait for a class. */
    .frame {
      position: relative;
      display: block;
      width: 100%;
      height: 100%;
      max-width: none;
      margin: 0;
      padding: 0;
      border: 0;
      border-radius: var(--r-l);
      overflow: hidden;

      @media (width < 640px) {
        border-radius: 0;
      }
    }

    .frame:modal {
      position: fixed;
      inset: 0;
      width: 100dvw;
      height: 100dvh;
      max-height: none;
      border-radius: 0;
    }

    .edge {
      position: absolute;
      top: 0;
      bottom: 0;
      width: 24px;
      touch-action: pan-y;
    }
  `,
})
export class ModelView {
  readonly source = input.required<ModelViewSource>();

  /** Millimetres per unit of the file. `null` is unknown: then no size is shown anywhere. */
  readonly factor = input<number | null>(null);

  readonly layout = input<ViewLayout>(AS_SAVED);

  /** Object keys of the shapes to show; `null` is all of them. */
  readonly shown = input<readonly string[] | null>(null);

  readonly height = input(640);

  /** What the page can do. Only these get a button. */
  readonly actions = input<readonly ViewAction[]>([]);

  /** `null` when the choice is taken back. */
  readonly shapeChosen = output<ViewShape | null>();

  readonly state = output<ViewReport>();

  readonly asked = output<ViewAction>();

  protected readonly keysId = inject(_IdGenerator).getId('view-keys-');

  protected readonly isPhone = inject(Viewport).isPhone;

  protected readonly isTouch = inject(Viewport).isTouch;

  protected readonly dimensions = inject(PreferenceStore).preference(
    'viewer.dimensions',
    false,
    (stored): stored is boolean => typeof stored === 'boolean',
  );

  private readonly frame = viewChild.required<ElementRef<HTMLDialogElement>>('frame');

  private readonly canvas = viewChild<ElementRef<HTMLCanvasElement>>('canvas');

  private readonly listButton = viewChild('listButton', { read: ElementRef<HTMLButtonElement> });

  private readonly fullButton = viewChild('fullButton', { read: ElementRef<HTMLButtonElement> });

  protected readonly fullScreen = new FullScreen(
    () => this.frame().nativeElement,
    () => this.fullButton()?.nativeElement,
  );

  protected readonly session = new ViewerSession((id) => this.choose(id));

  protected readonly load = new MeshLoad(
    inject(PreviewMeshSource),
    () => this.openViewer(),
    (data) => this.showMesh(data),
  );

  private readonly isOnScreen = injectOnScreen();

  private readonly fileId = computed(() => this.source().fileId);

  protected readonly isReadable = computed(() => this.source().standing.kind === 'readable');

  protected readonly pictureUrl = computed(() => this.source().pictureUrl);

  /** Decided once per file: a window that gets narrower must not load it all again. */
  private readonly isSmallDevice = linkedSignal({
    source: this.fileId,
    computation: () => untracked(() => this.isPhone() || this.isTouch()),
  });

  private readonly wantsFull = linkedSignal({ source: this.fileId, computation: () => false });

  private readonly isLight = computed(() => {
    const { full } = this.source();

    return full !== null && isTooLarge(full, this.isSmallDevice()) && !this.wantsFull();
  });

  /** Only another file or version loads again, not every refresh of the page. */
  private readonly request = computed<MeshRequest | null>(
    () => {
      const isFull = this.source().full !== null && !this.isLight();

      return this.isReadable() && this.isOnScreen()
        ? { fileId: this.fileId(), version: isFull ? 'full' : 'light' }
        : null;
    },
    { equal: (a, b) => a?.fileId === b?.fileId && a?.version === b?.version },
  );

  /** Raised to load the same file once more. */
  private readonly attempt = signal(0);

  private readonly info = signal<MeshInfo | null>(null);

  protected readonly shapes = signal<readonly ViewShape[]>([]);

  protected readonly shapeCount = computed(() => shapeCountText(this.shapes().length));

  protected readonly isListOpen = signal(false);

  protected readonly isOneOfEach = signal(false);

  private readonly showsHoles = signal(false);

  private readonly presentation = computed<Presentation>(() => ({
    factor: this.factor(),
    layout: this.layout(),
    shown: this.shown(),
    dimensions: this.dimensions.value(),
    holes: this.showsHoles(),
    roomBelow: BUTTONS_HEIGHT_PX,
  }));

  protected readonly description = computed(() => {
    const source = this.source();
    const { standing } = source;

    return describeView({
      source,
      load: this.load.state(),
      hasWebGl: this.session.hasWebGl(),
      isContextLost: this.session.isContextLost(),
      isLight: this.isLight(),
      info: this.info(),
      factor: this.factor(),
      shapes: this.shapes(),
      showsDimensions: this.dimensions.value(),
      showsHoles: this.showsHoles(),
      offered: this.actions(),
      unreachableSince: standing.kind === 'unreachable' ? formatTime(standing.since) : null,
    });
  });

  constructor() {
    effect((onCleanup) => {
      const canvas = this.canvas();
      const request = this.request();

      this.attempt();
      untracked(() => this.forgetMesh());

      if (canvas && request) {
        untracked(() => this.load.start(request));
      }

      // Another file, or leaving: nothing goes on downloading.
      onCleanup(() => this.load.reset());
    });

    effect(() => {
      const presentation = this.presentation();

      if (this.info()) {
        untracked(() => {
          this.session.current?.present(presentation);
          this.refreshShapes();
        });
      }
    });

    effect(() => {
      const codes = this.description().cells.map(({ code }) => code);
      const canAssemble = this.info()?.canAssemble ?? null;

      untracked(() => this.report({ codes, canAssemble }));
    });
  }

  protected readonly floor = Math.floor;

  private lastReport = '';

  protected labelPlace({ middle }: DimensionLine): string {
    return `translate(${middle.x.toFixed(1)}px, ${middle.y.toFixed(1)}px) translate(-50%, -50%)`;
  }

  protected pressKey(event: KeyboardEvent): void {
    handleViewKey(event, this.session.current);
  }

  /** Closes one thing at a time: the list, the chosen shape, then the full screen. */
  protected escape(event: Event): void {
    if (this.isListOpen()) {
      this.isListOpen.set(false);
      this.listButton()?.nativeElement.focus();
    } else if (this.shapes().some((shape) => shape.isHighlighted)) {
      this.choose(null);
    } else {
      return;
    }

    event.preventDefault();
    event.stopPropagation();
  }

  protected showShape(id: string, isShown: boolean): void {
    this.session.current?.setVisible(id, isShown);
    this.refreshShapes();
  }

  protected press(does: ViewCommand | ViewAction): void {
    switch (does) {
      case 'show_3d':
      case 'try_again':
        this.loadAgain();
        break;
      case 'open_full':
        this.wantsFull.set(true);
        break;
      case 'show_shapes':
        this.isListOpen.set(true);
        break;
      case 'show_all':
        this.session.current?.showAll();
        this.refreshShapes();
        break;
      case 'toggle_holes':
        this.showsHoles.update((isOn) => !isOn);
        break;
      default:
        this.asked.emit(does);
    }
  }

  private loadAgain(): void {
    if (this.session.isContextLost()) {
      // The new canvas starts the loading.
      this.session.startAfresh();
    } else {
      this.attempt.update((attempt) => attempt + 1);
    }
  }

  private async openViewer(): Promise<boolean> {
    const canvas = this.canvas()?.nativeElement;

    return !!canvas && (await this.session.open(canvas)) !== null;
  }

  private async showMesh(data: ArrayBuffer): Promise<boolean> {
    const viewer = this.session.current;

    // Before loading, so that the pieces appear in their places instead of moving there.
    viewer?.present(this.presentation());

    const info = (await viewer?.load(data)) ?? null;

    if (info) {
      this.info.set(info);
      this.refreshShapes();
    }

    return info !== null;
  }

  private forgetMesh(): void {
    this.session.current?.clear();
    this.info.set(null);
    this.shapes.set([]);
    this.isListOpen.set(false);
    this.showsHoles.set(false);
  }

  /** The same shape again takes the choice back. */
  private choose(id: string | null): void {
    const viewer = this.session.current;
    const before = this.shapes().find((shape) => shape.isHighlighted) ?? null;

    // With one shape there is nothing to choose.
    if (!viewer || this.shapes().length < 2) {
      return;
    }

    viewer.highlight(id === before?.id ? null : id);
    this.refreshShapes();

    const chosen = this.shapes().find((shape) => shape.isHighlighted) ?? null;

    if (chosen?.id !== before?.id) {
      this.shapeChosen.emit(chosen);
    }
  }

  private refreshShapes(): void {
    const viewer = this.session.current;

    this.shapes.set(viewer ? shapesOf(viewer.components()) : []);
    this.isOneOfEach.set(viewer?.showsOneOfEach() ?? false);
  }

  private report(report: ViewReport): void {
    const text = JSON.stringify(report);

    if (text !== this.lastReport) {
      this.lastReport = text;
      this.state.emit(report);
    }
  }
}
