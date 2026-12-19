import { Suspense } from "react";

import { Skeleton } from "@/components/ui/primitives";

import { InvoiceDetailView } from "./invoice-detail";

export default function InvoicePage() {
  return (
    <Suspense fallback={<Skeleton className="h-[600px]" />}>
      <InvoiceDetailView />
    </Suspense>
  );
}
