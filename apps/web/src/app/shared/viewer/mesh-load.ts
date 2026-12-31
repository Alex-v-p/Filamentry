import { Signal, signal } from '@angular/core';
import { Subscription } from 'rxjs';

import { ApiProblem } from '../../core/api/problem';
import type { MeshVersion, PreviewMeshSource } from './preview-mesh-source';
import { InvalidMeshError } from './viewer-types';

export type MeshLoadState =
  | { kind: 'idle' }
  | { kind: 'loading'; loaded: number; total: number | null }
  | { kind: 'shown' }
  /** The light version, while the server still makes the full one; asked again by itself. */
  | { kind: 'shown_light' }
  | { kind: 'stopped' }
  /** No answer, or an answer that isn't about the shape. */
  | { kind: 'failed'; isConnection: boolean }
  /** The server is still working on the preview; asked again by itself. */
  | { kind: 'making' }
  /** It should have been there long ago. */
  | { kind: 'overdue' }
  | { kind: 'unreadable' }
  /** Only the full version has trouble. The light one of the same file may still be fine. */
  | { kind: 'full_failed' };

export interface MeshRequest {
  fileId: string;
  version: MeshVersion;
}

const ASK_AGAIN_MS = 10_000;

/** "Longer than 10 minutes: it says the preview couldn't be made" (board G8.13). */
const OVERDUE_AFTER_MS = 10 * 60_000;

/** Fetches one preview mesh and hands it to the viewer, and says how that goes. */
export class MeshLoad {
  readonly state: Signal<MeshLoadState>;

  private readonly current = signal<MeshLoadState>({ kind: 'idle' });

  private subscription: Subscription | null = null;

  private timer: ReturnType<typeof setTimeout> | undefined;

  /** Raised on every start and stop, so that nothing of an earlier attempt arrives late. */
  private attempt = 0;

  /** The light version of the requested file is in the view. */
  private isLightShown = false;

  /** When the making began, by the clock of this device. */
  private makingSinceMs: number | null = null;

  constructor(
    private readonly source: PreviewMeshSource,
    /** Makes the view ready before anything is fetched; false when this browser has no 3D. */
    private readonly prepare: () => Promise<boolean>,
    /** Resolves with false when the view no longer wants this mesh. */
    private readonly show: (data: ArrayBuffer, version: MeshVersion) => Promise<boolean>,
  ) {
    this.state = this.current.asReadonly();
  }

  /**
   * While the server still makes a full version, the light one takes its place. `isLightShown` says
   * that the view kept it, so that it isn't fetched again.
   */
  start(request: MeshRequest, { isLightShown = false } = {}): void {
    this.cancel();
    this.isLightShown = isLightShown;
    this.makingSinceMs = null;
    this.current.set({ kind: 'loading', loaded: 0, total: null });
    void this.prepareAndFetch(request);
  }

  /** The owner pressed Stop. */
  stop(): void {
    this.cancel();
    this.current.set({ kind: 'stopped' });
  }

  /** Leaves nothing running and nothing to say. */
  reset(): void {
    this.cancel();
    this.current.set({ kind: 'idle' });
  }

  private cancel(): void {
    this.attempt++;
    this.subscription?.unsubscribe();
    this.subscription = null;
    clearTimeout(this.timer);
  }

  private async prepareAndFetch(request: MeshRequest): Promise<void> {
    const attempt = this.attempt;
    let next: MeshLoadState | null = null;

    try {
      next = (await this.prepare()) ? null : { kind: 'idle' };
    } catch {
      // The code of the 3D view is itself a download.
      next = { kind: 'failed', isConnection: true };
    }

    if (attempt !== this.attempt) {
      return;
    }

    if (next) {
      this.current.set(next);
    } else {
      this.fetch(request);
    }
  }

  private fetch(request: MeshRequest): void {
    const attempt = this.attempt;

    this.download(request.fileId, request.version, {
      done: (data) => void this.handOver(data, request, attempt),
      refused: (problem) => this.refused(problem, request),
    });
  }

