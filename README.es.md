# F1 Strategy Agent

[English](README.md)

Una plataforma de Fórmula 1 que se está reconstruyendo por fases: un pipeline que ingiere sesiones históricas de OpenF1 y las reproduce como si fueran en vivo, un simulador de estrategia con un modelo predictivo de neumáticos y tiempos de vuelta, y un asistente que responde con datos que recuperó y los cita. El plan, el estándar que sigue el código y la fase actual están en [AGENTS.md](AGENTS.md).

## Qué existe hoy

Fase 0, la base:

- **Backend** (`backend/`): Python 3.12, FastAPI, `GET /api/health` nombra el commit del que se construyó su imagen. En capas: dominio, aplicación y adaptadores; `import-linter` rompe el build si una capa interna importa una externa.
- **Frontend** (`frontend/`): React, Vite y TypeScript en modo estricto. Muestra el estado de la API mediante un cliente generado a partir del esquema OpenAPI del backend.
- **Infraestructura** (`infra/compose.yaml`): PostgreSQL con pgvector, MongoDB, Redis para los replays, un segundo Redis para el presupuesto del asistente, el backend y el frontend.
- **CI** (`.github/workflows/ci.yml`): las mismas comprobaciones que `make check` en cada pull request, una comprobación de que el cliente generado coincide con la API, pruebas de mutación del dominio y una prueba de humo del stack completo con las comprobaciones del borde. `main` recibe cambios solo por pull request con estas comprobaciones en verde; la dueña puede hacer merge con una en rojo (ADR 0010).

Fase 1, la ingesta:

- **Datos crudos de OpenF1 en MongoDB**: cada respuesta de las sesiones de carrera y clasificación de una temporada, un documento por petición, identificado por el endpoint y sus parámetros. Una sesión se ingiere cuando terminó hace al menos `SESSION_SETTLE_H` horas (6 por defecto), así que también funciona con la temporada en curso: lánzalo de nuevo tras un fin de semana de carrera y añade solo las sesiones nuevas. El cliente respeta el límite gratuito de OpenF1 (3 peticiones por segundo, 30 por minuto) y solo reintenta los errores que pueden salir bien al repetir.
- **Telemetría del coche** (`car_data`, `location`) del último Gran Premio asentado, por piloto en ventanas de 30 minutos. Solo se guarda la telemetría de una sesión: cuando una nueva queda guardada completa, se borra la anterior, porque cada carrera pesa unos 150 MB y el plan gratuito de MongoDB tiene 512 MB ([ADR 0007](docs/adr/0007-telemetry-of-the-latest-grand-prix.md)).

Fase 2, el modelo limpio:

- **Tablas tipadas en PostgreSQL** para cada sesión ingerida: meetings, sesiones, pilotos por sesión, vueltas, stints, paradas, intervalos, posiciones, control de carrera, clima, resultados, fases de clasificación, parrilla de salida, adelantamientos y radio del equipo. Los tiempos y gaps son números exactos, un gap de "+1 LAP" es un número de vueltas, los conjuntos cerrados son enums y las restricciones rechazan lo que la temporada 2024 no mostró ([ADR 0008](docs/adr/0008-deterministic-clean-model.md)).
- **Una carga determinista**: los mismos datos crudos dan las mismas filas, sin importar el orden, el número de workers o una caída a mitad. Cada sesión se reemplaza entera en una transacción, volver a lanzarlo carga solo lo que cambió, y una sesión con datos malos falla sola, con el documento y la fila que la causaron.

Fase 3, el replay:

