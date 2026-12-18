"use client";

import { Globe2 } from "lucide-react";
import { useEffect, useSyncExternalStore } from "react";
import nativeCopy from "../../design/mini-program-copy.json";
import webCopy from "./workspace-copy.json";

const copy: Record<string, string> = { ...nativeCopy, ...webCopy };
const event = "folio-language-change";
const key = "folio.language";
let localLanguage: "en" | "zh" | undefined;

function language() {
  try {
    return window.localStorage.getItem(key) === "en" ? "en" : "zh";
  } catch {
    return localLanguage ?? "zh";
  }
}

export function setWorkspaceLanguage(value: "en" | "zh") {
  localLanguage = value;
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Keep the selection in memory for client-side navigation.
  }
  window.dispatchEvent(new Event(event));
}

function subscribe(listener: () => void) {
  window.addEventListener(event, listener);
  window.addEventListener("storage", listener);
  return () => {
    window.removeEventListener(event, listener);
    window.removeEventListener("storage", listener);
  };
}

export function useWorkspaceLanguage() {
  const locale = useSyncExternalStore(subscribe, language, () => "zh");
  return {
    locale,
    t: (key: string) => (locale === "en" ? (copy[key] ?? key) : key),
  };
}

export function DocumentLanguage() {
  const { locale } = useWorkspaceLanguage();
  useEffect(() => {
    document.documentElement.lang = locale === "en" ? "en" : "zh-CN";
  }, [locale]);
  return null;
}

export function WorkspaceLanguageButton() {
  const { locale } = useWorkspaceLanguage();
  const next = locale === "en" ? "zh" : "en";
  return (
    <button
      type="button"
      lang={next}
      className="locale-switch min-h-11 rounded-full px-3 text-xs font-medium"
      onClick={() => setWorkspaceLanguage(next)}
    >
      <Globe2 size={15} />
      {next === "zh" ? "中文" : "English"}
    </button>
  );
}
