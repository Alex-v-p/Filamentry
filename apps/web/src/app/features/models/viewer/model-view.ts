import { _IdGenerator } from '@angular/cdk/a11y';
import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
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
import type { MeshVersion } from '../../../shared/viewer/preview-mesh-source';
import { handleViewKey } from '../../../shared/viewer/view-keys';
import { AS_SAVED, MeshInfo, Presentation, ViewLayout } from '../../../shared/viewer/viewer-types';
import { ViewerSession } from '../../../shared/viewer/viewer-session';
import { FullScreen } from './full-screen';
import { MeshChoice } from './mesh-choice';
import { ShapesInView } from './shapes-in-view';
import { ShapesList } from './shapes-list';
import type { ModelViewSource, ViewAction, ViewShape } from './view-source';
import { ViewCommand, ViewStateCode, describeView } from './view-states';
import { shapeCountText } from './view-text';

/** The bar with buttons, and the space under it. */
const BUTTONS_HEIGHT_PX = 72;

/** What the page may want to know about the view. */
export interface ViewReport {
  /** Everything that is true now, the most important first. */
  codes: readonly ViewStateCode[];

  /** The file says how its parts fit together; `null` until the shape is there. */
  canAssemble: boolean | null;
}

interface MeshInView {
  fileId: string;
  version: MeshVersion;
  canvas: HTMLCanvasElement | null;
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
  // On the host, because the list can also be opened with a button under the view.
  host: { class: 'block', '(keydown.escape)': 'escape($event)' },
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

  /**
   * Object keys of the chosen part. It stays solid and the others fade (D10, "Viewer", board
   * Q24.22). A page that gives this holds the choice itself: a click or Escape only asks for
   * another one with `shapeChosen`. Left out, the view holds it and marks one shape with a colour.
   */
  readonly chosen = input<readonly string[] | null | undefined>(undefined);

  /** `null` when the choice is taken back, or when the chosen shape is no longer in the view. */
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

  private readonly shapesList = viewChild(ShapesList);

  private readonly fullButton = viewChild('fullButton', { read: ElementRef<HTMLButtonElement> });

  protected readonly fullScreen = new FullScreen(
    () => this.frame().nativeElement,
    () => this.fullButton()?.nativeElement,
  );

  protected readonly session = new ViewerSession(this.canvas, (id) => this.shapesInView.choose(id));

  protected readonly load = new MeshLoad(
    inject(PreviewMeshSource),
    async () => (await this.session.open()) !== null,
    (data, version) => this.showMesh(data, version),
  );

  private readonly injector = inject(Injector);

  private readonly isOnScreen = injectOnScreen();

  private readonly fileId = computed(() => this.source().fileId);

  protected readonly isReadable = computed(() => this.source().standing.kind === 'readable');

  protected readonly pictureUrl = computed(() => this.source().pictureUrl);

  protected readonly isPictureBroken = linkedSignal({
    source: this.pictureUrl,
    computation: () => false,
  });

  /** Decided once per file: a window that gets narrower must not load it all again. */
  private readonly isSmallDevice = linkedSignal({
    source: this.fileId,
    computation: () => untracked(() => this.isPhone() || this.isTouch()),
  });

  private readonly mesh = new MeshChoice(this.source, this.isSmallDevice);

  /** Only another file or version loads again, not every refresh of the page. */
  private readonly request = computed<MeshRequest | null>(
    () =>
      this.isReadable() && this.isOnScreen()
        ? { fileId: this.fileId(), version: this.mesh.version() }
        : null,
    { equal: (a, b) => a?.fileId === b?.fileId && a?.version === b?.version },
  );

  /** Raised to load the same file once more. */
  private readonly attempt = signal(0);

  private readonly info = signal<MeshInfo | null>(null);

  /** What the viewer holds. Another version than the requested one while that is on its way. */
  private readonly meshInView = signal<MeshInView | null>(null);

  private readonly shapesInView = new ShapesInView({
    viewer: () => this.session.current,
    chosenByPage: this.chosen,
    onChosen: (shape) => this.shapeChosen.emit(shape),
  });

  protected readonly shapes = this.shapesInView.all;

  protected readonly shapeCount = computed(() => shapeCountText(this.shapes().length));

  protected readonly isListOpen = signal(false);

  /** The button that opened the list, which gets the focus back. */
  private listOpener: HTMLElement | null = null;

  protected readonly isOneOfEach = this.shapesInView.isOneOfEach;

  private readonly showsHoles = signal(false);

