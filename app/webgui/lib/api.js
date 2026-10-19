import {messageText, t as tr} from "./i18n.js";
// Same-origin gateway adapter. UI components should not need to know whether
// they are served by DesktopApp (8765) or the standalone WebServer (8000).

export const API = "";

export class ApiError extends Error {
  constructor(message, { code = "request_failed", status = 0, retryable = false, params = {}, detail = "" } = {}) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.params = params;
    this.status = status;
    this.retryable = retryable;
    this.detail = detail;
  }
}

function retryableStatus(status) { return status === 408 || status === 425 || status === 429 || status >= 500; }

async function responseMessage(response) {
  const type = response.headers?.get?.("content-type") || "";
  if (type.includes("application/json")) {
    const data = await response.json().catch(() => null);
    return {message:typeof data?.message === "string" ? data.message : typeof data?.detail === "string" ? data.detail : tr("errors.requestFailed"),
      detail:typeof data?.detail === "string" ? data.detail : "",
      code:typeof data?.code === "string" ? data.code : response.status===422 ? "errors.validation" : `http_${response.status}`,
      params:data?.params && typeof data.params === "object" && !Array.isArray(data.params) ? data.params : {}};
  }
  return {message:await response.text().catch(()=>"") || tr("errors.requestFailed"),code:`http_${response.status}`};
}

export async function responseError(response) {
  const problem=await responseMessage(response);
  return new ApiError(problem.message,{code:problem.code,params:problem.params,detail:problem.detail,
    status:response.status,retryable:retryableStatus(response.status)});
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
    throw await responseError(response);
  }
  return response.json();
}

/** Known codes follow the locale; unknown failures retain their actual reason. */
export function errorMessage(error, fallback = tr("errors.requestFailed")) {
  const statusCode={402:"errors.modelBalance",408:"errors.timeout",429:"errors.rateLimit",504:"errors.timeout"}[error?.status];
  if (statusCode && !error?.code?.startsWith("errors.")) return tr(statusCode);
  return messageText(error, statusCode ? tr(statusCode) : fallback);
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
