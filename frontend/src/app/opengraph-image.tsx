import { ImageResponse } from "next/og";

export const alt = "PayFlow — pay the right invoices, hold the rest with a reason";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OpengraphImage() {
  const chips = [
    ["Approve", "#53c556"],
    ["Hold", "#fbc54d"],
    ["Reject", "#f08485"],
  ];
  return new ImageResponse(
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        flexDirection: "column",
        justifyContent: "space-between",
        padding: 72,
        background: "#0a0a0c",
        color: "#ededf0",
        fontFamily: "sans-serif",
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 18,
          fontSize: 36,
          fontWeight: 600,
        }}
      >
        <div
          style={{
            width: 56,
            height: 56,
            borderRadius: 14,
            background: "#7d78ff",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            color: "#0a0a0c",
            fontSize: 34,
            fontWeight: 700,
          }}
        >
          P
        </div>
        PayFlow
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
        <div
          style={{
            fontSize: 68,
            fontWeight: 600,
            letterSpacing: -2,
            lineHeight: 1.05,
          }}
        >
          Pay the right invoices.
        </div>
        <div
          style={{
            fontSize: 68,
            fontWeight: 600,
            letterSpacing: -2,
            lineHeight: 1.05,
            color: "#9c9ca5",
          }}
        >
          Hold the rest, with a reason.
        </div>
        <div style={{ fontSize: 28, color: "#9c9ca5", marginTop: 12 }}>
          Agents for Indian accounts payable: 3-way match, GST, fraud checks, people in the loop.
        </div>
      </div>
      <div style={{ display: "flex", gap: 14 }}>
        {chips.map(([label, color]) => (
          <div
            key={label}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 10,
              padding: "10px 20px",
              borderRadius: 999,
              border: "1px solid rgba(255,255,255,0.15)",
              fontSize: 24,
            }}
          >
            <div
              style={{
                width: 12,
                height: 12,
                borderRadius: 999,
                background: color,
              }}
            />
            {label}
          </div>
        ))}
      </div>
    </div>,
    size,
  );
}
