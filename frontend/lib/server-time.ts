/**
 * Times from the backend are UTC but sent without a zone (Postgres naive
 * timestamps, e.g. "2026-11-28T17:58:48.89"). Without one, the browser reads
 * them as local time - 7 hours off in Vietnam. Every server time goes through
 * these helpers.
 */

/** The server time as an ISO string with its UTC zone ("…Z"). Values that
 * already carry a zone are returned unchanged. */
export function serverIso(value: string): string {
  return /[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`;
}

/** The server time as a Date. */
export function serverDate(value: string): Date {
  return new Date(serverIso(value));
}

/** The server time in milliseconds; 0 when missing or unreadable. */
export function serverTime(value: string | null | undefined): number {
  if (!value) return 0;
  const time = Date.parse(serverIso(value));
  return Number.isNaN(time) ? 0 : time;
}
