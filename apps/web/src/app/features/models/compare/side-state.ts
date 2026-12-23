/** What stands in the place of a preview on the Compare page, and when Overlay can't be used. */

import type { IconName } from '../../../shared/ui/icon/icons';
import type { MeshLoadState } from '../../../shared/viewer/mesh-load';
import type { MeshInfo } from '../../../shared/viewer/viewer-types';
import type { CompareSide } from './compare-types';

export type SideState =
  | { kind: 'shown' }
  | { kind: 'loading' }
  | { kind: 'picture'; url: string }
  | { kind: 'words'; icon: IconName | 'busy'; text: string; canRetry: boolean };

export interface SideFacts {
  side: CompareSide;
  /** The other side has no file either. */
  isBothWithoutFile: boolean;
  load: MeshLoadState;
  canDraw: boolean;
}

export function sideState({ side, isBothWithoutFile, load, canDraw }: SideFacts): SideState {
  const { view } = side;

  if (!view) {
    return words('file', isBothWithoutFile ? 'No file yet' : 'No file yet, so no preview');
  }

  switch (view.standing.kind) {
    case 'readable':
      break;
    case 'no_shape':
      return words('file', 'No shape yet');
    case 'not_opened':
      return words('file', view.fileName);
    case 'too_big':
      return words('warn', view.fileName);
    case 'unreachable':
      return view.pictureUrl
        ? { kind: 'picture', url: view.pictureUrl }
        : words('nolink', 'Your files can’t be reached');
  }

  if (!canDraw) {
    return view.pictureUrl
      ? { kind: 'picture', url: view.pictureUrl }
      : words('file', view.fileName);
  }

  switch (load.kind) {
    case 'shown':
    case 'shown_light':
      return { kind: 'shown' };
    case 'idle':
    case 'loading':
      return { kind: 'loading' };
    case 'stopped':
    case 'failed':
    case 'full_failed':
      return words('warn', 'The preview didn’t load', true);
    case 'making':
      return words('busy', 'Making a preview');
    case 'overdue':
      return words('warn', 'The preview couldn’t be made', true);
    case 'unreadable':
      return words('warn', 'This shape can’t be read');
  }
}

function words(icon: IconName | 'busy', text: string, canRetry = false): SideState {
  return { kind: 'words', icon, text, canRetry };
}

/** Why Overlay is grey, or `null` when it can be used, also while the previews load. */
export function overlayProblem(
  sides: readonly CompareSide[],
  states: readonly SideState[],
  hasWebGl: boolean,
): string | null {
  if (!hasWebGl) {
    return 'This browser can’t show 3D';
  }

  if (states.some((state) => state.kind !== 'shown' && state.kind !== 'loading')) {
    return 'Overlay needs both previews.';
  }

  // One on the other at a made-up scale would show differences that aren't there.
  return sides.some((side) => side.factor === null) ? 'Size unknown' : null;
}

/**
 * The factors to draw with. A side whose unit is unknown is drawn as large as the other one, so that
 * its numbers are never taken for millimetres; the page then doesn't call that the same scale.
 */
export function drawingFactors(
  left: { factor: number | null; info: MeshInfo | null },
  right: { factor: number | null; info: MeshInfo | null },
): { left: number; right: number } {
  const longest = (info: MeshInfo | null) =>
    info ? Math.max(info.size.x, info.size.y, info.size.z) || 1 : 1;
  const like = (other: typeof left, info: MeshInfo | null) =>
    ((other.factor ?? 1) * longest(other.info)) / longest(info);

  return {
    left: left.factor ?? (right.factor === null ? 1 / longest(left.info) : like(right, left.info)),
    right:
      right.factor ?? (left.factor === null ? 1 / longest(right.info) : like(left, right.info)),
  };
}
