import { BreakpointObserver, BreakpointState } from '@angular/cdk/layout';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { provideRouter } from '@angular/router';
import { BehaviorSubject, Observable, ReplaySubject, of } from 'rxjs';

import { FORM_SURFACES } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { OPEN_VIEWER } from '../../../shared/viewer/open-viewer';
import { PreviewMeshSource } from '../../../shared/viewer/preview-mesh-source';
import { fakeRenderer } from '../../../shared/viewer/testing/fake-viewer';
import { box, syntheticMesh } from '../../../shared/viewer/testing/synthetic-mesh';
import { ViewerEngine, ViewerRenderer } from '../../../shared/viewer/viewer-engine';
import { ComparePage } from './compare-page';
import { ComparePreviews } from './compare-previews';
import type { CompareRequest, CompareSide, Comparison } from './compare-types';

function side(label: string, change: Partial<CompareSide> = {}): CompareSide {
  return {
    modelId: 'm1',
    modelName: 'Sample',
    revisionId: label,
    label,
    status: 'poor_fit',
    isInUse: false,
    view: {
      title: `Sample, revision ${label}`,
      fileId: label,
      fileName: `${label}.stl`,
      standing: { kind: 'readable' },
      pictureUrl: `/picture-${label}`,
      full: null,
      holeCount: 0,
      isUnitAssumed: false,
    },
    factor: 1,
    unitOrigin: 'file',
    unit: null,
    ...change,
  };
}

function comparison(change: Partial<Comparison> = {}): Comparison {
  return {
    left: side('a'),
    right: side('c'),
    sameness: null,
    rows: [
      {
        key: 'height',
        left: { kind: 'length', mm: 18 },
        right: { kind: 'length', mm: 12 },
        difference: { code: 'height', mm: -6 },
      },
    ],
    ...change,
  };
}

