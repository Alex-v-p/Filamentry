/** The two `http` notes of the session answer (docs/architecture/README.md, "Session"). */
import type { SessionInfo } from '../auth/auth-api';

// ASSUMPTION(session-transport): the session answer carries these two flags; the hand-written
// `SessionInfo` type does not list them yet.
export interface SessionTransport {
  insecure_transport?: boolean;

  insecure_cookie?: boolean;
}

export function transportOf(session: SessionInfo | null): SessionTransport {
  return (session ?? {}) as SessionTransport;
}