- **Una API de replay** sobre cualquier sesión del modelo limpio: `POST /api/replays` inicia uno de 1x a 60x, `/pause`, `/resume` y `/speed` lo controlan, `/seek` lo lleva al inicio más temprano de una vuelta ([ADR 0012](docs/adr/0012-seek-to-a-lap.md)), `DELETE /api/replays/{id}` lo detiene y libera su lugar ([ADR 0011](docs/adr/0011-a-viewer-stops-their-replay.md)), y `GET /api/replays/{id}/events` transmite sus vueltas, posiciones, intervalos, paradas, control de carrera, clima, adelantamientos y radio del equipo por Server-Sent Events, en el orden y al ritmo en que ocurrieron. Un espectador que se reconecta sigue después de su último evento; tras ir a una vuelta, el stream vuelve a empezar con un reset y luego lo que sigue vigente en esa vuelta (la última posición, intervalo y vuelta de cada piloto, el último clima, y todas las paradas, mensajes de control de carrera, adelantamientos y radios), así que una vuelta tardía aparece en menos de un segundo ([ADR 0013](docs/adr/0013-a-seek-sends-what-is-still-current.md)). Los eventos pasan por un stream de Redis por replay; la misma sesión da siempre el mismo stream ([ADR 0009](docs/adr/0009-replay-from-the-clean-model.md)).
- **Las sesiones cargadas**: `GET /api/sessions` lista todas las sesiones del modelo limpio con su Gran Premio, la más reciente primero, y `GET /api/sessions/{session_key}` añade sus pilotos con su equipo y su color, y su última vuelta.
- **La pantalla del replay** en http://localhost:8080: elige un Gran Premio, una de sus sesiones y una velocidad, y mírala tal como ocurrió: la vuelta del líder y la última bandera de toda la pista, la timing tower (posición, intervalo o gap al líder, última vuelta, neumático y su edad, última parada), la última vuelta del piloto que sigues con sus sectores y trampas de velocidad, el clima y el control de carrera. Pausa, reanuda y cambia la velocidad mientras se reproduce, o escribe una vuelta y ve a ella: la pantalla se rehace como estaba al inicio de esa vuelta y sigue; elegir otra sesión detiene el replay que dejas. El panel de estrategia abre la pestaña Simulator con la carrera del replay elegida, cuando esa carrera está calibrada, y la pestaña Assistant; el mapa del circuito tiene su lugar en la pantalla, pero aún no está construido. Cada número de la pantalla llegó en un evento: la pantalla guarda el último valor de cada uno y todos los mensajes de control de carrera.

Fase 4, el motor predictivo:

- **Un modelo de tiempo por vuelta por carrera**, calibrado con sus vueltas limpias: por compuesto, un tiempo base y una degradación por vuelta de edad del neumático; una pendiente por vuelta de carrera compartida por los compuestos de seco (el combustible que se quema y la pista que mejora juntos, porque no hay datos de combustible) y otra para los intermedios (la pista se seca mientras ruedan), y el ritmo de cada piloto frente al coche promedio. Una vuelta cuenta solo si nada más explica su tiempo: se dejan fuera la vuelta 1, las vueltas de boxes, los periodos de safety car, virtual safety car y bandera roja y la vuelta siguiente, las vueltas con lisos bajo la lluvia y los 20 minutos después, y las vueltas anómalas, cada una con su motivo ([ADR 0014](docs/adr/0014-per-race-linear-lap-time-model.md)).
- **Predicción de un stint**: dado un compuesto, la edad del neumático, la primera vuelta y el número de vueltas, el tiempo de cada vuelta, para un piloto o para el coche promedio, marcado cuando el neumático es más viejo o más nuevo que cualquier vuelta calibrada de esa carrera. Dejando fuera el último stint de al menos 10 vueltas limpias de cada piloto y prediciéndolo con el resto de la carrera, el error medio por vuelta es 0,46 s en la mediana y 0,80 s en el percentil 90 con neumáticos de seco en la temporada 2024.
- Todavía sin calibrar, y se dice: combustible inicial, viento, agresividad del piloto, neumáticos de lluvia extrema y sprints. La temperatura de pista se registra por carrera, no se ajusta.

Fase 5, el simulador:

