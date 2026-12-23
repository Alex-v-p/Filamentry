/** An engine that draws nothing, for tests without a graphics card. */

import { vi } from 'vitest';

import { ViewerEngine, ViewerRenderer } from '../viewer-engine';
import type { ViewerOptions } from '../viewer-types';

export function fakeRenderer() {
  return {
    setSize: vi.fn(),
    setPixelRatio: vi.fn(),
    setViewport: vi.fn(),
    setScissor: vi.fn(),
    setScissorTest: vi.fn(),
    setClearColor: vi.fn(),
    render: vi.fn(),
    dispose: vi.fn(),
    forceContextLoss: vi.fn(),
  };
}

export const COLORS = { model: '#888888', highlight: '#ff0000', holes: '#ff00ff' };

export function fakeEngine(options: Partial<ViewerOptions> = {}) {
  const renderer = fakeRenderer();
  const canvas = document.createElement('canvas');
  const viewer = new ViewerEngine(canvas, renderer as unknown as ViewerRenderer, {
    colors: COLORS,
    ...options,
  });

  viewer.resize(800, 400, 1);

  return { viewer, renderer, canvas };
}
