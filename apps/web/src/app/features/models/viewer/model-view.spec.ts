import { Component, signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { NEVER, Observable, of, throwError } from 'rxjs';

import { ApiProblem } from '../../../core/api/problem';
import { Viewport } from '../../../core/shell/viewport';
import { OPEN_VIEWER } from '../../../shared/viewer/open-viewer';
import {
  MeshDownload,
  MeshVersion,
  PreviewMeshSource,
} from '../../../shared/viewer/preview-mesh-source';
import { fakeRenderer } from '../../../shared/viewer/testing/fake-viewer';
import { box, syntheticMesh } from '../../../shared/viewer/testing/synthetic-mesh';
import { ViewerEngine, ViewerRenderer } from '../../../shared/viewer/viewer-engine';
import type { ViewerOptions } from '../../../shared/viewer/viewer-types';
import { ModelView, ViewReport } from './model-view';
import type { ModelViewSource, ViewShape } from './view-source';

const SOURCE: ModelViewSource = {
  title: 'Sample, revision 1',
  fileId: 'f1',
  fileName: 'sample.stl',
  standing: { kind: 'readable' },
  pictureUrl: '/picture',
  full: null,
  holeCount: 0,
  isUnitAssumed: false,
};

@Component({
  imports: [ModelView],
  template: `
    @if (isThere()) {
      <app-model-view
        [source]="source()"
        [factor]="1"
        [shown]="shown()"
        [chosen]="chosenKeys()"
        (state)="reports.push($event)"
        (shapeChosen)="choose($event)"
      />
    }

    <button id="outside" (click)="clicks = clicks + 1">Print again</button>
  `,
})
class Page {
  readonly isThere = signal(true);

  readonly source = signal(SOURCE);

  readonly reports: ViewReport[] = [];

  readonly chosen: (ViewShape | null)[] = [];

  readonly shown = signal<readonly string[] | null>(null);

  /** `undefined` leaves the choice to the view. */
  readonly chosenKeys = signal<readonly string[] | null | undefined>(undefined);

  clicks = 0;

  choose(shape: ViewShape | null): void {
    this.chosen.push(shape);

    if (this.chosenKeys() !== undefined) {
      this.chosenKeys.set(shape?.objectKey ? [shape.objectKey] : null);
    }
  }
}

const LARGE = { triangles: 4e6, bytes: 212e6 };

const SMALL = { triangles: 400_000, bytes: 9e6 };

function mesh(): ArrayBuffer {
  return syntheticMesh([
    { name: 'Left half', shape: box(10, 10, 10), objectKey: 'left' },
    { name: 'Right half', shape: box(10, 10, 10), at: [20, 0, 0], objectKey: 'right' },
  ]);
}

const DONE = of<MeshDownload>({ kind: 'done', data: mesh() });

describe('ModelView', () => {
  const loads: string[] = [];

  let renderers: ReturnType<typeof fakeRenderer>[] = [];

  let engines: ViewerEngine[] = [];

  let viewerOptions: ViewerOptions[] = [];

  /** Every canvas a viewer was asked for, in order. */
  let openedCanvases: HTMLCanvasElement[] = [];

  /** As in a browser: a canvas whose context is gone never gets a second one. */
  let lostCanvases = new WeakSet<HTMLCanvasElement>();

  /** The browser gives out no context at all for now, as after the graphics card had trouble. */
  let refusesContexts = false;

  beforeEach(() => {
    loads.length = 0;
    renderers = [];
    engines = [];
    viewerOptions = [];
    openedCanvases = [];
    lostCanvases = new WeakSet();
    refusesContexts = false;
    localStorage.clear();
  });

  async function open(
    options: {
      hasWebGl?: boolean;
      source?: Partial<ModelViewSource>;
      download?: (version: MeshVersion) => Observable<MeshDownload>;
      isPhone?: boolean;
    } = {},
  ): Promise<ComponentFixture<Page>> {
    const { hasWebGl = true, download = () => DONE, isPhone = false } = options;

    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        {
          provide: Viewport,
          useValue: { isPhone: signal(isPhone), isTouch: signal(isPhone) },
        },
        {
          provide: PreviewMeshSource,
          useValue: {
            load: (fileId: string, version: MeshVersion) => {
              loads.push(`${fileId} ${version}`);

              return download(version);
            },
          },
        },
        {
          provide: OPEN_VIEWER,
          useValue: async (canvas: HTMLCanvasElement, givenOptions: ViewerOptions) => {
            openedCanvases.push(canvas);

            if (!hasWebGl || refusesContexts || lostCanvases.has(canvas)) {
              return { kind: 'webgl_unavailable' };
            }

            const renderer = fakeRenderer();

            renderer.forceContextLoss.mockImplementation(() => lostCanvases.add(canvas));

            const viewer = new ViewerEngine(
              canvas,
              renderer as unknown as ViewerRenderer,
              givenOptions,
            );

            renderers.push(renderer);
            engines.push(viewer);
            viewerOptions.push(givenOptions);

            return { kind: 'ready', viewer };
          },
        },
      ],
    });

    const fixture = TestBed.createComponent(Page);

    fixture.componentInstance.source.set({ ...SOURCE, ...options.source });
    await settle(fixture);

    return fixture;
  }

  /** Loading takes a few turns: opening the viewer, the mesh, reading it. */
  async function settle(fixture: ComponentFixture<unknown>): Promise<void> {
    for (let turn = 0; turn < 5; turn++) {
      await fixture.whenStable();
      await new Promise((resolve) => setTimeout(resolve));
      fixture.detectChanges();
    }
  }

  const codes = (fixture: ComponentFixture<Page>) =>
    fixture.componentInstance.reports.at(-1)?.codes;

  const button = (fixture: ComponentFixture<unknown>, name: string) =>
    [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].find((candidate) =>
      `${candidate.textContent} ${candidate.ariaLabel}`.includes(name),
    );

  it('shows the shape with one tab stop for the view itself', async () => {
    const fixture = await open();
    const canvas = fixture.nativeElement.querySelector('canvas') as HTMLCanvasElement;

    expect(codes(fixture)).toEqual(['shown']);
    expect(canvas.tabIndex).toBe(0);
    expect(button(fixture, '2 shapes')).toBeDefined();
  });

  it('leaves everything else working without WebGL, and downloads nothing for it', async () => {
    const fixture = await open({ hasWebGl: false });

    expect(codes(fixture)).toEqual(['no_webgl']);
    expect(fixture.nativeElement.querySelector('img')).not.toBeNull();
    expect(loads).toEqual([]);

    (fixture.nativeElement.querySelector('#outside') as HTMLElement).click();
    expect(fixture.componentInstance.clicks).toBe(1);
  });

  it('frees the graphics context when the page is left', async () => {
    const fixture = await open();

    fixture.componentInstance.isThere.set(false);
    await settle(fixture);

    expect(renderers).toHaveLength(1);
    expect(renderers[0].dispose).toHaveBeenCalledOnce();
    expect(renderers[0].forceContextLoss).toHaveBeenCalledOnce();
  });

  it('uses the same context for another revision, and loads only when the file changes', async () => {
    const fixture = await open();

    // The page refreshes every minute with an equal answer.
    fixture.componentInstance.source.set({ ...SOURCE });
    await settle(fixture);
    expect(loads).toEqual(['f1 light']);

    fixture.componentInstance.source.set({ ...SOURCE, fileId: 'f2' });
    await settle(fixture);
    expect(loads).toEqual(['f1 light', 'f2 light']);
    expect(renderers).toHaveLength(1);
  });

  it('loads the full version without a word when it is small enough', async () => {
    const fixture = await open({ source: { full: { triangles: 400_000, bytes: 9e6 } } });

    expect(loads).toEqual(['f1 full']);
    expect(codes(fixture)).toEqual(['shown']);
  });

  it('loads the light version of a large file, and the full one only when asked', async () => {
    const fixture = await open({ source: { full: { triangles: 4e6, bytes: 212e6 } } });

    expect(codes(fixture)).toEqual(['light']);

    button(fixture, 'Open the full version')!.click();
    await settle(fixture);

    expect(loads).toEqual(['f1 light', 'f1 full']);
    expect(codes(fixture)).toEqual(['shown']);
  });

  const refusal = (code: string) =>
    throwError(() => new ApiProblem({ kind: 'problem', status: 404, code, detail: 'x' }));

  const fullFails = (version: MeshVersion) =>
    version === 'light' ? DONE : refusal('preview_failed');

  const press = async (fixture: ComponentFixture<unknown>, name: string) => {
    button(fixture, name)!.click();
    await settle(fixture);
  };

  const loseContext = async (fixture: ComponentFixture<unknown>) => {
    const canvas = fixture.nativeElement.querySelector('canvas') as HTMLCanvasElement;

    lostCanvases.add(canvas);
    canvas.dispatchEvent(new Event('webglcontextlost', { cancelable: true }));
    await settle(fixture);
  };

  it.each([
    ['asked for', LARGE, ['f1 light', 'f1 full', 'f1 light']],
    ['chosen by itself', SMALL, ['f1 full', 'f1 light']],
  ])('goes back to the light version when the full one, %s, fails', async (_, full, expected) => {
    const fixture = await open({ source: { full }, download: fullFails });

    if (full === LARGE) {
      await press(fixture, 'Open the full version');
    }

    await settle(fixture);

    expect(loads).toEqual(expected);
    expect(codes(fixture)).toEqual(['light']);
  });

  it('loads the light version after Stop during the full one', async () => {
    const fixture = await open({
      source: { full: LARGE },
      download: (version) => (version === 'light' ? DONE : NEVER),
    });

    await press(fixture, 'Open the full version');
    await press(fixture, 'Stop');
    expect(codes(fixture)).toEqual(['picture_only']);

    await press(fixture, 'Show in 3D');
    expect(loads).toEqual(['f1 light', 'f1 full', 'f1 light']);
    expect(codes(fixture)).toEqual(['light']);
  });

  it('loads the light version after the full one cost the graphics context', async () => {
    const fixture = await open({ source: { full: LARGE } });

    await press(fixture, 'Open the full version');
    await loseContext(fixture);
    expect(loads).toHaveLength(2);

    await press(fixture, 'Show in 3D');
    expect(loads).toEqual(['f1 light', 'f1 full', 'f1 light']);
    expect(codes(fixture)).toEqual(['light']);

    // Never the lost one again.
    expect(openedCanvases).toHaveLength(2);
    expect(openedCanvases[1]).toBe(fixture.nativeElement.querySelector('canvas'));
  });

  it('opens only the new canvas when the page shows another file at the same moment', async () => {
    const fixture = await open();

    await loseContext(fixture);
    button(fixture, 'Show in 3D')!.click();
    fixture.componentInstance.source.set({ ...SOURCE, fileId: 'f2' });
    await settle(fixture);

    expect(loads).toEqual(['f1 light', 'f2 light']);
    expect(openedCanvases).toHaveLength(2);
    expect(codes(fixture)).toEqual(['shown']);
  });

  it('offers 3D again when the context is lost a second time, or refused for now', async () => {
    const fixture = await open();

    await loseContext(fixture);
    refusesContexts = true;
    await press(fixture, 'Show in 3D');
    expect(codes(fixture)).toEqual(['picture_only']);

    refusesContexts = false;
    await press(fixture, 'Show in 3D');
    expect(codes(fixture)).toEqual(['shown']);

    await loseContext(fixture);
    await press(fixture, 'Show in 3D');
    expect(codes(fixture)).toEqual(['shown']);
  });

  const stillMakingFull = (version: MeshVersion) =>
    version === 'light' ? DONE : refusal('preview_not_ready');

  it('keeps the light version, and its way of looking, while the full one is made', async () => {
    const fixture = await open({ source: { full: LARGE }, download: stillMakingFull });

    await pick(fixture, 0);
    await press(fixture, 'Open the full version');

    expect(codes(fixture)).toEqual(['light', 'making']);
    expect(loads).toEqual(['f1 light', 'f1 full']);
    expect(fixture.componentInstance.chosen).toHaveLength(1);
    expect(button(fixture, 'Open the full version')).toBeUndefined();
  });

  it('shows the light version when a full one that comes by itself is still being made', async () => {
    const fixture = await open({ source: { full: SMALL }, download: stillMakingFull });

    expect(loads).toEqual(['f1 full', 'f1 light']);
    expect(codes(fixture)).toEqual(['light', 'making']);
  });

  it('closes a list opened from under the view with Escape, and gives the focus back', async () => {
    const fixture = await open({ source: { full: LARGE } });
    const root = fixture.nativeElement as HTMLElement;

    document.body.append(root);

    const opener = root.querySelector<HTMLElement>('[data-view-cell=light] button:last-child')!;

    opener.focus();
    opener.click();
    await settle(fixture);

    const list = root.querySelector('app-shapes-list')!;

    expect(list.contains(document.activeElement)).toBe(true);

    document.activeElement!.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }),
    );
    await settle(fixture);

    expect(root.querySelector('app-shapes-list')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  /** The fake renderer has no pictures to click on, so this is the click on a shape. */
  const pick = async (fixture: ComponentFixture<Page>, index: number) => {
    const { onPick } = viewerOptions[viewerOptions.length - 1];

    onPick!(engines.at(-1)!.components()[index].id);
    await settle(fixture);
  };

  it('tells the page when the chosen shape goes with the light mesh', async () => {
    const fixture = await open({ source: { full: LARGE } });
    const { chosen } = fixture.componentInstance;

    await pick(fixture, 0);
    expect(chosen.map((shape) => shape?.name)).toEqual(['Left half']);

    await press(fixture, 'Open the full version');
    expect(chosen).toHaveLength(2);
    expect(chosen[1]).toBeNull();
  });

  it('tells the page when the chosen shape is no longer among the shown ones', async () => {
    const fixture = await open();
    const page = fixture.componentInstance;

    await pick(fixture, 0);
    page.shown.set(['right']);
    await settle(fixture);
    expect(page.chosen.at(-1)).toBeNull();

    // It doesn't come back chosen by itself.
    page.shown.set(null);
    await settle(fixture);
    expect(page.chosen).toHaveLength(2);
  });

  it('follows the part that the page chose, also in the next mesh', async () => {
    const fixture = await open({ source: { full: LARGE } });
    const page = fixture.componentInstance;
    const marked = () =>
      engines[0]
        .components()
        .filter(({ highlighted }) => highlighted)
        .map(({ objectKey }) => objectKey);

    page.chosenKeys.set(['right']);
    await settle(fixture);
    expect(marked()).toEqual(['right']);

    await press(fixture, 'Open the full version');
    expect(marked()).toEqual(['right']);
    expect(page.chosen).toEqual([]);

    // The same part again takes the choice back.
    await pick(fixture, 1);
    expect(page.chosen).toEqual([null]);
    expect(marked()).toEqual([]);

    await pick(fixture, 0);
    page.shown.set(['right']);
    await settle(fixture);
    expect(page.chosen.at(-1)).toBeNull();
  });

  it('leaves the full screen when the graphics context is lost', async () => {
    const { prototype } = HTMLDialogElement;

    // The test environment has no modal dialogs.
    prototype.showModal ??= () => undefined;
    prototype.close ??= () => undefined;
    vi.spyOn(window, 'scrollTo').mockImplementation(() => undefined);

    const showModal = vi.spyOn(prototype, 'showModal').mockImplementation(() => undefined);
    const close = vi.spyOn(prototype, 'close').mockImplementation(() => undefined);
    const fixture = await open({ isPhone: true });

    await press(fixture, 'Full screen');
    expect(showModal).toHaveBeenCalledOnce();
    expect(close).not.toHaveBeenCalled();

    await loseContext(fixture);
    expect(close).toHaveBeenCalledOnce();
    expect(button(fixture, 'Show in 3D')).toBeDefined();

    vi.restoreAllMocks();
  });

  it('stops loading on Stop and starts again on Show in 3D', async () => {
    let cancelled = 0;
    const fixture = await open({
      download: () =>
        new Observable<MeshDownload>((subscriber) => {
          const waiting = NEVER.subscribe(subscriber);

          return () => {
            cancelled++;
            waiting.unsubscribe();
          };
        }),
    });

    button(fixture, 'Stop')!.click();
    await settle(fixture);
    expect(cancelled).toBe(1);
    expect(codes(fixture)).toEqual(['picture_only']);

    button(fixture, 'Show in 3D')!.click();
    await settle(fixture);
    expect(loads).toHaveLength(2);
  });

  it('hides a shape only for looking and brings it back', async () => {
    const fixture = await open();

    button(fixture, '2 shapes')!.click();
    await settle(fixture);
    (fixture.nativeElement.querySelector('[role=switch]') as HTMLElement).click();
    await settle(fixture);
    expect(engines[0].components().map(({ visible }) => visible)).toEqual([false, true]);

    button(fixture, 'Show all')!.click();
    await settle(fixture);
    expect(engines[0].components().every(({ visible }) => visible)).toBe(true);
  });

  it('gets a new canvas for "Show in 3D" after the context was lost', async () => {
    const fixture = await open();
    const canvas = fixture.nativeElement.querySelector('canvas') as HTMLCanvasElement;

    canvas.dispatchEvent(new Event('webglcontextlost', { cancelable: true }));
    await settle(fixture);
    expect(codes(fixture)).toEqual(['picture_only']);

    button(fixture, 'Show in 3D')!.click();
    await settle(fixture);

    expect(fixture.nativeElement.querySelector('canvas')).not.toBe(canvas);
    expect(renderers[0].dispose).toHaveBeenCalledOnce();
    expect(codes(fixture)).toEqual(['shown']);
  });
});
