import React from "react";
import { Clock3, Gauge, Moon, Info } from "lucide-react";
import type { AttentionSchedule as Schedule } from "../../types";

/** «09:00» → «09:00»; «09:00 y 18:00»; «09:00, 13:00 y 18:00». */
function listTimes(times: string[]): string {
  if (times.length <= 1) return times[0] || "";
  return `${times.slice(0, -1).join(", ")} y ${times[times.length - 1]}`;
}

/** «a las 09:00» (con «a la 01:00» para la una). */
function atTime(times: string[]): string {
  return `${/^0?1:/.test(times[0] || "") && times.length === 1 ? "a la" : "a las"} ${listTimes(times)}`;
}

/** Las tres frases del horario de avisos, listas para mostrar («Silencio de 23:00 a 07:30»…). */
export function attentionLines(att: Schedule): { quiet: string; digest: string; cap: string } {
  const quiet = att.quiet_start && att.quiet_end ? `Silencio de ${att.quiet_start} a ${att.quiet_end}` : "Sin horas de silencio";
  const digest = att.digest_times.length ? `resumen ${atTime(att.digest_times)}` : "sin resumen programado";
  const n = att.max_push_per_day;
  const cap = `máx. ${n} ${n === 1 ? "aviso" : "avisos"} al día`;
  return { quiet, digest, cap };
}

/** Horario de avisos del servidor, en solo lectura. */
export const AttentionScheduleView: React.FC<{ attention?: Schedule | null }> = ({ attention }) => {
  if (!attention) return null;
  const { quiet, digest, cap } = attentionLines(attention);
  return (
    <div className="cfg-schedule">
      <ul className="cfg-schedule__list" aria-label="Horario de avisos">
        <li className="cfg-schedule__item" data-kind="quiet"><Moon className="w-4 h-4 shrink-0" aria-hidden="true" /><span>{quiet}</span></li>
        <li className="cfg-schedule__item" data-kind="digest"><Clock3 className="w-4 h-4 shrink-0" aria-hidden="true" /><span className="first-letter:uppercase">{digest}</span></li>
        <li className="cfg-schedule__item" data-kind="cap"><Gauge className="w-4 h-4 shrink-0" aria-hidden="true" /><span className="first-letter:uppercase">{cap}</span></li>
      </ul>
      <p className="cfg-schedule__note">
        <Info className="w-3.5 h-3.5 shrink-0 mt-0.5" aria-hidden="true" />
        <span>Solo lectura. Estos horarios se cambian en la configuración del servidor (archivo <code>.env</code>: <code>QUIET_HOURS</code>, <code>DIGEST_TIMES</code> y <code>MAX_PUSH_PER_DAY</code>) y se aplican al reiniciarlo.</span>
      </p>
    </div>
  );
};

export default AttentionScheduleView;
