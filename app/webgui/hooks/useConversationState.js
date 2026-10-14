import { useEffect, useRef, useState, useCallback } from "react";
import { msgReducer } from "../lib/messages.js";

// Owns conversation-local state without deciding how the composer or SSE
// transport is rendered. Keeping this boundary separate prevents a context
// switch from recreating the message reducer or abort controller.
export function useConversationState(currentKey) {
  const [messagesByOwner, setMessagesByOwner] = useState({});
  const [runsByOwner, setRunsByOwner] = useState({});
  const currentKeyRef = useRef(currentKey);
  const runsByOwnerRef = useRef(runsByOwner);
  const messages = messagesByOwner[currentKey] || [];
  const currentRun = runsByOwner[currentKey] || null;
  // A browser can keep multiple owner streams alive while the user switches
  // contexts. Controllers must therefore be keyed by owner, not by the most
  // recently started request.
  const streamAbortControllersRef = useRef(new Map());

  useEffect(() => {
    currentKeyRef.current = currentKey;
  }, [currentKey]);

  useEffect(() => {
    runsByOwnerRef.current = runsByOwner;
  }, [runsByOwner]);

  const dispatchOwnerMsg = useCallback((key, action) => {
    if (!key) return;
    setMessagesByOwner(previous => {
      const before = previous[key] || [];
      const after = msgReducer(before, action);
      if (after === before) return previous;
      return {...previous, [key]: after};
    });
  }, []);

  // A view-level dispatch reaches the owner being viewed and nothing else. The
  // ref is deliberately not defaulted to `currentKey`: a cleared ref means "no
  // context is selected", and falling back would write through to the owner
  // being left behind - which may still be streaming into its own buffer.
  const dispatchMsg = useCallback((action) => {
    dispatchOwnerMsg(currentKeyRef.current, action);
  }, [dispatchOwnerMsg]);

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
    messagesByOwner,
    dispatchMsg,
    dispatchOwnerMsg,
    runsByOwner,
    runsByOwnerRef,
    setRunsByOwner,
    currentRun,
    currentKeyRef,
    streamAbortControllersRef,
    setOwnerRun,
    clearOwnerRun,
  };
}
