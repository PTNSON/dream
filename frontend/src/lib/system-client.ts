export class SystemRequestError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

export async function systemRequest<T>(
  path: string,
  options?: RequestInit,
): Promise<T> {
  const response = await fetch(`/api/system/${path}`, {
    cache: "no-store",
    ...options,
    headers: {
      ...(options?.body ? { "Content-Type": "application/json" } : {}),
      ...options?.headers,
    },
  });
  const data = await response.json();
  if (!response.ok)
    throw new SystemRequestError(
      data.detail ?? "Could not load System configuration.",
      response.status,
    );
  return data as T;
}
export const putSystem = <T>(path: string, body: unknown) =>
  systemRequest<T>(path, { method: "PUT", body: JSON.stringify(body) });
