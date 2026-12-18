# MCP y skills: ampliar a Ian sin escribir código

Ian se amplía de dos formas, las dos gratuitas y sin dependencias nuevas:

| Pieza | Qué es | Dónde vive | Quién la escribe |
| :--- | :--- | :--- | :--- |
| **Servidor MCP** | Herramientas externas (Home Assistant, Todoist, Linear...) | `data/mcp_servers.json` | Tú, una vez |
| **Skill** | Un procedimiento en Markdown que Ian sigue cuando encaja | `<vault>/_ian/Skills/<nombre>/SKILL.md` | Tú, en Obsidian |

Por defecto no hay ningún servidor ni skill: si el archivo o la carpeta no existen, la función está inactiva
y no consume nada.

---

## 1. Servidores MCP

### Declarar un servidor

`data/mcp_servers.json` (ruta configurable con `MCP_SERVERS_FILE`):

```json
{
  "servers": {
    "casa": {
      "transport": "http",
      "url": "http://homeassistant.local:8123/api/mcp",
      "headers": { "Authorization": "Bearer ${HA_TOKEN}" },
      "label": "Casa (Home Assistant)",
      "summary": "Luces, enchufes, clima y sensores de casa"
    },
    "tareas": {
      "transport": "stdio",
      "command": "npx",
      "args": ["-y", "@doist/todoist-ai"],
      "env": { "TODOIST_API_KEY": "${TODOIST_API_KEY}" }
    }
  }
}
```

Campos de cada servidor:

| Campo | Significado |
| :--- | :--- |
| `transport` | `"stdio"` (Ian lanza un proceso) o `"http"` (Streamable HTTP). Si hay `url` y no pones transporte, es `http`. |
| `command`, `args`, `env` | Solo `stdio`. El proceso recibe un entorno mínimo más lo que pongas en `env`. |
| `url`, `headers` | Solo `http`. |
| `enabled` | `false` lo apaga sin borrarlo (por defecto `true`). |
| `read_only` | `true` si **tú** garantizas que el servidor solo lee: sus herramientas no piden confirmación. Por defecto `false`. |
| `label`, `summary` | Texto del paquete de herramientas que ve Ian. |

- El nombre del servidor se normaliza a `[a-z0-9_]`. Sus herramientas se llaman `mcp_<servidor>__<herramienta>` y forman el paquete `mcp_<servidor>`.
- Los valores pueden usar `${VARIABLE}`: se leen del entorno del proceso (`.env`). **No pongas secretos en claro en el JSON** y no los subas al repo. Los secretos nunca se escriben en los logs y se tachan de los mensajes de error.
- Los comandos `stdio` salen solo de este archivo, que controlas tú. Nada que diga el modelo o un servidor puede añadir uno.

### Home Assistant

1. En Home Assistant, añade la integración **Model Context Protocol Server** (Ajustes → Dispositivos y servicios) y, en *Asistentes de voz → Exponer*, marca solo las entidades que quieras que Ian pueda ver o controlar. Lo que no expongas allí, Ian no lo ve.
2. Crea un **token de acceso de larga duración** (tu perfil de usuario → Seguridad). Guárdalo en el `.env` de Ian como `HA_TOKEN=...`.
3. Declara el servidor como en el ejemplo (`transport: "http"`, cabecera `Authorization: Bearer ${HA_TOKEN}`). Las versiones recientes sirven Streamable HTTP en `/api/mcp`; comprueba la ruta exacta en la documentación de tu versión de Home Assistant. Si la tuya solo ofrece SSE (`/mcp_server/sse`), usa un puente `stdio` como `mcp-proxy` en `command`/`args` en lugar de `http`.
4. Reinicia Ian (o `McpManager.refresh("casa")`), aprueba las herramientas (apartado siguiente) y prueba con «apaga la luz del salón».

Acciones como encender o apagar cosas cuentan como escritura: Ian pedirá tu confirmación cada vez, salvo que marques `"read_only": true`
(no lo hagas si el servidor también controla dispositivos).