- **La pérdida en pit de cada carrera**, medida con sus propias paradas: una parada cuesta su vuelta de entrada y su vuelta de salida frente a la vuelta anterior y la posterior del mismo piloto, y el valor de la carrera es la mediana de sus paradas útiles (de 19,2 s en Spa a 29,5 s en Singapur en 2024). La lluvia no excluye una parada, porque las vueltas de alrededor tienen la misma lluvia; sí la excluyen el safety car, el virtual safety car o la bandera roja, otra parada al lado o estar justo después de la vuelta 1, cada una con su motivo. Una carrera medida con menos de 5 paradas conserva su valor, marcado como poco fiable: Interlagos en 2024, con 1 ([ADR 0015](docs/adr/0015-pit-loss-from-neighbouring-laps.md)).
- **Cada petición se puede rastrear con un id**: cada respuesta de la API lleva `X-Request-ID`, y el backend escribe una línea JSON por petición (método, plantilla de la ruta, status, código de error, duración) y todas las demás líneas con ese id. Todo error responde `{"detail", "code", "request_id"}`, con `code` de una lista cerrada, y la pantalla muestra el id de la petición junto al error. Un fallo inesperado se registra una vez con su traza y responde 500 sin ella. `GET /api/health/ready` comprueba PostgreSQL y los dos Redis y responde 503 nombrando el que no contesta; el healthcheck del stack lo usa. En el borde, nginx da a cada petición su propio id (nunca el del cliente), responde a un cuerpo de más de 8 KB con 413 `payload_too_large` y a más de 30 peticiones por segundo desde una dirección (ráfagas de 60) con 429 `rate_limited` en la misma forma, y pone una política de seguridad de contenido y las demás cabeceras de seguridad en cada respuesta ([ADR 0016](docs/adr/0016-request-tracing-and-edge-limits.md)). También le dice al navegador que compruebe `index.html` en cada carga y que guarde un año los scripts y estilos con hash, y responde 404 a uno que el build ya no tiene, así que un build nuevo llega a cada navegador en su siguiente carga ([ADR 0019](docs/adr/0019-the-edge-says-how-long-a-browser-keeps-each-file.md)). Las fuentes también salen del build, así que ninguna pantalla carga nada de otro origen ([ADR 0020](docs/adr/0020-the-fonts-are-served-by-the-edge.md)).
- **Estrategias simuladas sobre la calibración de una carrera**: varias estrategias de stints (compuesto, vueltas, edad del neumático al empezar), para un piloto o el coche medio. Cada vuelta es la predicción del modelo, cada parada suma una vez la pérdida en boxes de la carrera, y cada estrategia recibe su tiempo total de carrera y su diferencia con la más rápida; una que la carrera no puede correr (vueltas que no suman las de la carrera, un compuesto que no calibró, una parada donde no hay pérdida en boxes) se rechaza con su razón y el stint. Cada resultado nombra sus advertencias (pérdida en boxes no fiable, edad del neumático fuera de las calibradas, un solo compuesto de seco) y lo que el modelo deja fuera: la salida parada, el combustible inicial, el viento, la agresividad del piloto, la temperatura de pista y la lluvia sobre neumáticos de seco en las 4 carreras de 2024 que tuvieron lluvia, ahora contada con cada calibración ([ADR 0017](docs/adr/0017-strategy-simulation-in-the-race-it-was-calibrated-on.md)).
- **Una API del simulador**, después de `make calibrate`: `GET /api/races` lista las carreras calibradas, la más antigua primero, y `GET /api/races/{session_key}` da lo que lleva el modelo de una carrera, para construir un formulario con ello: sus vueltas, los compuestos que puede correr un stint con sus edades de neumático calibradas y su error, los pilotos con ritmo calibrado, la pérdida en boxes y si es fiable, la temperatura de pista, las lecturas de lluvia y lo que no se modela. `POST /api/simulations` recibe la carrera, un piloto opcional (sin piloto, el coche medio) y de 1 a 4 estrategias de 1 a 6 stints, y responde cada estrategia simulada o rechazada, en orden; no se guarda nada. Una carrera o un piloto sin calibración responde 404 `race_not_calibrated` o `driver_not_calibrated`, y un cuerpo fuera de esos límites, 422. En el borde, `/api/simulations` además se limita a 5 peticiones por segundo por dirección (ráfagas de 10).
Fase 6, el asistente:

- **La API del asistente** ([ADR 0023](docs/adr/0023-the-assistants-api-and-tools.md)): `GET /api/assistant` dice si el asistente está disponible, la pregunta más larga que acepta y sus cuatro preguntas sugeridas, y `POST /api/answers` recibe una pregunta y transmite la respuesta por Server-Sent Events: pasos tipados, texto, citas de las filas que devolvió una herramienta, un `discard` que retira el texto de un turno que terminó llamando herramientas, un rechazo con una sugerencia y un `done` o `error` final con su código y el id de la petición. Con `ASSISTANT_ENABLED` en true y una `ANTHROPIC_API_KEY`, la respuesta viene de Claude (`ASSISTANT_MODEL`) en un bucle acotado sobre herramientas de solo lectura: `find_races`, `race_results`, `driver_strategy`, `lap_times`, `race_control` y `weather` leen el modelo limpio, y `simulate_strategies` corre el simulador sobre una carrera calibrada. Antes de su primer turno, la respuesta lee qué temporadas tienen carreras en el modelo limpio y se lo dice al modelo, así que una pregunta sobre otra temporada se rechaza sin leer datos; cada resultado de una herramienta le llega al modelo como valores con su etiqueta y su unidad, nunca como nombres de columna. Cada cita nombra una fila o una simulación que devolvió una de ellas ([ADR 0021](docs/adr/0021-the-assistant-is-a-bounded-tool-loop-behind-one-port.md)); las rondas, el tiempo y los tokens de salida por turno de una respuesta los acotan ajustes `ASSISTANT_*`, y el backend no arranca con un timeout del modelo que no sea menor que el de la respuesta. Una pregunta más larga que `ASSISTANT_QUESTION_MAX_CHARS` responde 422. Mientras `ASSISTANT_ENABLED` vale false, el valor por defecto, no hace falta clave y toda pregunta responde 503 `assistant_disabled`. Cada respuesta reserva `ASSISTANT_ANSWER_RESERVE_USD` contra un presupuesto de `ASSISTANT_DAILY_BUDGET_USD` por día UTC y `ASSISTANT_MONTHLY_BUDGET_USD` por mes UTC, guardado en un Redis propio que escribe a disco cada segundo para que un reinicio no borre el gasto ([ADR 0029](docs/adr/0029-the-assistant-has-its-own-persistent-redis.md)), y al terminar se le cobra su coste real a los precios `ASSISTANT_PRICE_*` ([ADR 0022](docs/adr/0022-the-assistants-threat-model-and-budget.md)). Una reserva que pasaría cualquiera de los dos pausa el asistente: `GET /api/assistant` responde `paused` con `resumes_at`, la próxima medianoche UTC o el primer día del mes siguiente, y una pregunta responde 503 `assistant_paused`; el límite de gasto del proveedor lo pausa hasta el fin de mes, con `resumes_at` nulo. Más de `ASSISTANT_MAX_CONCURRENT` respuestas a la vez, entre instancias, responden 503 `assistant_busy`. Cada respuesta escribe una línea de log `answer` con el id de su petición: su resultado o código de error, las herramientas que llamó en orden, sus rondas, sus tokens de entrada, de escritura y lectura de caché y de salida, su coste en USD y su duración; de la pregunta, solo su longitud y los primeros 12 dígitos hex de su SHA-256. En el borde, `/api/answers` se limita a 6 preguntas por minuto por dirección (ráfagas de 2), y su stream pasa sin buffer durante hasta 120 segundos.

- **La pantalla del simulador**, la pestaña Simulator junto a Replay: elige una carrera calibrada y un piloto o el coche medio, y arma hasta 4 estrategias de hasta 6 stints con los compuestos que calibró esa carrera, cada stint con sus vueltas y la edad del neumático al empezar. La pantalla muestra el modelo de la carrera (vueltas, pérdida en boxes y si es fiable, temperatura de pista, error del modelo, los compuestos calibrados y sus edades de neumático), y después cada estrategia como la respondió la API: su total, su diferencia con la más rápida, sus paradas y advertencias, o por qué se rechazó; un gráfico de los tiempos por vuelta de cada estrategia simulada, punteado donde el neumático es más viejo o más nuevo que cualquiera de los calibrados, con cada parada marcada; y lo que la simulación deja fuera. La pestaña abierta vive en la URL (`#/replay`, `#/simulator`), así que una recarga o un enlace la vuelven a abrir, y un replay sigue en marcha detrás del simulador ([ADR 0018](docs/adr/0018-screens-state-and-charts-in-the-frontend.md)).

