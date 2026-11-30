import React, { useId, useRef, useEffect } from "react";
import { X } from "lucide-react";
import { LanguageButton, useLanguage } from "./language";
import { money } from "./demo";
function Mark() {
  return (
    <span className="mark" aria-hidden="true">
      <i />
      <i />
      <i />
    </span>
  );
}
export function Logo() {
  const { t } = useLanguage();
  return (
    <span className="logo">
      <Mark />
      {t("合伙")}
      <span>.</span>
    </span>
  );
}
export function Demo() {
  const { t } = useLanguage();
  return (
    <span className="demo">
      <i />
      {t("演示数据")}
    </span>
  );
}
export function Amount({ cents }) {
  const [whole, dec] = money(cents).split(".");
  return (
    <span className="amount">
      <small>¥</small>
      {whole}
      <em>.{dec}</em>
    </span>
  );
}
export function Dialog({ title, children, close }) {
  const { t } = useLanguage();
  const ref = useRef(null),
    id = useId();
  useEffect(() => {
    const el = ref.current,
      trigger = document.activeElement;
    el.showModal();
    const last = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      el.close();
      document.body.style.overflow = last;
      trigger?.focus();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={id}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <section className="dialog-body">
        <header>
          <h2 id={id}>{title}</h2>
          <LanguageButton />
          <button className="icon" onClick={close} aria-label={t("关闭")}>
            <X />
          </button>
        </header>
        {children}
      </section>
    </dialog>
  );
}
