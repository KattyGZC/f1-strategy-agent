# F1 Strategy Agent

[English](README.md)

Reproduce una carrera pasada de Fórmula 1 como si fuera en vivo, prueba estrategias de paradas sobre un modelo de neumáticos calibrado en esa carrera, y pregúntale a un asistente que responde solo con datos que consultó, citando cada uno.

**En vivo:** https://fanf1strategy.jakoda.app. Lo despliega cada merge a `main`. Tiene cada temporada desde 2023, y un job semanal mantiene al día la temporada en curso.

## Qué hace

- **Replay.** Elige un Gran Premio, una sesión y una velocidad de 1x a 60x, y mírala desarrollarse: la torre de tiempos (posición, diferencia, última vuelta, neumático y su edad), el piloto que sigues con sus sectores y trampas de velocidad, el clima y los mensajes de dirección de carrera. Pausa, cambia la velocidad o salta a cualquier vuelta.
- **Simulador.** Elige una carrera y un piloto, arma hasta 4 estrategias de stints (compuesto, vueltas, edad del neumático) y compara su tiempo total de carrera y un gráfico vuelta a vuelta. Cada resultado dice qué deja fuera el modelo y dónde está extrapolando.
- **Asistente.** Pregunta por carreras, resultados, estrategias, tiempos de vuelta, clima o el Reglamento Deportivo de la FIA. Claude responde mediante herramientas de solo lectura sobre los mismos datos y el simulador; cada número cita la fila, la simulación o el artículo del reglamento del que salió, y abrir una cita la muestra.
- **Ayuda.** Cada pantalla tiene un tour corto que se abre en la primera visita y se puede repetir o saltar, los términos que lo necesitan (pit loss, edad del neumático, intervalo...) tienen su definición al lado, y la pestaña Help explica cada pantalla, los términos y lo que la app no hace.