describe('ComparePage', () => {
  let opened = 0;

  /** As in a browser: a canvas whose context is gone never gets a second one. */
  let lostCanvases = new WeakSet<HTMLCanvasElement>();

  let phoneLayout: BehaviorSubject<BreakpointState>;

  const meshDone = () => ({
    kind: 'done' as const,
    data: syntheticMesh([{ shape: box(1, 1, 1) }]),
  });

  async function open(
    shown: Comparison,
    inputs: Record<string, unknown> = {},
    hasWebGl = true,
    meshes: Observable<ReturnType<typeof meshDone>> = of(meshDone()),
  ) {
    opened = 0;
    lostCanvases = new WeakSet();
    phoneLayout = new BehaviorSubject<BreakpointState>({ matches: false, breakpoints: {} });

    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        { provide: BreakpointObserver, useValue: { observe: () => phoneLayout } },
        { provide: FORM_SURFACES, useExisting: Surfaces },
        {
          provide: PreviewMeshSource,
          useValue: { load: () => meshes },
        },
        {
          provide: OPEN_VIEWER,
          useValue: async (
            canvas: HTMLCanvasElement,
            options: ConstructorParameters<typeof ViewerEngine>[2],
          ) => {
            opened++;

            const renderer = fakeRenderer() as unknown as ViewerRenderer;

            return hasWebGl && !lostCanvases.has(canvas)
              ? { kind: 'ready', viewer: new ViewerEngine(canvas, renderer, options) }
              : { kind: 'webgl_unavailable' };
          },
        },
      ],
    });

    const fixture = TestBed.createComponent(ComparePage);
    const given = { comparison: shown, leftChoices: [], rightChoices: [], ...inputs };

    for (const [name, value] of Object.entries(given)) {
      fixture.componentRef.setInput(name, value);
    }

    await settle(fixture);

    return fixture;
  }

  async function settle(fixture: ComponentFixture<unknown>): Promise<void> {
    for (let turn = 0; turn < 5; turn++) {
      await fixture.whenStable();
      await new Promise((resolve) => setTimeout(resolve));
      fixture.detectChanges();
    }
  }

  const button = (fixture: ComponentFixture<unknown>, name: string) =>
    [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].find((candidate) =>
      `${candidate.textContent} ${candidate.ariaLabel}`.includes(name),
    );

  it('draws both revisions in one graphics context', async () => {
    const fixture = await open(comparison());

    expect(opened).toBe(1);
    expect(fixture.nativeElement.querySelectorAll('canvas')).toHaveLength(1);
    expect(button(fixture, 'Overlay')!.ariaDisabled).toBeNull();
  });

  it('gets both back in one new context when the sides change at the same moment', async () => {
    const fixture = await open(comparison());
    const canvas = fixture.nativeElement.querySelector('canvas') as HTMLCanvasElement;

    lostCanvases.add(canvas);
    canvas.dispatchEvent(new Event('webglcontextlost', { cancelable: true }));
    await settle(fixture);
    expect(fixture.nativeElement.querySelectorAll('img')).toHaveLength(2);

    button(fixture, 'Show in 3D')!.click();
    fixture.componentRef.setInput('comparison', comparison({ left: side('c'), right: side('a') }));
    await settle(fixture);

    expect(opened).toBe(2);
    expect(fixture.nativeElement.querySelectorAll('img')).toHaveLength(0);
    expect(button(fixture, 'Overlay')!.ariaDisabled).toBeNull();
  });

  it('shows both saved pictures and the table without WebGL, with Overlay in grey', async () => {
    const fixture = await open(comparison(), { shown: 'overlay' }, false);
    const overlay = button(fixture, 'Overlay')!;

    expect(fixture.nativeElement.querySelectorAll('img')).toHaveLength(2);
    expect(fixture.nativeElement.querySelectorAll('tbody tr')).toHaveLength(1);
    expect(overlay.getAttribute('aria-disabled')).toBe('true');
    expect(overlay.getAttribute('aria-pressed')).toBe('false');
    expect(overlay.getAttribute('aria-describedby')).toBeTruthy();
  });

  it('draws on a phone what its text says, wherever the slider was', async () => {
    const fixture = await open(comparison(), { shown: 'overlay' });
    const slider = fixture.nativeElement.querySelector('input[type=range]') as HTMLInputElement;
    const previews = fixture.debugElement.query(By.directive(ComparePreviews))
      .componentInstance as ComparePreviews;

    slider.value = '20';
    slider.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    expect(previews.standsOut()).toBe(20);

    phoneLayout.next({ matches: true, breakpoints: {} });
    fixture.detectChanges();
    expect(previews.standsOut()).toBeGreaterThan(50);
  });

  it('says that the scale differs once both shapes are there, also on a phone', async () => {
    const meshes = new ReplaySubject<ReturnType<typeof meshDone>>(1);
    const unknown = side('a', { factor: null, unitOrigin: 'unknown' });
    const fixture = await open(comparison({ left: unknown }), {}, true, meshes);
    const says = (words: string) =>
      (fixture.nativeElement as HTMLElement).textContent!.includes(words);
    const showPhone = async (matches: boolean) => {
      phoneLayout.next({ matches, breakpoints: {} });
      await settle(fixture);
    };

    expect(says('Not at the same scale')).toBe(false);
    await showPhone(true);
    expect(says('The view stays still')).toBe(true);

    meshes.next(meshDone());
    await settle(fixture);
    expect(says('Not at the same scale')).toBe(true);
    expect(says('The view stays still')).toBe(false);

    await showPhone(false);
    expect(says('Not at the same scale')).toBe(true);
  });

  it('asks the page to use the revision on the right, and says when to ask first', async () => {
    const fixture = await open(comparison(), { actions: ['use'] });
    const requests: CompareRequest[] = [];

    fixture.componentInstance.requested.subscribe((request) => requests.push(request));
    button(fixture, 'Use revision c')!.click();

    expect(requests).toEqual([{ action: 'use', revisionId: 'c', asksFirst: true }]);
  });

  it('has no button for what the page cannot do yet', async () => {
    const units = { left: side('a', { unitOrigin: 'owner', unit: 'mm' }) };
    const fixture = await open(
      comparison({ ...units, right: side('c', { unitOrigin: 'assumed' }) }),
    );

    expect(button(fixture, 'Use revision')).toBeUndefined();
    expect(button(fixture, 'Set the unit')).toBeUndefined();

    fixture.componentRef.setInput('actions', ['set_unit']);
    fixture.detectChanges();
    expect(button(fixture, 'Set the unit of c')).toBeDefined();
  });

  it('offers no Swap and no Use between two models', async () => {
    const fixture = await open(comparison({ right: side('1', { modelId: 'm2' }) }), {
      actions: ['use', 'print'],
    });

    expect(button(fixture, 'Swap')).toBeUndefined();
    expect(button(fixture, 'revision 1')).toBeUndefined();
  });
});
