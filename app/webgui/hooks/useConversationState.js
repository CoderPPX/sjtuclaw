import { useEffect, useReducer, useRef, useState, useCallback } from "react";
import { msgReducer } from "../lib/messages.js";

// Owns conversation-local state without deciding how the composer or SSE
// transport is rendered. Keeping this boundary separate prevents a context
// switch from recreating the message reducer or abort controller.
export function useConversationState(currentKey) {
  const [messages, dispatchMsg] = useReducer(msgReducer, []);
  const [runsByOwner, setRunsByOwner] = useState({});
  const currentRun = runsByOwner[currentKey] || null;
  const currentKeyRef = useRef(currentKey);
  // A browser can keep multiple owner streams alive while the user switches
  // contexts. Controllers must therefore be keyed by owner, not by the most
  // recently started request.
  const streamAbortControllersRef = useRef(new Map());

  useEffect(() => {
    currentKeyRef.current = currentKey;
  }, [currentKey]);

  const setOwnerRun = useCallback((key, patch) => {
    if (!key) return;
    setRunsByOwner(previous => ({
      ...previous,
      [key]: { ...(previous[key] || {}), ...patch },
    }));
  }, []);

  const clearOwnerRun = useCallback((key) => {
    if (!key) return;
    setRunsByOwner(previous => {
      if (!previous[key]) return previous;
      const next = { ...previous };
      delete next[key];
      return next;
    });
  }, []);

  return {
    messages,
    dispatchMsg,
    runsByOwner,
    setRunsByOwner,
    currentRun,
    currentKeyRef,
    streamAbortControllersRef,
    setOwnerRun,
    clearOwnerRun,
  };
}
