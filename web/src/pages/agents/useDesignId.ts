import { useEffect, useState } from "react";
import type { DesignBase as DesignId } from "../../types";

function read(): DesignId {
  const v = typeof document !== "undefined" ? document.documentElement.dataset.design : "";
  return v === "vision" || v === "juguete" ? v : "teatro";
}

/** Diseño activo (`<html data-design>`), reactivo al cambio en Configuración. */
export function useDesignId(): DesignId {
  const [design, setDesign] = useState<DesignId>(read);
  useEffect(() => {
    const sync = () => setDesign(read());
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-design"] });
    return () => obs.disconnect();
  }, []);
  return design;
}
