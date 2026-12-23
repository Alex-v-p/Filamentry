import { Component, signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { NEVER, Observable, of } from 'rxjs';

import { OPEN_VIEWER } from '../../../shared/viewer/open-viewer';
import { MeshDownload, PreviewMeshSource } from '../../../shared/viewer/preview-mesh-source';
import { fakeRenderer } from '../../../shared/viewer/testing/fake-viewer';
import { box, syntheticMesh } from '../../../shared/viewer/testing/synthetic-mesh';
import { ViewerEngine, ViewerRenderer } from '../../../shared/viewer/viewer-engine';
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
        (state)="reports.push($event)"
        (shapeChosen)="chosen.push($event)"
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

  clicks = 0;
}

function mesh(): ArrayBuffer {
  return syntheticMesh([
    { name: 'Left half', shape: box(10, 10, 10) },
    { name: 'Right half', shape: box(10, 10, 10), at: [20, 0, 0] },
  ]);
}

describe('ModelView', () => {
  const loads: string[] = [];

  let renderers: ReturnType<typeof fakeRenderer>[] = [];

  let engines: ViewerEngine[] = [];

  beforeEach(() => {
    loads.length = 0;
    renderers = [];
    engines = [];
    localStorage.clear();
  });

  async function open(
    options: {
      hasWebGl?: boolean;
      source?: Partial<ModelViewSource>;
      download?: () => Observable<MeshDownload>;
    } = {},
  ): Promise<ComponentFixture<Page>> {
    const { hasWebGl = true, download = () => of({ kind: 'done' as const, data: mesh() }) } =
      options;

    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        {
          provide: PreviewMeshSource,
          useValue: {
            load: (fileId: string, version: string) => {
              loads.push(`${fileId} ${version}`);

              return download();
            },
          },
        },
        {
          provide: OPEN_VIEWER,
          useValue: async (
            canvas: HTMLCanvasElement,
            viewerOptions: ConstructorParameters<typeof ViewerEngine>[2],
          ) => {
            if (!hasWebGl) {
              return { kind: 'webgl_unavailable' };
            }

            const renderer = fakeRenderer();
            const viewer = new ViewerEngine(
              canvas,
              renderer as unknown as ViewerRenderer,
              viewerOptions,
            );

            renderers.push(renderer);
            engines.push(viewer);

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
