import React from "react";
import { BellRing, Moon } from "lucide-react";
import type { AttentionConfig, AttentionOverview, AttentionNotification } from "../../types/system";
import { Chip, Empty, ErrorNotice, SkeletonRows, Stat } from "./parts";
import type { Resource } from "./useResource";
import { URGENCY_INFO, hhmmToMin, topicLabel, whenText } from "./text";
import { plural } from "../../utils/format";

interface AttentionProps {
  attention: Resource<AttentionOverview>;
  notifications: Resource<{ notifications: AttentionNotification[] }>;
}

const MODE_LABEL: Record<string, string> = {
  digest: "En el próximo resumen",
  snooze: "Pospuesto",
  individual: "Tras las horas de silencio",
};

/** Día de 24 h: franja de silencio, marcas de resumen y la hora actual. */
const Dial: React.FC<{ cfg: AttentionConfig }> = ({ cfg }) => {
  const pct = (min: number) => `${((min / 1440) * 100).toFixed(2)}%`;
  const qs = cfg.quiet_start ? hhmmToMin(cfg.quiet_start) : null;
  const qe = cfg.quiet_end ? hhmmToMin(cfg.quiet_end) : null;
  const segs: Array<[number, number]> = [];
  if (qs !== null && qe !== null) {
    if (qs > qe) {
      segs.push([0, qe], [qs, 1440]);
    } else {
      segs.push([qs, qe]);
    }
  }
  const now = cfg.local_time ? hhmmToMin(cfg.local_time) : null;
  const label = [
    qs !== null ? `silencio de ${cfg.quiet_start} a ${cfg.quiet_end}` : "sin horas de silencio",
    cfg.digest_times.length ? `resúmenes a las ${cfg.digest_times.join(" y ")}` : "",
  ]
    .filter(Boolean)
    .join(", ");
  return (
    <div>
      <div className="sys-day" role="img" aria-label={`Día de 24 horas: ${label}`}>
        {segs.map(([a, b], i) => (
          <i key={i} className="sys-day__quiet" style={{ left: pct(a), width: pct(b - a) }} />
        ))}
        {cfg.digest_times.map((t) => (
          <i key={t} className="sys-day__digest" style={{ left: pct(hhmmToMin(t)) }} title={`Resumen ${t}`} />
        ))}
        {now !== null && <i className="sys-day__now" style={{ left: pct(now) }} title={`Ahora ${cfg.local_time}`} />}
      </div>
      <div className="sys-day__axis" aria-hidden="true">
        <span>00</span>
        <span>06</span>
        <span>12</span>
        <span>18</span>
        <span>24</span>
      </div>
    </div>
  );
};

