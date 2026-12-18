# QA Fase 3 · Ventanas flotantes

Código: `web/src/components/windows/` (`WindowProvider`, `WindowLayer`, `popout`, `geometry`, `spring`, `AgentDetailWindow`), estilos en `web/src/styles/area.windows.css`.
Entorno: Vite `localhost:5180` + backend local, Playwright a 1440×900, 1100×800 y 390×844. Capturas en `design-review/fase3/ventanas/` (sin versionar).
Nota de entorno: otro agente cambiaba el diseño del servidor a la vez (y un PATCH a `/api/settings` desde la página devuelve 403), así que el diseño/tema se forzó con los atributos de `<html>` tras cargar.
Temas comprobados: Visión alba y medianoche · Juguete crema y tinta · Teatro oscuro y claro. NO se miraron Visión aurora/salvia ni Juguete caramelo/mono (solo usan tokens).

## API
`useWindows()` → `openWindow({ id, title, icon, render, actions?, defaultRect? })`, `closeWindow`, `focusWindow`, `minimize`, `restore`, `isOpen`, `cycle`. `WindowProvider` envuelve la app en `main.tsx`; `<WindowLayer />` se pinta DENTRO de `App` (así `render()` se vuelve a evaluar en cada render de la app y no hay closures obsoletas). `PopoutProvider`/`PopoutButton` dan el botón «Sacar a ventana».

