export const SIGN_IN_PATH = '/sign-in';

export const SETUP_PATH = '/setup';

export const RETURN_URL_PARAM = 'returnTo';

const PLACEHOLDER_ORIGIN = 'http://app.invalid';

/**
 * Where to go after signing in. Only a path inside this app is accepted, so that a crafted link
 * cannot send the owner to another site.
 */
export function safeReturnUrl(value: unknown): string {
  // Browsers read "\" as "/" and drop tabs and newlines, which can turn a path into a host.
  if (typeof value !== 'string' || !value.startsWith('/') || /[\\\u0000-\u001f]/.test(value)) {
    return '/';
  }

  if (value.startsWith('//')) {
    return '/';
  }

  const url = new URL(value, PLACEHOLDER_ORIGIN);
  const isAuthPage = url.pathname === SIGN_IN_PATH || url.pathname === SETUP_PATH;

  if (url.origin !== PLACEHOLDER_ORIGIN || url.pathname.startsWith('//') || isAuthPage) {
    return '/';
  }

  return value;
}