- **La pantalla del asistente**, la pestaña Assistant (`#/assistant`): las preguntas sugeridas, que se preguntan con un toque, y un cuadro de pregunta con el límite de largo de la API, con una línea que dice que la pregunta se envía a los proveedores del modelo y no se guarda en ningún lado. La respuesta muestra como pasos las herramientas que usa mientras corren, y después transmite su texto en párrafos, viñetas y negritas, leídos por un parser propio del frontend y nunca mostrados como HTML, así que un enlace o una etiqueta que escriba el modelo quedan como texto plano ([ADR 0022](docs/adr/0022-the-assistants-threat-model-and-budget.md)). Cada cita abre un panel con la fila que nombra, con los nombres de columna del modelo limpio, o con la simulación que nombra: las estrategias pedidas y la respuesta del simulador, como la muestra la pestaña Simulator. El texto que el modelo escribe antes de llamar una herramienta desaparece cuando la herramienta arranca, así que solo queda la respuesta. Una respuesta que termina antes muestra su mensaje y el id de la petición; una pregunta rechazada muestra por qué y ofrece una pregunta sugerida con un toque. Mientras el asistente está apagado, la pestaña lo dice; mientras está en pausa, además reproduce una respuesta grabada a su ritmo real. Las pestañas de replay y simulador funcionan en ambos casos.

- **El Reglamento Deportivo de la FIA, guardado por edición** ([ADR 0024](docs/adr/0024-regulations-by-edition-embedded-in-pgvector.md)): un manifiesto versionado lista cada edición de 2023 a 2026 (la Sección B en 2026) con su issue, revisión, fecha del issue, URL en fia.com y SHA-256, y `make ingest-rules` guarda cada PDF en MongoDB tal como llega. `make embed` divide cada edición guardada en sus reglas numeradas y las embebe con `voyage-4` de Voyage AI en pgvector; una nueva corrida embebe solo los fragmentos que cambiaron. La herramienta `search_rules` del asistente busca en la edición vigente el día de la carrera consultada y cita cada artículo con un extracto y un enlace a su página del PDF de la FIA; también necesita una `VOYAGE_API_KEY`, y la acotan los settings `RULES_*`.

## Ejecutarlo en local

