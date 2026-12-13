import { inject } from "vue";
import { state } from "../store";

export function useTabId() {
  return inject("tabId", null);
}

export function useIsActiveTab() {
  const tabId = useTabId();
  return () => tabId === null || tabId === state.activeTabId;
}
