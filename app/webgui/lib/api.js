// Same-origin gateway adapter. UI components should not need to know whether
// they are served by DesktopApp (8765) or the standalone WebServer (8000).

export const API = "";

export class ApiError extends Error {
  constructor(message, { code = "request_failed", status = 0, retryable = false } = {}) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.retryable = retryable;
  }
}

function retryableStatus(status) { return status === 408 || status === 425 || status === 429 || status >= 500; }

async function responseMessage(response) {
  const type = response.headers?.get?.("content-type") || "";
  if (type.includes("application/json")) {
    const data = await response.json().catch(() => null);
    if (data && typeof data.detail === "string") return data.detail;
    if (data && typeof data.message === "string") return data.message;
  }
  return (await response.text().catch(() => "")) || `Request failed (${response.status})`;
}

export async function requestJson(path, options = {}) {
  let response;
  try {
    response = await fetch(API + path, options);
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new ApiError(error?.message || "Network request failed", { code: "network_error", retryable: true });
  }
  if (!response.ok) {
    const message = await responseMessage(response);
    throw new ApiError(message, {
      code: `http_${response.status}`,
      status: response.status,
      retryable: retryableStatus(response.status),
    });
  }
  return response.json();
}

/**
 * The sentence to show for a failed request.
 *
 * A server-authored `detail` is written for users, so it stands alone. A
 * transport failure is not ("Failed to fetch" tells a user nothing), so the
 * caller's sentence is shown and the detail belongs in the console. Never
 * concatenate the two: that is how "Couldn't check your sign-in status.
 * Failed to fetch" reached the screen.
 */
export function errorMessage(error, fallback) {
  return error?.name === "ApiError" && error.status ? error.message : fallback;
}

/** Parse newline-delimited Server-Sent Events without losing the final frame. */
export async function* parseSSE(reader) {
  const decoder = new TextDecoder();
  let buffer = "";
  const consume = function* (text) {
    for (const raw of text.split(/\r?\n/)) {
      const line = raw.trimEnd();
      if (!line.startsWith("data:")) continue;
      const payload = line.slice(5).trimStart();
      if (!payload || payload === "[DONE]") continue;
      try { yield JSON.parse(payload); } catch (e) { /* partial/non-JSON frames are ignored */ }
    }
  };
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split(/\r?\n/);
    buffer = lines.pop() || "";
    yield* consume(lines.join("\n"));
  }
  buffer += decoder.decode();
  if (buffer) yield* consume(buffer);
}