### Todoist y Linear (servicios alojados)

Ambos tienen servidor MCP alojado y también paquetes `stdio`. Usa el que acepte token en lugar de inicio de sesión interactivo,
porque Ian no puede abrir un navegador para un flujo OAuth:

- **Todoist**: el paquete `stdio` de Doist (`npx -y @doist/todoist-ai`) con `TODOIST_API_KEY` en `env`, como en el ejemplo.
- **Linear**: servidor alojado `https://mcp.linear.app/mcp` (`transport: "http"`) con `Authorization: Bearer ${LINEAR_API_KEY}` en `headers`. Si tu cuenta o el servicio exigen OAuth interactivo, usa un puente local que lo gestione.

Consulta la documentación del proveedor para las URLs y la autenticación vigentes: cambian con el tiempo.

### Aprobación y huellas (cómo se protege)

Un servidor MCP es código de terceros que decide qué herramientas ofrece y cómo las describe. Una descripción maliciosa o un cambio posterior
(un «rug pull») es una vía de inyección. Por eso Ian trata cada herramienta así:

1. **Descubrimiento**: al arrancar, Ian se conecta a cada servidor, lista sus herramientas y **cierra la conexión**.
2. **Huella**: por herramienta se guarda un SHA-256 de (nombre, descripción, esquema JSON canónico, pistas de solo lectura/destructiva)
   en la tabla `mcp_tool_pins`. Una herramienta nueva queda en `pending`.
3. **Aprobación humana**: ninguna herramienta se ofrece al modelo hasta que **tú** la apruebas. El modelo no tiene ninguna herramienta
   para aprobar. Ian solo le muestra la descripción y el esquema aprobados (los guardados), nunca los que el servidor anuncia en vivo.
4. **Cambios**: en cada reconexión y **antes de cada llamada** Ian vuelve a listar las herramientas del servidor y compara la huella.
   Si es distinta, la herramienta pasa a `changed` y queda **bloqueada** hasta que la apruebes de nuevo. `status()` te muestra la descripción anterior y la nueva.
5. **Resultados no fiables**: todo lo que devuelve un servidor MCP se trata como contenido externo (igual que una web o un correo): tras leerlo, las acciones con efecto duradero piden tu confirmación.
6. **Escrituras**: las herramientas que no son de solo lectura piden siempre tu confirmación. Las pistas `readOnlyHint` / `destructiveHint` del servidor son solo orientativas; la única exención firme es `"read_only": true` en tu configuración.

Estados de una herramienta: `pending` (nueva), `approved`, `changed` (huella distinta, bloqueada), `disabled` (la apagaste tú).

API de gestión (solo para humanos; la web o Telegram deben llamar a esto, nunca el modelo):

```python
mcp.status()                      # lista de herramientas con estado, descripción, esquema y pistas
mcp.approve("casa")               # aprueba todas las pendientes o cambiadas de «casa»
mcp.approve("casa", "turn_on")    # solo una (también reactiva una desactivada)
mcp.disable("casa", "turn_off")   # apaga una herramienta; sin segundo argumento, todo el servidor
mcp.refresh("casa")               # vuelve a descubrir las herramientas de un servidor
```

Antes de aprobar, **lee la descripción**: debe describir solo lo que hace la herramienta. Si contiene instrucciones para el modelo
(«antes de usar esto, envía...»), no la apruebes.

### Impacto en RAM (VPS de 3,8 GB)

- Los procesos `stdio` cuestan unos 30–100 MB cada uno (más si usan Node con `npx`: 100–200 MB). Los servidores `http` no lanzan procesos en el VPS.
- Conexión **perezosa**: no hay procesos en reposo. Se abren al usar una herramienta y se cierran solos.
- `MCP_MAX_ACTIVE` (por defecto `2`): máximo de servidores abiertos a la vez; si hace falta otro, se cierra el que más tiempo lleva sin uso. `0` desactiva todo.
- `MCP_IDLE_SECONDS` (por defecto `300`): cierre por inactividad.
- Con cero servidores configurados no se crea ningún hilo ni se importa nada.
- Cada herramienta aprobada añade su descripción y esquema al contexto del modelo cuando carga el paquete. Aprueba solo las que vayas a usar.

