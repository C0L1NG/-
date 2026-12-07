import { Suspense } from "react";
import {
  AdminMobileTreasury,
  TreasuryLoading,
} from "@/components/admin-mobile-treasury";
export const metadata = { title: "老板资金待办" };
export default function Page() {
  return (
    <Suspense fallback={<TreasuryLoading />}>
      <AdminMobileTreasury />
    </Suspense>
  );
}
