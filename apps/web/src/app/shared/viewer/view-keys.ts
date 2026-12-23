import type { ViewerEngine } from './viewer-engine';

const TURN = Math.PI / 18;
const MOVE = 0.08;
const ZOOM = 1.2;

/** Which way each arrow points: right and up are positive. */
const ARROWS: Record<string, readonly [right: number, up: number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, 1],
  ArrowDown: [0, -1],
};

/** Arrows turn, Shift with arrows moves, + and − zoom, 0 fits (D2.md, "Keyboard"). */
export function handleViewKey(event: KeyboardEvent, viewer: ViewerEngine | null): void {
  // Ctrl and + is the browser's own zoom, Alt and an arrow its Back.
  if (!viewer || event.ctrlKey || event.metaKey || event.altKey) {
    return;
  }

  const arrow = ARROWS[event.key];

  if (arrow) {
    const [right, up] = arrow;

    // The view goes where the arrow points, so what is in it goes the other way.
    if (event.shiftKey) {
      viewer.panBy(right * MOVE, up * MOVE);
    } else {
      viewer.rotateBy(right * TURN, up * TURN);
    }
  } else if (event.key === '+' || event.key === '=') {
    viewer.zoomBy(ZOOM);
  } else if (event.key === '-') {
    viewer.zoomBy(1 / ZOOM);
  } else if (event.key === '0') {
    viewer.fit();
  } else {
    return;
  }

  event.preventDefault();
}
