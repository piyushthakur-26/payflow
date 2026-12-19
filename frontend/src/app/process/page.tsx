"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { ProcessRunner } from "@/components/process-runner";
import { PageHeader } from "@/components/ui/primitives";

function Runner() {
  const params = useSearchParams();
  return <ProcessRunner initialSample={params.get("sample")} />;
}

export default function ProcessPage() {
  return (
    <>
      <PageHeader
        title="Process an invoice"
        description="Watch each agent read, match and check the invoice. The decision comes from rules in code; the model only reads the document and writes the explanation."
      />
      <Suspense fallback={<div className="h-[520px]" />}>
        <Runner />
      </Suspense>
    </>
  );
}