Datos: todas las sesiones de Carrera y Clasificación desde 2023, de [OpenF1](https://openf1.org), y el Reglamento Deportivo de la FIA de cada temporada.

## Cómo funciona

```mermaid
flowchart LR
  OpenF1 -->|ingest| Mongo[(MongoDB<br/>respuestas crudas)]
  FIA[Reglamento FIA] -->|ingest| Mongo
  Mongo -->|transform, embed| PG[(PostgreSQL + pgvector<br/>modelo limpio)]
  PG -->|calibrate| PG
  PG --> API[FastAPI]
  API -->|eventos| Redis[(Redis<br/>streams de replay)]
  Redis -->|SSE| Web[App React]
  API --> Web
  API <-->|herramientas| Claude
```

1. **Ingest** guarda cada respuesta de OpenF1 tal como llega, dentro de su límite gratuito de peticiones. Una nueva corrida trae solo lo que falta.
2. **Transform** convierte los documentos crudos en tablas tipadas de PostgreSQL (vueltas, stints, paradas, intervalos, posiciones, dirección de carrera, clima, resultados). La misma entrada siempre da las mismas filas.
3. **Calibrate** ajusta un modelo de tiempo de vuelta por carrera sobre sus vueltas limpias, y mide la pérdida en boxes de la carrera en sus propias paradas.
4. **Servir**: la API reproduce una sesión mediante un stream de Redis por replay, simula estrategias sobre una calibración y corre el asistente. nginx sirve la app y limita la API; en producción Caddy va delante con HTTPS.

`make refresh` corre todo el barrido de la temporada en curso, en orden.

**Stack:** Python 3.12, FastAPI, psycopg y Alembic; React, Vite y TypeScript; PostgreSQL con pgvector, MongoDB, Redis; Claude para el asistente y Voyage AI para los embeddings; Docker Compose, nginx, Caddy; GitHub Actions y un servidor de DigitalOcean.

## Decisiones de ingeniería

Cada decisión tiene su registro en [docs/adr/](docs/adr/README.md).

- **Pipeline de datos determinista.** Los mismos datos crudos dan las mismas filas sin importar el orden, el número de workers o una caída a mitad de camino; cada sesión se carga en una transacción, y una sesión con datos malos falla sola, nombrando el documento y la fila ([ADR 0008](docs/adr/0008-deterministic-clean-model.md)).
- **Un modelo que declara su error.** Prediciendo el último stint de cada piloto a partir del resto de la carrera, el error medio es de 0,46 s por vuelta en la mediana y de 0,80 s en el percentil 90, con neumáticos de seco en la temporada 2024. Cada vuelta que el ajuste deja fuera tiene una razón con nombre ([ADR 0014](docs/adr/0014-per-race-linear-lap-time-model.md)).
- **Un asistente que no puede inventar un número.** Responde en un bucle acotado sobre herramientas de solo lectura, y una cita debe nombrar algo que una herramienta devolvió en esa respuesta ([ADR 0021](docs/adr/0021-the-assistant-is-a-bounded-tool-loop-behind-one-port.md)). Un presupuesto diario y mensual, guardado en un Redis persistente, lo pausa antes del límite de gasto; 21 preguntas de referencia se califican contra el modelo real ([ADR 0022](docs/adr/0022-the-assistants-threat-model-and-budget.md)).
- **Capas que el build hace cumplir.** El dominio es Python puro sin I/O; `import-linter` rompe el build si una capa interna importa una externa, y el mutation testing comprueba los tests del dominio.
- **Deploy por commit, con rollback.** CI construye imágenes etiquetadas con el SHA del commit. Un merge a `main` las despliega, corre un smoke test por la dirección pública y vuelve al commit anterior si falla ([ADR 0026](docs/adr/0026-one-vps-runs-the-compose-stack-deployed-by-sha.md)).
- **Peticiones rastreables.** Cada respuesta lleva un id de petición que comparten los logs y los mensajes de error, y los errores tienen una sola forma con un código de una lista cerrada ([ADR 0016](docs/adr/0016-request-tracing-and-edge-limits.md)).

## Ejecutarlo en local

Requisitos: Docker, [uv](https://docs.astral.sh/uv/), Node.js 22 y GNU Make.

```sh
cp .env.example .env
make up      # todo el stack, con la base de datos migrada
```

Abre http://localhost:8080. `make down` lo detiene. Después de traer cambios, compara tu `.env` con `.env.example`: una configuración nueva se agrega primero ahí.

### Cargar datos

```sh
make refresh # la temporada en curso: ingest, transform, calibrate, reglamento, embeddings, última telemetría
make rebuild # lo mismo para cada temporada desde 2023; unas 2 horas en un stack vacío
```

O un paso a la vez:

| Comando | Qué hace |
|---|---|
| `make ingest YEAR=2024` | Los datos crudos de OpenF1 de las sesiones ya cerradas de una temporada; unos 20 minutos por temporada |
| `make ingest-telemetry` | La telemetría de los autos del último Gran Premio (`SESSION=<key>` para otro); se guarda una sola sesión ([ADR 0007](docs/adr/0007-telemetry-of-the-latest-grand-prix.md)) |
| `make transform YEAR=2024` | El modelo limpio de PostgreSQL de lo ingerido; cerca de un minuto por temporada |
| `make calibrate` | El modelo de tiempo de vuelta y la pérdida en boxes de cada carrera de todas las temporadas cargadas, o solo de `YEAR=2024`; una carrera que no cambió se salta |
| `make ingest-rules YEAR=2024` | El Reglamento Deportivo de la FIA de la temporada, verificado contra el SHA-256 del manifiesto |
| `make embed YEAR=2024` | El reglamento dividido por artículo y convertido en embeddings con Voyage AI |

Cada paso se puede correr otra vez: salta lo que ya está hecho y sigue donde se detuvo una corrida fallida. Un fallo sale con código 1 y una línea que nombra lo que falló.

`make embed` necesita una `VOYAGE_API_KEY`. Sin un método de pago en la cuenta de Voyage, su límite de peticiones es demasiado bajo para una temporada, aunque los primeros 200M de tokens son gratis.

### Encender el asistente

Pon `ASSISTANT_ENABLED=true` y una `ANTHROPIC_API_KEY` en `.env`, y corre `make up` otra vez. Pon también un límite de gasto en el workspace de Anthropic; la app mantiene su propio presupuesto diario y mensual por debajo de él (`ASSISTANT_*` en `.env.example`). Con el asistente apagado, que es lo predeterminado, no hace falta ninguna clave y las demás pantallas funcionan igual.

## Producción

Un servidor de DigitalOcean corre el mismo stack de compose con un override de producción: imágenes por SHA, límites de memoria y Caddy como único servicio publicado. Cada commit en `main` cuyo CI pasa lo despliega [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml): copia el `infra/` del commit al servidor, escribe el `.env` desde GitHub Secrets, migra, arranca el stack y corre el smoke test; un fallo hace rollback y hace fallar el workflow. Después aplica los dashboards, las alertas y el chequeo de disponibilidad, e instala el timer de systemd que refresca la temporada en curso cada lunes a las 12:00 UTC sobre el commit desplegado ([ADR 0028](docs/adr/0028-a-systemd-timer-runs-the-weekly-refresh.md)). En el servidor, Alloy envía a Grafana Cloud los logs de cada contenedor, el journal, y la memoria y CPU del host y de los contenedores; ahí un dashboard muestra la tasa de peticiones, los errores del servidor, la latencia, el gasto diario del asistente y la memoria por contenedor, y encuentra cada línea de una petición por su id. Un chequeo sintético pide `/api/health/ready` cada minuto desde dos sondas, y sale un correo cuando el sitio está caído o no listo, al host le falta memoria o disco, o un contenedor se acerca a su límite de memoria, y cuando un refresh semanal falla, una sesión espera más que su límite o ningún refresh termina bien en 8 días ([ADR 0030](docs/adr/0030-grafana-cloud-watches-the-host-and-mails-the-author.md)). Cómo construir un servidor nuevo y qué secretos necesita: [docs/server.es.md](docs/server.es.md).

## Desarrollo

```sh
make install # dependencias del backend y del frontend
make check   # lint, formato, tipos, reglas de capas, tests con cobertura, build, contrato de la API, checks de compose y de release
```

| Comando | Qué hace |
|---|---|
| `make fast-check` | La mitad estática de `make check`, en cerca de un minuto |
| `make format` | Aplica los formateadores |
| `make openapi` | Regenera el cliente de la API del frontend después de cambiar un endpoint |
| `make mutation` | Mutation testing del dominio; falla si sobrevive un mutante |
| `make assistant-eval` | Las 21 preguntas de referencia contra el modelo real, mediante un stack corriendo; cerca de 1 USD por corrida, `ONLY=<id>` para una |
| `make edge-check` | Ids de petición, errores, límites, cabeceras y caché del borde de un stack corriendo |
| `make compose-check` | El archivo de compose de producción publica solo Caddy, y limita y reinicia cada servicio |
| `make deploy-check` | `infra/deploy.sh` contra un stack de producción local: primer deploy, deploy, rollback |
| `make release-check` | `infra/server/release.sh` conserva las releases correctas, instala el timer y espera a un refresh; `refresh-deployed.sh` corre el commit desplegado |
| `make alloy-check` | La configuración de Alloy se lee y usa solo argumentos que sus componentes tienen |
| `make grafana-check` | Cada regla de alerta resuelve y su PromQL y LogQL se leen bien; los dashboards y las alertas se aplican, y se vuelven a aplicar, en un Grafana desechable |
| `make grafana-apply` | Los dashboards y las alertas al stack de `GRAFANA_URL`; lo corre el deploy |
| `make synthetic-apply` | El chequeo de disponibilidad a Synthetic Monitoring en `GRAFANA_SM_URL`; lo corre el deploy |
| `make push` | Las imágenes de este commit a GitHub Container Registry; CI lo corre en `main` |

Agrega `STACK=prod` para correr un target contra el stack de producción en local. Las reglas que sigue el código están en [AGENTS.md](AGENTS.md).

## Cómo se construye

El proyecto se está reconstruyendo por fases con un agente de IA de programación. [AGENTS.md](AGENTS.md) tiene el estándar que siguen la autora y el agente y el estado de cada fase, [docs/adr/](docs/adr/README.md) las decisiones, y [docs/devlog/](docs/devlog/README.md) una entrada por sesión de trabajo: qué se pidió, qué propuso el agente, dónde se le corrigió y cómo se verificó cada resultado.

## Licencia

[MIT](LICENSE).
