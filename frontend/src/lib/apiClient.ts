export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface ApiClientOptions {
  baseUrl: string;
  getToken: () => Promise<string | null>;
  onUnauthorized: () => void | Promise<void>;
  fetchImpl?: typeof fetch;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** An object is sent as JSON, a file as it is. */
  body?: object | Blob;
  /** Signing in: no token is sent, and a 401 means a wrong password, not an ended session. */
  anonymous?: boolean;
}

/** FastAPI sends `detail` as a string, or as a list of validation errors. */
export function errorMessage(data: unknown, status: number): string {
  const detail = (data as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((item: { msg?: string }) => (item.msg ?? "Invalid value").replace(/^Value error, /, ""))
      .join("; ");
  }
  return `Something went wrong (error ${status}). Please try again.`;
}

export function callNowErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return "They are already on a call. Wait for it to finish.";
    if (error.status === 403) return "There are no extra calls left this month.";
  }
  return error instanceof Error ? error.message : "The call could not be placed.";
}

export function createApiClient(options: ApiClientOptions) {
  const baseUrl = options.baseUrl.replace(/\/+$/, "");

  async function send(path: string, { method = "GET", body, anonymous }: RequestOptions): Promise<Response> {
    const token = anonymous ? null : await options.getToken();
    const headers: Record<string, string> = {};
    if (token) headers.Authorization = `Bearer ${token}`;
    const file = body instanceof Blob ? body : null;
    if (body) headers["Content-Type"] = file ? file.type : "application/json";

    let response: Response;
    try {
      // Looked up per call: an unbound global fetch throws in browsers when stored on an object.
      const doFetch = options.fetchImpl ?? fetch;
      response = await doFetch(`${baseUrl}${path}`, {
        method,
        headers,
        body: file ?? (body ? JSON.stringify(body) : undefined),
      });
    } catch {
      throw new ApiError("Cannot reach the server. Check your connection and that the API is running.", 0);
    }

    if (!response.ok) {
      const data: unknown = await response.json().catch(() => null);
      if (response.status === 401 && !anonymous) await options.onUnauthorized();
      throw new ApiError(errorMessage(data, response.status), response.status);
    }
    return response;
  }

  return {
    async request<T>(path: string, requestOptions: RequestOptions = {}): Promise<T> {
      const response = await send(path, requestOptions);
      if (response.status === 204) return undefined as T;
      return (await response.json()) as T;
    },
    async requestBlob(path: string, requestOptions: RequestOptions = {}): Promise<Blob> {
      return (await send(path, requestOptions)).blob();
    },
  };
}
