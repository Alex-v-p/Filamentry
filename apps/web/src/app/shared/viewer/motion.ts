const DURATION_MS = 200;

/** One short movement at a time. Nothing here ever repeats or goes on by itself. */
export class Motion {
  private frame: number | null = null;

  private step: ((progress: number) => void) | null = null;

  constructor(private readonly mayAnimate: () => boolean) {}

  /** Calls `step` from 0 to 1, or once with 1 when nothing may move. */
  run(step: (progress: number) => void): void {
    this.finish();

    if (!this.mayAnimate()) {
      step(1);
      return;
    }

    this.step = step;
    const startedAt = performance.now();

    const next = () => {
      const share = Math.min(1, (performance.now() - startedAt) / DURATION_MS);

      this.frame = share < 1 ? requestAnimationFrame(next) : null;

      // Quick at first and slow at the end.
      step(1 - (1 - share) ** 3);

      if (share === 1) {
        this.step = null;
      }
    };

    this.frame = requestAnimationFrame(next);
  }

  /** Jumps to the end of what is moving. */
  finish(): void {
    const step = this.step;

    this.cancel();
    step?.(1);
  }

  /** Stops where it is, because the owner takes over. */
  cancel(): void {
    if (this.frame !== null) {
      cancelAnimationFrame(this.frame);
    }

    this.frame = null;
    this.step = null;
  }
}
