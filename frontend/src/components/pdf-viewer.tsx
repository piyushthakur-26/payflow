"use client";

import "react-pdf/dist/Page/TextLayer.css";

import { ChevronLeft, ChevronRight, ZoomIn, ZoomOut } from "lucide-react";
import * as React from "react";
import { Document, Page, pdfjs } from "react-pdf";

import { Skeleton } from "@/components/ui/primitives";

// The worker is copied into public/ at install time (scripts/copy-pdf-worker.mjs), so it is served from our own
// origin with the same version as the library.
pdfjs.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";

export default function PdfViewer({ url }: { url: string }) {
  const [pages, setPages] = React.useState(0);
  const [page, setPage] = React.useState(1);
  const [scale, setScale] = React.useState(1);
  const [width, setWidth] = React.useState(560);
  const box = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.max(280, entry.contentRect.width - 2)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-border px-3 py-2 text-xs text-muted">
        <div className="flex items-center gap-1">
          <button
            type="button"
            className="rounded p-1 hover:bg-surface-2 disabled:opacity-40"
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            disabled={page <= 1}
            aria-label="Previous page"
          >
            <ChevronLeft className="size-4" />
          </button>
          <span className="num">
            Page {page} of {pages || "…"}
          </span>
          <button
            type="button"
            className="rounded p-1 hover:bg-surface-2 disabled:opacity-40"
            onClick={() => setPage((p) => Math.min(pages, p + 1))}
            disabled={page >= pages}
            aria-label="Next page"
          >
            <ChevronRight className="size-4" />
          </button>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            className="rounded p-1 hover:bg-surface-2"
            onClick={() => setScale((s) => Math.max(0.6, s - 0.2))}
            aria-label="Zoom out"
          >
            <ZoomOut className="size-4" />
          </button>
          <span className="num w-10 text-center">{Math.round(scale * 100)}%</span>
          <button
            type="button"
            className="rounded p-1 hover:bg-surface-2"
            onClick={() => setScale((s) => Math.min(2.4, s + 0.2))}
            aria-label="Zoom in"
          >
            <ZoomIn className="size-4" />
          </button>
        </div>
      </div>
      <div ref={box} className="flex-1 overflow-auto bg-surface-2 p-0">
        <Document
          file={url}
          onLoadSuccess={({ numPages }) => setPages(numPages)}
          loading={<Skeleton className="m-4 h-[600px]" />}
          error={<p className="p-6 text-sm text-muted">Could not show this document.</p>}
        >
          <Page
            pageNumber={page}
            width={width * scale}
            renderAnnotationLayer={false}
            loading={<Skeleton className="m-4 h-[600px]" />}
          />
        </Document>
      </div>
    </div>
  );
}
