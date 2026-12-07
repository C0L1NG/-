"use client";

import { useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Eye,
  EyeOff,
  Layers3,
  LockKeyhole,
  WalletCards,
} from "lucide-react";
import { Money } from "@/components/money";

// Stack order and depth adapted from Shadcn Fintech account-cards.tsx (a905058).
// Copyright (c) 2026 Abderrahim Ghazali. MIT. See third-party/shadcn-fintech-LICENSE.txt.
// https://github.com/abderrahimghazali/shadcn-fintech/blob/a905058/src/components/dashboard/account-cards.tsx
const cards = [
  { key: "balance", label: "可提现佣金", tab: "余额", Icon: WalletCards },
  { key: "earned", label: "累计净收益", tab: "收益", Icon: Layers3 },
  { key: "frozen", label: "冻结余额", tab: "冻结", Icon: LockKeyhole },
] as const;

export function AccountStack({
  amounts,
  hidden,
  onToggleHidden,
}: {
  amounts: Record<(typeof cards)[number]["key"], string>;
  hidden: boolean;
  onToggleHidden: () => void;
}) {
  const [order, setOrder] = useState([2, 1, 0]);
  const frontIndex = order.at(-1)!;
  const frontCard = cards[frontIndex];

  function cycle(direction: "next" | "previous") {
    setOrder((previous) =>
      direction === "next"
        ? [previous.at(-1)!, ...previous.slice(0, -1)]
        : [...previous.slice(1), previous[0]],
    );
  }

  return (
    <section className="terminal-deck" aria-label="佣金账户卡片">
      <div
        className="terminal-deck-stack"
        id="terminal-deck-stack"
        aria-live="polite"
      >
        {order.map((cardIndex, stackPosition) => {
          const { key, label, Icon } = cards[cardIndex];
          const depth = order.length - 1 - stackPosition;
          const front = depth === 0;
          return (
            <div
              className="terminal-deck-card"
              data-card={key}
              key={key}
              aria-hidden={!front}
              style={{
                transform: `translateY(${stackPosition * 11}px) scale(${1 - depth * 0.045})`,
                zIndex: stackPosition,
              }}
            >
              <div className="terminal-card-top">
                <span>{label}</span>
                <Icon size={21} strokeWidth={1.55} />
              </div>
              <div className="terminal-card-amount">
                <Money value={amounts[key]} hidden={hidden} />
              </div>
              <div className="terminal-card-footer">
                <span>人民币 · CNY</span>
                {front && (
                  <button
                    type="button"
                    onClick={onToggleHidden}
                    aria-label={hidden ? "显示金额" : "隐藏金额"}
                    aria-pressed={hidden}
                  >
                    {hidden ? <EyeOff size={18} /> : <Eye size={18} />}
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
      <div
        className="terminal-deck-controls"
        role="group"
        aria-label="切换账户卡片"
      >
        <button
          className="terminal-deck-arrow"
          type="button"
          aria-label="上一张卡片"
          onClick={() => cycle("previous")}
        >
          <ArrowLeft size={16} />
        </button>
        <div className="terminal-deck-options">
          {cards.map(({ key, tab }, index) => (
            <button
              type="button"
              key={key}
              aria-pressed={key === frontCard.key}
              aria-controls="terminal-deck-stack"
              onClick={() =>
                setOrder((previous) => [
                  ...previous.filter((item) => item !== index),
                  index,
                ])
              }
            >
              {tab}
            </button>
          ))}
        </div>
        <button
          className="terminal-deck-arrow"
          type="button"
          aria-label="下一张卡片"
          onClick={() => cycle("next")}
        >
          <ArrowRight size={16} />
        </button>
      </div>
    </section>
  );
}
