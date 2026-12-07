"use client";

import { X } from "lucide-react";
import { useEffect, useId, useRef } from "react";

const dateFormat = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit",
  day: "2-digit",
  timeZone: "UTC",
});
const timeFormat = new Intl.DateTimeFormat("zh-CN", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "UTC",
});

export function shortDate(date: string) {
  return dateFormat.format(new Date(date));
}

export function shortTime(date: string) {
  return timeFormat.format(new Date(date));
}

export function PreviewDialog({
  title,
  placement = "center",
  onClose,
  children,
}: {
  title: string;
  placement?: "center" | "end";
  onClose: () => void;
  children: React.ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  return (
    <dialog
      ref={dialog}
      className="preview-dialog"
      data-placement={placement}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="preview-dialog-body">
        <header>
          <h2 id={titleId}>{title}</h2>
          <button
            className="preview-icon-button"
            type="button"
            onClick={onClose}
            aria-label="关闭"
          >
            <X size={19} />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  );
}