export const AttentionSection: React.FC<AttentionProps> = ({ attention, notifications }) => {
  const a = attention.data;
  if (attention.loading) return <SkeletonRows rows={4} label="Cargando atención" />;
  if (!a) return attention.error ? <ErrorNotice error={attention.error} onRetry={() => void attention.refresh()} /> : null;

  const cfg = a.config ?? null;
  const queued = a.queued ?? [];
  const topics = Object.entries(a.topics ?? {}).sort((x, y) => y[1].sent - x[1].sent);
  const notes = notifications.data?.notifications ?? [];
  const byLevel = (lvl: number) => ({
    queued: queued.filter((q) => q.urgency === lvl).length,
    recent: notes.filter((n) => Number(n.urgency || 0) === lvl).length,
  });
  const unclassified = notes.filter((n) => !n.urgency).length;
  const tz = cfg?.timezone;

  return (
    <div className="sys-stack">
      {attention.error && <ErrorNotice compact error={attention.error} onRetry={() => void attention.refresh()} />}

      <div className="sys-stats">
        <Stat
          label="Pushes hoy"
          value={cfg ? `${a.pushes_today} / ${cfg.max_push_per_day}` : a.pushes_today}
          hint={cfg ? "tope de los no críticos" : undefined}
        />
        <Stat label="En cola" value={queued.length} tone={queued.length ? "info" : "neutral"} hint={queued.length ? "esperan su momento" : "nada retenido"} />
        <Stat label="Temas con avisos" value={topics.length} />
      </div>

      <section className="sys-sub" aria-label="Urgencias">
        <h3 className="sys-sub__title">Cómo decide Ian cuándo avisarte</h3>
        <ul className="sys-levels">
          {([1, 2, 3, 4] as const).map((lvl) => {
            const c = byLevel(lvl);
            return (
              <li key={lvl} className="sys-level" data-p={lvl}>
                <b className="sys-level__p">P{lvl}</b>
                <div className="min-w-0 flex-1">
                  <p className="sys-level__name">
                    {URGENCY_INFO[lvl].name}
                    <span className="sys-level__count font-mono-tabular">
                      {c.queued ? `${c.queued} en cola · ` : ""}
                      {plural(c.recent, "aviso reciente", "avisos recientes")}
                    </span>
                  </p>
                  <p className="sys-muted">{URGENCY_INFO[lvl].rule}</p>
                </div>
              </li>
            );
          })}
        </ul>
        {unclassified > 0 && <p className="sys-muted">{plural(unclassified, "aviso anterior no tiene", "avisos anteriores no tienen")} urgencia asignada.</p>}
      </section>

      <section className="sys-sub" aria-label="Horarios">
        <h3 className="sys-sub__title">Silencio y resúmenes</h3>
        {cfg ? (
          <>
            <Dial cfg={cfg} />
            <ul className="sys-facts">
              <li>
                <Moon className="w-4 h-4" aria-hidden="true" />
                {cfg.quiet_start ? (
                  <span>
                    Horas de silencio de <b className="font-mono-tabular">{cfg.quiet_start}</b> a <b className="font-mono-tabular">{cfg.quiet_end}</b>
                  </span>
                ) : (
                  <span>Sin horas de silencio</span>
                )}
              </li>
              <li>
                <BellRing className="w-4 h-4" aria-hidden="true" />
                <span>
                  {cfg.digest_times.length
                    ? `Resumen a las ${cfg.digest_times.join(" y ")}`
                    : "Sin horas de resumen"}
                </span>
              </li>
            </ul>
          </>
        ) : (
          <p className="sys-muted">Los horarios de silencio y resumen no están disponibles en este servidor todavía.</p>
        )}
      </section>

      <section className="sys-sub" aria-label="Cola de avisos">
        <h3 className="sys-sub__title">En cola</h3>
        {queued.length === 0 ? (
          <Empty icon={BellRing} title="Nada retenido" hint="Los avisos que esperan al resumen, al fin del silencio o a que termine una pospuesta aparecen aquí." />
        ) : (
          <ul className="sys-list">
            {queued.map((q) => (
              <li key={q.id} className="sys-item">
                <div className="min-w-0 flex-1">
                  <p className="sys-item__title">{q.title || "(sin título)"}</p>
                  <p className="sys-item__meta">
                    {topicLabel(q.topic)} · sale {whenText(q.deliver_after, tz)}
                  </p>
                </div>
                <Chip tone={q.urgency <= 2 ? "warn" : "neutral"}>P{q.urgency}</Chip>
                <Chip>{MODE_LABEL[q.mode] ?? "En cola"}</Chip>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="sys-sub" aria-label="Temas">
        <h3 className="sys-sub__title">Temas y utilidad</h3>
        {topics.length === 0 ? (
          <p className="sys-muted">Todavía no hay avisos clasificados por tema. Marca «¿útil?» en los avisos y Ian aprenderá cuáles son ruido.</p>
        ) : (
          <ul className="sys-list">
            {topics.map(([t, s]) => {
              const votes = s.useful + s.noise;
              return (
                <li key={t} className="sys-item">
                  <div className="min-w-0 flex-1">
                    <p className="sys-item__title">{topicLabel(t)}</p>
                    <p className="sys-item__meta">
                      {plural(s.sent, "aviso", "avisos")}
                      {votes > 0 ? ` · ${s.useful} útiles, ${s.noise} ruido` : " · sin valorar"}
                    </p>
                    {votes > 0 && (
                      <div className="sys-meter" role="img" aria-label={`${Math.round(s.noise_ratio * 100)} % ruido`}>
                        <i style={{ width: `${Math.round((1 - s.noise_ratio) * 100)}%` }} />
                      </div>
                    )}
                  </div>
                  {s.demoted && <Chip tone="warn" title="Ian ha bajado este tema un nivel porque casi todo se marcó como ruido">Bajado de nivel</Chip>}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
};