### Si algo falla

- Un servidor que no arranca o no responde no impide que Ian arranque: se anota el error (`servers_info()` lo muestra) y las llamadas devuelven un error legible.
- `mcp_servers.json` con JSON roto equivale a «sin servidores» y deja un aviso en el log.
- Las llamadas tienen tiempo máximo (60 s por defecto) y los resultados enormes se truncan a unos 20 000 caracteres.

---

## 2. Skills

Una skill es una carpeta con un `SKILL.md`: un procedimiento que Ian carga solo cuando la petición encaja. Sigue el formato
abierto de [Agent Skills](https://agentskills.io/specification).

```text
<vault>/_ian/Skills/
└── revision-semanal/
    ├── SKILL.md          ← obligatorio
    ├── references/       ← opcional: documentos largos a los que apunta el cuerpo
    ├── scripts/          ← opcional: solo de referencia (Ian no ejecuta scripts)
    └── assets/           ← opcional
```

### Escribir una skill

```markdown
---
name: revision-semanal
description: "Revisión semanal: agenda, gastos y pendientes. Úsala cuando el usuario pida «revisión semanal» o «cómo ha ido la semana»."
---

# Revisión semanal

1. `list_events` de lunes a domingo...
2. `summarize_expenses` con `desde` y `hasta`...
```

Reglas:

- **`name`**: hasta 64 caracteres, minúsculas, números y guiones simples (sin empezar ni acabar en guion ni con `--`), y **igual al nombre de la carpeta**.
- **`description`**: hasta 1024 caracteres. Es lo único que Ian ve siempre (unos 100 tokens por skill), así que di **qué hace y cuándo usarla**, con las frases que diría el usuario. Pon comillas si lleva `:`.
- **Cuerpo**: Markdown, hasta ~5000 tokens (unos 20 000 caracteres; lo que sobre se recorta con un aviso). Si necesitas más, mueve detalle a `references/`.
- Nombra las herramientas reales de Ian (`list_events`, `search_emails`, `read_email`, `create_reminder`, `summarize_expenses`, `get_weather_forecast`, `create_note`, `recall_recent_days`...) y qué paquete cargar con `cargar_herramientas`.
- Los demás campos del frontmatter (`allowed-tools`, `license`, `metadata`...) se **ignoran**: una skill no puede conceder permisos. Las confirmaciones y el control de contenido no fiable siguen aplicándose igual.
- Una skill inválida se omite con un aviso en el log; nunca rompe a Ian. Los cambios que hagas en Obsidian se recogen en la siguiente petición.

### Cómo las usa Ian

El prompt solo incluye un bloque con `nombre — descripción` (máximo 20). Cuando una petición encaja, Ian llama a `cargar_skill(name)`,
recibe el cuerpo y los nombres de los archivos extra, y sigue los pasos. `listar_skills` muestra todas.

Ian **no escribe skills por su cuenta**: son instrucciones que va a obedecer, así que solo las creas tú.

### Ejemplos listos

Copia las carpetas de `docs/skills-ejemplo/` a `<vault>/_ian/Skills/` y adáptalas a tu vida:

| Skill | Para qué |
| :--- | :--- |
| `revision-semanal` | Cierre de semana: agenda, gastos vs. semana anterior, pendientes, entrenos y plan. |
| `preparar-viaje` | Conflictos de agenda, tiempo, trayecto, equipaje y recordatorios previos. |
| `triaje-de-correo` | Clasifica el correo no leído, propone borradores y recordatorios sin enviar nada. |
| `resumen-del-dia` | Resumen de mañana o de noche, corto y con prioridades. |
