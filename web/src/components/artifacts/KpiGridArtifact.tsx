import React from "react";

interface KpiItem {
  label: string;
  value: string | number;
  unit?: string;
  delta?: string;
}

interface KpiGridArtifactProps {
  payload: Record<string, unknown>;
}

export const KpiGridArtifact: React.FC<KpiGridArtifactProps> = ({ payload }) => {
  const items = Array.isArray(payload.items) ? (payload.items as KpiItem[]) : [];
  const defaultUnit = String(payload.unit ?? "");

  return (
    <div className="p-3.5 sm:p-4 grid grid-cols-2 sm:grid-cols-3 gap-2.5">
      {items.map((item, idx) => {
        const unit = (item.unit ?? defaultUnit).trim();
        const delta = item.delta ? String(item.delta).trim() : "";
        const isNegative = delta.startsWith("-");
        return (
          <div
            key={`${item.label}-${idx}`}
            className="rounded-xl p-3 border border-white/10 bg-white/[0.03] flex flex-col justify-between gap-1.5"
          >
            <span className="text-[11px] uppercase tracking-wider text-slate-400 truncate">
              {item.label}
            </span>
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-mono-tabular text-lg sm:text-xl font-semibold text-white">
                {String(item.value)}
                {unit ? <span className="text-xs font-normal text-amber-300 ml-1">{unit}</span> : null}
              </span>
              {delta && (
                <span
                  className={`font-mono-tabular text-[10.5px] px-1.5 py-0.5 rounded-md border ${
                    isNegative
                      ? "bg-rose-500/15 text-rose-200 border-rose-400/25"
                      : "bg-emerald-500/15 text-emerald-200 border-emerald-400/25"
                  }`}
                >
                  {delta}
                </span>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
};

export default KpiGridArtifact;