  private readonly presentation = computed<Presentation>(() => ({
    factor: this.factor(),
    layout: this.layout(),
    shown: this.shown(),
    dimensions: this.dimensions.value(),
    holes: this.showsHoles(),
    colours: this.source().colours,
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
      isLight: (this.meshInView()?.version ?? this.mesh.version()) === 'light',
      fullVersion: this.mesh.fullVersion(),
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
      const canvas = this.session.canvas();
      const request = this.request();

      this.attempt();

      untracked(() => {
        // The light version stays until the full one is there, which may still have to be made.
        const isLightShown = request?.version === 'full' && this.holdsLight(request.fileId, canvas);

        if (isLightShown) {
          this.isListOpen.set(false);
        } else {
          this.forgetMesh();
        }

        if (canvas && request) {
          this.load.start(request, { isLightShown });
        }
      });

      // Another file, or leaving: nothing goes on downloading.
      onCleanup(() => this.load.reset());
    });

    effect(() => {
      const presentation = this.presentation();

      if (this.info()) {
        untracked(() => {
          this.session.current?.present(presentation);
          this.shapesInView.refresh();
        });
      }
    });

    effect(() => {
      this.chosen();

      if (this.info()) {
        untracked(() => this.shapesInView.refresh());
      }
    });

    effect(() => {
      if (this.load.state().kind === 'full_failed') {
        untracked(() => this.mesh.fullFailed());
      }
    });

    // The buttons that go on from here stand under the view, behind the full screen.
    effect(() => {
      if (this.description().stage !== 'model') {
        untracked(() => this.fullScreen.close());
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
      this.closeList();
    } else if (this.shapesInView.chosen) {
      this.shapesInView.choose(null);
    } else {
      return;
    }

    event.preventDefault();
    event.stopPropagation();
  }

  protected showShape(id: string, isShown: boolean): void {
    this.session.current?.setVisible(id, isShown);
    this.shapesInView.refresh();
  }

  protected toggleList(): void {
    this.listOpener = null;
    this.isListOpen.update((isOpen) => !isOpen);
  }

  /** From under the view, so the focus goes along to the list. */
  private openListFrom(button: HTMLElement): void {
    this.listOpener = button;
    this.isListOpen.set(true);
    afterNextRender(() => this.shapesList()?.focus(), { injector: this.injector });
  }

  private closeList(): void {
    const opener = this.listOpener?.isConnected ? this.listOpener : null;

    this.isListOpen.set(false);
    (opener ?? this.listButton()?.nativeElement)?.focus();
  }

  protected press(does: ViewCommand | ViewAction, event: Event): void {
    switch (does) {
      case 'show_3d':
      case 'try_again':
        this.loadAgain();
        break;
      case 'open_full':
        this.mesh.openFull();
        break;
      case 'show_shapes':
        this.openListFrom(event.currentTarget as HTMLElement);
        break;
      case 'show_all':
        this.session.current?.showAll();
        this.shapesInView.refresh();
        break;
      case 'toggle_holes':
        this.showsHoles.update((isOn) => !isOn);
        break;
      default:
        this.asked.emit(does);
    }
  }

  private loadAgain(): void {
    if (this.mesh.version() === 'full') {
      this.mesh.backToLight();
    }

    if (this.session.isContextLost()) {
      // The new canvas starts the loading.
      this.session.startAfresh();
    } else {
      this.attempt.update((attempt) => attempt + 1);
    }
  }

  private holdsLight(fileId: string, canvas: HTMLCanvasElement | null): boolean {
    const mesh = this.meshInView();

    return mesh?.version === 'light' && mesh.fileId === fileId && mesh.canvas === canvas;
  }

  private async showMesh(data: ArrayBuffer, version: MeshVersion): Promise<boolean> {
    const viewer = this.session.current;
    const fileId = this.fileId();
    const canvas = this.session.canvas();

    // Before loading, so that the pieces appear in their places instead of moving there.
    viewer?.present(this.presentation());

    const info = (await viewer?.load(data)) ?? null;

    if (info) {
      this.info.set(info);
      this.meshInView.set({ fileId, version, canvas });
      this.shapesInView.refresh();
    }

    return info !== null;
  }

  private forgetMesh(): void {
    this.session.current?.clear();
    this.info.set(null);
    this.meshInView.set(null);
    this.shapesInView.forget();
    this.isListOpen.set(false);
    this.showsHoles.set(false);
  }

  private report(report: ViewReport): void {
    const text = JSON.stringify(report);

    if (text !== this.lastReport) {
      this.lastReport = text;
      this.state.emit(report);
    }
  }
}