## Comprobaciones
- [x] Abrir 3+ ventanas (Agenda, Dinero, Notas, Sistema…) en Juguete, Visión y Teatro; el chat sigue debajo.
- [x] Arrastrar por la barra de título (con inercia y goma en los bordes); posición correcta tras soltar.
- [x] Redimensionar por los 8 puntos (n, s, e, w, ne, nw, se, sw), también agarrando por dentro de la esquina redondeada (los tiradores van fuera del recorte redondeado; el fallo de la demo de Visión no se reproduce). Tamaño mínimo 360×260.
- [x] Foco y apilado: pulsar una ventana la sube; z-index por posición en la pila; DOM en orden estable (no se reordena, así los iframes/editores no se reinician).
- [x] Minimizar a la bandeja y restaurar (el estado del panel sobrevive: filtro de Notas y nota abierta, comprobado).
- [x] Cerrar con la X y con Esc (Esc dentro de un campo de texto solo lo suelta; el segundo Esc cierra).
- [x] Recargar: el rect se recuerda por id en `localStorage` (`ian.windows.v1`); al reabrir vuelve a la misma posición y tamaño.
- [x] Imán a bordes y a otras ventanas (16 px) con interruptor «Imán» en la bandeja (preferencia guardada). Medido: 20 → 12 con imán, 30 sin él.
- [x] Límite de 5: a la sexta, si hay una minimizada se cierra la más antigua minimizada; si no, aparece «Hay 5 ventanas abiertas · Cierra una…» (con Cancelar y Esc).
- [x] Teclado: flechas sobre la barra mueven (Mayús = 64 px), Alt+flechas redimensionan, Alt+` cicla entre ventanas (Mayús al revés).
- [x] ARIA: `role="dialog"`, `aria-label`, `aria-modal="false"`, foco entra en la ventana al abrir (comprobado) y vuelve al origen al cerrar (implementado, sin comprobar), región `aria-live` con «Ventana … abierta/cerrada/minimizada», bandeja con `role="toolbar"`, interruptor con `role="switch"`.
- [x] `prefers-reduced-motion`: los muelles saltan al destino (apertura y cierre inmediatos). `prefers-reduced-transparency` y `prefers-contrast` con reglas propias (sin probar en navegador).
- [x] Springs interrumpibles (sin librerías): `transform`/`opacity`; al tocar la barra se detienen y se toma el control.
- [x] «Sacar a ventana» en: Calendario, Finanzas, Avisos, Tareas programadas, Taller, Backend, Configuración (cabecera del cajón), Sistema (cabecera de la página), Notas (cabecera de la lista), detalle de agente (barra del detalle).
- [x] Entradas en ⌘K («Sacar X a ventana», grupo «Ventanas») y en el menú «Más» (botón junto a cada entrada) y en el menú de vistas de Teatro.
- [x] Al sacar un panel se cierra su cajón (o se sale de la página) y se cargan sus datos; un panel ya abierto se enfoca en vez de duplicarse (nav, menú, ⌘K, Hoy, avisos push, nota abierta desde otro sitio → `ian:open-note`).
- [x] Datos al día: Calendario/Finanzas/Backend se refrescan tras turnos del chat también si están en ventana (se comprobó que el calendario muestra los datos nuevos).
- [x] Móvil 390×844: no hay botón, ni entradas en ⌘K, ni capa; los cajones se abren como siempre. Al estrechar de golpe a <1024 las ventanas se cierran.
- [x] 1100×800: las ventanas caben (se limitan a la zona útil y se colocan dentro de la pantalla).
- [x] Consola sin errores propios (solo los `SecurityError` de los iframes de artefactos y los avisos de ECharts de la página oculta, ya existentes). `cd web && npx tsc -b` verde.

## Pendiente / fallos conocidos
- [ ] Las ventanas abiertas no se restauran tras recargar (solo su posición/tamaño al volver a abrirlas).
- [ ] Al pasar a <1024 px o entrar en la llamada de voz (pantalla completa) las ventanas se desmontan y su estado local se pierde (Notas guarda el texto al desmontar).
- [ ] La bandeja (abajo a la izquierda) puede tapar las molas de la escena; el chat queda libre.
- [ ] Esc cierra la ventana enfocada Y un cajón abierto a la vez (el cajón escucha Esc a nivel de `window`).
- [ ] Las páginas Notas/Sistema/Configuración usan breakpoints de la pantalla, no de la ventana: una ventana muy estrecha (< 600 px) sigue maquetada como escritorio.
- [ ] Sin maximizar/restaurar; el imán al redimensionar solo pega a bordes de pantalla y de otras ventanas.
- [ ] En ventana, la cabecera propia del panel repite el título de la barra (se mantiene para no perder «Actualizar», «Nueva»… del panel).
- [ ] El modal del conmutador de notas dentro de una ventana queda por debajo de la navegación flotante (z-index del contexto).

## Decisiones
- Los marcos no llevan `transform` en reposo (se usa `left/top`); el transform solo vive durante la animación o el arrastre. Así los modales `position: fixed` de dentro (p. ej. el conmutador de notas) siguen cubriendo la pantalla. El cristal de Visión va en un hermano (`.ian-win__glass`) por la misma razón (el `backdrop-filter` crearía bloque contenedor).
- Tiradores de redimensión fuera del recorte redondeado y a caballo del borde (esquinas 20 px, bordes 10 px, `z-index: 60`).
- Z-index de ventanas 34–38: por encima del contenido, por debajo de los cajones. Cambio mínimo fuera de área: en Visión/Juguete ≥ 768 px `.drawer-panel` pasa a `z-index: 60` (si no, la píldora de navegación tapaba la cabecera del cajón y su botón «Sacar a ventana»), regla en `area.windows.css`.
- Cascada inicial y zona útil por diseño (Visión: dock lateral 112 px; Juguete/Visión: 70 px arriba; Teatro: 58 px).
- Notas en ventana usa estado local para la nota abierta (no el hash) y los atajos ⌘K/⌘S solo valen con el foco dentro; `NotesPage` gana las props `windowed` e `initialPath`. `NotificationsDrawer` se divide en `NotificationsPanel` + marco, como los demás cajones.
- `DrawerHeader` (kit) gana la prop `popout`; `utils/route.ts` exporta `currentNotePath` y `OPEN_NOTE_EVENT`.
