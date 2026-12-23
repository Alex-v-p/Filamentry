import type { FullMesh } from './view-source';

/** Above these a full mesh may freeze the page (docs/design/D2.md, "3D view"; D9.md for the MB). */
const COMPUTER = { triangles: 1_000_000, bytes: 50_000_000 };
const PHONE_OR_TABLET = { triangles: 300_000, bytes: 15_000_000 };

export function isTooLarge(mesh: FullMesh, isPhoneOrTablet: boolean): boolean {
  const limit = isPhoneOrTablet ? PHONE_OR_TABLET : COMPUTER;

  return mesh.triangles > limit.triangles || mesh.bytes > limit.bytes;
}
