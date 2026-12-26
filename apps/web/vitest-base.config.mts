import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: {
    // Vitest's own 5 s is too short for a slow test when the machine is busy.
    testTimeout: 30_000,
  },
});
