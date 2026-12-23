/**
 * Whether the service refused a request, which then changed nothing. After a
 * failure of the server or the connection nobody knows what was done.
 */
export const isRefusal = (error: unknown) =>
  Number((error as { status?: number } | null)?.status) < 500;