Requisitos: Docker, [uv](https://docs.astral.sh/uv/), Node.js 22 y GNU Make.

```sh
cp .env.example .env
make up
```

Abre http://localhost:8080; la pantalla del replay lista las sesiones cargadas con `make transform` (más abajo), y la pestaña Simulator las carreras calibradas con `make calibrate`. `make down` detiene el stack. `make up` también lleva el esquema de PostgreSQL a la última migración; `make migrate` hace solo eso. Un `.env` copiado antes de la fase 2 necesita las líneas nuevas `POSTGRES_CONNECT_TIMEOUT_S` y `TRANSFORM_*` de `.env.example`, y uno copiado antes de la fase 3 las líneas `POSTGRES_POOL_SIZE`, `REDIS_*` y `REPLAY_*`, incluida `REPLAY_APPEND_BATCH`; uno copiado antes de la fase 5 necesita `LOG_LEVEL` y `READINESS_TIMEOUT_S`, y uno copiado antes de la fase 6 las líneas `ASSISTANT_*` y `FIA_*` y `ANTHROPIC_API_KEY`, y las líneas `VOYAGE_*`, `EMBEDDING_*` y `RULES_*`; uno copiado antes de la fase 7 necesita `TRANSFORM_WAITING_LIMIT_H`.

Con el stack levantado, ingiere datos crudos:

```sh
make ingest YEAR=2026              # sesiones de carrera y clasificación asentadas, unos 20 minutos por temporada completa
make ingest-telemetry              # car_data y location del último Gran Premio asentado
make ingest-telemetry SESSION=9472 # o de otra sesión (carrera de Baréin 2024); cualquiera reemplaza la telemetría guardada
make ingest-rules YEAR=2024        # las ediciones del Reglamento Deportivo de la FIA de una temporada en el manifiesto, 2023 a 2026
make embed YEAR=2024               # divide y embebe esas ediciones con Voyage AI, unos 2 minutos por temporada
```

Si una ejecución falla, termina con código 1 y una línea que dice qué petición falló. Vuelve a lanzar el mismo comando: lo ya guardado se salta y la ejecución sigue desde ahí. Una edición cuya descarga no coincide con el SHA-256 del manifiesto hace fallar la ejecución, diciendo cuál, y no se guarda.

`make embed` necesita una `VOYAGE_API_KEY`. Voyage limita una cuenta sin método de pago a 3 requests y 10K tokens por minuto, que los lotes de una temporada superan, así que la corrida falla con 429 hasta agregar uno; los primeros 200M tokens de `voyage-4` son gratis igual. Una corrida que se corta la reanuda la siguiente.

Carga una temporada ingerida en el modelo limpio de PostgreSQL:

```sh
make transform YEAR=2026 # cada sesión ingerida que cambió desde su última carga, en alrededor de un minuto por temporada
```

Una sesión cuyos datos crudos aún están incompletos espera a la siguiente ejecución, y cuando lleva esperando más de `TRANSFORM_WAITING_LIMIT_H` la ejecución la nombra en stderr; una sesión con datos que el esquema no describe falla sola, con una línea que dice el documento y la fila, y la ejecución termina con código 1. Volver a lanzarlo carga solo lo que cambió (ADR 0008).

Calibra el modelo de tiempo por vuelta de cada carrera de una temporada ya transformada:

```sh
make calibrate YEAR=2024 # cada carrera cuyas filas limpias o cuyo modelo cambiaron, en unos segundos por temporada
```

Una carrera cuyas vueltas limpias no alcanzan para determinar el modelo queda registrada como no calibrada, con su motivo; una cuyo control de carrera el modelo no describe falla sola, diciendo el mensaje, y la ejecución termina con código 1. Un transform que vuelve a cargar una carrera borra su calibración, y la siguiente ejecución la calcula de nuevo (ADR 0014). La calibración incluye también la pérdida en pit de la carrera; una calibración hecha antes de que existiera se calcula de nuevo en la siguiente ejecución (ADR 0015). `make migrate` borra las calibraciones hechas antes de contar las lecturas de lluvia, y la siguiente ejecución las calcula de nuevo (ADR 0017).

O corre todos los pasos de una vez, como lo hace el job semanal (ADR 0028):

```sh
make refresh # la temporada en curso: ingest, transform, calibrate, ingest-rules, embed y luego la telemetría más reciente
make rebuild # lo mismo para cada temporada desde 2023, unos 100 minutos en un stack vacío (6039 s el 2026-12-16)
```

Cada paso lee las temporadas al instante en que empezó la ejecución, y la ejecución se detiene en el primer paso que falla, con una línea `refresh:` que dice cuál y de qué temporada. La temporada en curso es la del último Gran Premio asentado, así que en enero todavía se refresca la temporada que terminó. Una segunda ejecución no descarga nada nuevo.

Para encender el asistente, con una temporada ya transformada y su reglamento embebido: pon `ASSISTANT_ENABLED=true` y una `ANTHROPIC_API_KEY` en `.env`, y vuelve a correr `make up`. Pon también un límite de gasto en el workspace de Anthropic (25 USD al mes aquí, ADR 0022); la app mantiene su propio presupuesto diario y mensual por debajo.

## El servidor

Producción corre en un Droplet de DigitalOcean (Basic, 1 vCPU, 2 GB) en Nueva York ([ADR 0026](docs/adr/0026-one-vps-runs-the-compose-stack-deployed-by-sha.md)). Un servidor nuevo se hace desde el repositorio:

1. Crea el Droplet con Ubuntu 24.04 (LTS) x64 y tu propia clave SSH pública, con IPv6 encendido. La imagen de DigitalOcean entra como `root`, con esa clave.
2. Crea la clave con la que entra el deploy, una clave Ed25519 (`ssh-keygen -t ed25519 -C f1-deploy`, o la clave SSH de un gestor de contraseñas). Su mitad privada va a GitHub Secrets con el workflow de deploy.
3. Prepara el host, con las dos claves públicas en archivos:

   ```sh
   scp infra/server/provision.sh admin.pub deploy.pub root@<dirección>:
   ssh root@<dirección> sh provision.sh admin.pub deploy.pub
   ```

   Crea el usuario `ops`, con tu clave y sudo, y el usuario `deploy`, con la clave del deploy y Docker; después apaga el login de root y el SSH con contraseña, así que desde entonces entras como `ops`. Instala Docker Engine con el plugin de compose, aplica por sí mismo las actualizaciones de seguridad (las de Ubuntu y las de Docker) y reinicia por ellas a las 04:00 UTC, y agrega un archivo de swap de 2 GB y un firewall del host (`ufw`: 22, 80 y 443, IPv4 e IPv6). Se detiene, diciendo la causa, en un host que no sea Ubuntu 24.04 con su kernel 6.8, el que mongod 8 necesita. Córrelo otra vez como `ops` con `sudo` después de cambiarlo; en un host que ya coincide, no cambia nada.
4. Crea un Cloud Firewall (Networking > Firewalls) con entrada SSH, HTTP y HTTPS desde todo IPv4 e IPv6 y las reglas de salida por defecto, aplicado a la etiqueta del Droplet. Es stateful, así que las respuestas a las conexiones del propio host no necesitan regla.
5. Pide a Jael el registro DNS del subdominio, un `A` a la IPv4 del Droplet.
6. Crea el entorno `production` en la configuración del repositorio (Environments), que solo despliegue desde `main`, con estos secretos y variables. Solo el job de deploy los lee.

   | Nombre | Tipo | Valor |
   |---|---|---|
   | `DEPLOY_SSH_KEY` | secreto | la mitad privada de la clave del deploy, en formato OpenSSH |
   | `DEPLOY_KNOWN_HOSTS` | secreto | la línea de la host key del servidor, de `ssh-keyscan -t ed25519 <dirección>`; compara su huella con la que aceptó tu primer login |
   | `POSTGRES_PASSWORD`, `MONGO_ROOT_PASSWORD` | secreto | solo letras y dígitos; las bases guardan la contraseña de su primer arranque |
   | `ANTHROPIC_API_KEY`, `VOYAGE_API_KEY` | secreto | las claves del asistente y de los embeddings |
   | `DEPLOY_HOST` | variable | la IPv4 del Droplet |
   | `SITE_ADDRESS` | variable | el subdominio, que enciende HTTPS |
   | `ASSISTANT_ENABLED` | variable | `true` o `false` |

Desde entonces cada commit en `main` cuyo CI pasa lo despliega `.github/workflows/deploy.yml`: extrae el `infra/` del commit en `/srv/f1/releases/<sha>`, escribe `/srv/f1/.env` a partir del `.env.example` del commit con los valores de arriba y corre `infra/server/release.sh`, que corre `infra/deploy.sh` (migraciones, arranque, smoke test por la dirección pública, rollback) y conserva las releases del commit desplegado y del anterior. Un deploy que falla, o que hace rollback, hace fallar el workflow, y GitHub le manda un correo a la autora. Para aplicar un secreto o una variable que cambió, vuelve a correr el último deploy en Actions.

## Desarrollo

```sh
make install    # dependencias del backend y del frontend
make check      # lint, formato, tipos, reglas de capas, tests con cobertura, build, contrato de la API, compose de producción, el script de release
make fast-check # la mitad estática de make check, en un minuto; Claude Code la corre antes de un commit
make mutation   # pruebas de mutación del dominio en un contenedor Linux; falla si sobrevive un mutante
make assistant-eval # las 21 preguntas golden contra el modelo real, a través de un stack en marcha con el asistente encendido; cerca de 1 USD por corrida, ONLY=<id> para una sola
make compose-check # el compose de producción solo publica Caddy, y limita y reinicia cada servicio
make edge-check # contra un stack en marcha (STACK=prod: el stack de producción, detrás de Caddy): ids de petición, forma de los errores, límites, cabeceras, caché, fuentes, el stream de las respuestas y de quién se cree X-Forwarded-For, en nginx
make push       # solo STACK=prod: las imágenes del backend y del frontend de este commit a GitHub Container Registry; CI lo corre en cada commit a main
make deploy-check # solo STACK=prod, con el stack de producción en marcha: infra/deploy.sh falla un primer deploy, despliega este commit conservando solo las imágenes del anterior y revierte uno que falla
make release-check # infra/server/release.sh conserva la release desplegada y la anterior, las conserva todas cuando un deploy falla, y falla con un commit del que no tiene release
make format     # aplica los formateadores
make openapi    # regenera el cliente de la API del frontend tras cambiar un endpoint
```

## Cómo se construye

Las decisiones están registradas en [docs/adr/](docs/adr/README.md). Cada sesión de trabajo con el agente de IA deja una entrada en [docs/devlog/](docs/devlog/README.md).
