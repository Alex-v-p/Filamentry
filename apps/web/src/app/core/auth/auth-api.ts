/**
 * TO BE REPLACED: the auth endpoints are not in the generated `paths` type yet. These types and
 * calls follow docs/architecture/README.md, "Contracts between the API and the web app". Once
 * the client is regenerated, `SessionStore` can use `ApiClient` and this file can go.
 */
import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export type SessionState = 'setup_required' | 'signed_out' | 'signed_in';

export interface SessionInfo {
  state: SessionState;
  auth_enabled: boolean;
  expires_at: string | null;
  csrf_token: string | null;
}

@Injectable({ providedIn: 'root' })
export class AuthApi {
  private readonly http = inject(HttpClient);

  session(): Observable<SessionInfo> {
    return this.http.get<SessionInfo>('/api/v1/auth/session');
  }

  setup(body: { setup_token: string; password: string }): Observable<SessionInfo> {
    return this.http.post<SessionInfo>('/api/v1/auth/setup', body);
  }

  signIn(body: { password: string }): Observable<SessionInfo> {
    return this.http.post<SessionInfo>('/api/v1/auth/sign-in', body);
  }

  signOut(): Observable<SessionInfo> {
    return this.http.post<SessionInfo>('/api/v1/auth/sign-out', {});
  }

  changePassword(body: {
    current_password: string;
    new_password: string;
  }): Observable<SessionInfo> {
    return this.http.post<SessionInfo>('/api/v1/auth/change-password', body);
  }
}
