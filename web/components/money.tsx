import { displayAmount } from "@/lib/money";

/** Display precision never passes through a JavaScript Number. */
export function Money({
  value,
  hidden = false,
  className = "",
}: {
  value?: string | null;
  hidden?: boolean;
  className?: string;
}) {
  const text = displayAmount(value, hidden);
  const match = /^([+−-]?¥)([\d,]+)(\.\d{2})$/.exec(text);
  return (
    <span className={"money " + className} aria-label={text}>
      {match ? (
        <>
          <span className="money-currency">{match[1]}</span>
          <span>{match[2]}</span>
          <span className="money-cents">{match[3]}</span>
        </>
      ) : (
        text
      )}
    </span>
  );
}