  /** Whatever goes wrong with it, the full version may still come and is asked for again. */
  private fetchLightMeanwhile(request: MeshRequest): void {
    const attempt = this.attempt;

    const waitWithoutModel = () => {
      this.current.set({ kind: 'making' });
      this.askAgainLater(request);
    };

    const showLight = async (data: ArrayBuffer) => {
      const isShown = await this.show(data, 'light').catch(() => false);

      if (attempt !== this.attempt) {
        return;
      }

      if (isShown) {
        this.isLightShown = true;
        this.waitBesideLight(request);
      } else {
        waitWithoutModel();
      }
    };

    this.download(request.fileId, 'light', {
      done: (data) => void showLight(data),
      refused: waitWithoutModel,
    });
  }

  private waitBesideLight(request: MeshRequest): void {
    this.current.set({ kind: 'shown_light' });
    this.askAgainLater(request);
  }

  private download(
    fileId: string,
    version: MeshVersion,
    on: { done: (data: ArrayBuffer) => void; refused: (problem: ApiProblem) => void },
  ): void {
    // Kept before it starts, because a refusal can start the next download at once.
    const subscription = new Subscription();

    this.subscription = subscription;
    subscription.add(
      this.source.load(fileId, version).subscribe({
        next: (download) => {
          if (download.kind === 'done') {
            on.done(download.data);
          } else if (this.current().kind !== 'shown_light') {
            // Beside the light version the full one arrives without taking the model away.
            this.current.set({
              kind: 'loading',
              loaded: download.loaded,
              total: download.total,
            });
          }
        },
        error: (error: unknown) => on.refused(ApiProblem.from(error)),
      }),
    );
  }

  private async handOver(data: ArrayBuffer, request: MeshRequest, attempt: number): Promise<void> {
    let next: MeshLoadState;

    try {
      next = (await this.show(data, request.version)) ? { kind: 'shown' } : { kind: 'idle' };
    } catch (error) {
      next = failureOf(
        request,
        error instanceof InvalidMeshError
          ? { kind: 'unreadable' }
          : { kind: 'failed', isConnection: false },
      );
    }

    if (attempt === this.attempt) {
      this.current.set(next);
    }
  }

  private refused(problem: ApiProblem, request: MeshRequest): void {
    if (problem.code === 'preview_failed') {
      this.current.set(failureOf(request, { kind: 'unreadable' }));
      return;
    }

    if (problem.isConnectionProblem && this.current().kind === 'shown_light') {
      // No reason to take the light version away.
      this.askAgainLater(request);
      return;
    }

    if (problem.code !== 'preview_not_ready') {
      this.current.set(
        failureOf(request, { kind: 'failed', isConnection: problem.isConnectionProblem }),
      );
      return;
    }

    const waitedMs = problem.context['waited_ms'];

    // Without word from the server it counts from its first answer.
    this.makingSinceMs =
      typeof waitedMs === 'number' ? Date.now() - waitedMs : (this.makingSinceMs ?? Date.now());

    if (Date.now() - this.makingSinceMs >= OVERDUE_AFTER_MS) {
      this.current.set(failureOf(request, { kind: 'overdue' }));
      return;
    }

    if (request.version === 'light') {
      this.current.set({ kind: 'making' });
      this.askAgainLater(request);
    } else if (this.isLightShown) {
      this.waitBesideLight(request);
    } else {
      this.fetchLightMeanwhile(request);
    }
  }

  private askAgainLater(request: MeshRequest): void {
    this.timer = setTimeout(() => {
      // Nobody is waiting for it in a hidden tab.
      if (document.hidden) {
        this.askAgainLater(request);
      } else {
        this.fetch(request);
      }
    }, ASK_AGAIN_MS);
  }
}

/** A lost connection would stop the light version too. */
function failureOf(request: MeshRequest, failure: MeshLoadState): MeshLoadState {
  const isConnection = failure.kind === 'failed' && failure.isConnection;

  return request.version === 'full' && !isConnection ? { kind: 'full_failed' } : failure;
}
