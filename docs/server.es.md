# El servidor

[English](server.md)

Producción corre en un Droplet de DigitalOcean (Basic, 1 vCPU, 2 GB) en Nueva York ([ADR 0026](adr/0026-one-vps-runs-the-compose-stack-deployed-by-sha.md)). Un servidor nuevo se hace desde el repositorio:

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
   | `GRAFANA_CLOUD_TOKEN` | secreto | un token de una access policy de Grafana Cloud con `logs:write` y `metrics:write` sobre el stack, para Alloy |
   | `GRAFANA_DASHBOARDS_TOKEN` | secreto | un token de una service account del stack con rol Editor y el rol fijo "Write via Provisioning API", para los dashboards y las alertas |
   | `ALERT_EMAIL` | secreto | adónde llegan las alertas |
   | `GRAFANA_SM_TOKEN` | secreto | un token de acceso de Synthetic Monitoring (Testing and synthetics > Synthetics > Configuration > Access tokens, después de inicializar la app una vez) |
   | `GRAFANA_SM_URL` | variable | la dirección del backend de Synthetic Monitoring, de la página Configuration de la misma app, con `https://` |
   | `GRAFANA_LOKI_URL`, `GRAFANA_LOKI_USER` | variable | la URL de push de Loki del stack (`.../loki/api/v1/push`) y su user id, de los detalles del stack en el portal de Grafana Cloud |
   | `GRAFANA_PROM_URL`, `GRAFANA_PROM_USER` | variable | la URL de remote write de Prometheus del stack (`.../api/prom/push`) y su user id, de la misma página |
   | `GRAFANA_URL` | variable | la dirección del stack, como `https://<stack>.grafana.net` |

Desde entonces cada commit en `main` cuyo CI pasa lo despliega `.github/workflows/deploy.yml`: extrae el `infra/` del commit en `/srv/f1/releases/<sha>`, escribe `/srv/f1/.env` a partir del `.env.example` del commit con los valores de arriba y corre `infra/server/release.sh`, que corre `infra/deploy.sh` (migraciones, arranque, smoke test por la dirección pública, rollback) y conserva las releases del commit desplegado y del anterior. Un deploy que falla, o que hace rollback, hace fallar el workflow, y GitHub le manda un correo a la autora. Para aplicar un secreto o una variable que cambió, vuelve a correr el último deploy en Actions.


## El refresh semanal

Cada deploy instala `infra/server/systemd/` como units de usuario de `deploy` ([ADR 0028](adr/0028-a-systemd-timer-runs-the-weekly-refresh.md)): `f1-refresh.timer` arranca `f1-refresh.service` cada lunes a las 12:00 UTC, que corre `infra/refresh.sh` para la temporada en curso con las imágenes del commit desplegado. `provision.sh` mantiene corriendo el gestor de usuario de `deploy` sin nadie conectado (lingering), así que córrelo de nuevo en un servidor aprovisionado antes de que lo hiciera. Un deploy espera a un refresh en curso hasta 40 minutos; después falla y lo nombra. Desde `ops`:

```sh
sudo systemctl --user -M deploy@ list-timers                         # la próxima corrida
sudo systemctl --user -M deploy@ start --no-block f1-refresh.service # un refresh ahora
sudo journalctl _SYSTEMD_USER_UNIT=f1-refresh.service --since -1d    # sus líneas
```

El rebuild de todas las temporadas desde 2023 es el mismo script con una primera temporada, arrancado como una unit propia para que sobreviva a la sesión SSH y sus líneas lleguen a Grafana Cloud:

```sh
sha="$(sudo cat /srv/f1/deployed-sha)"
sudo systemd-run --user -M deploy@ --unit f1-rebuild \
  sh "/srv/f1/releases/$sha/infra/server/refresh-deployed.sh" /srv/f1 2023
sudo journalctl _SYSTEMD_USER_UNIT=f1-rebuild.service --follow
```

Grafana Cloud avisa por correo de un refresh fallido, de ninguno exitoso en 8 días y de una sesión que espera sus datos crudos más allá de `TRANSFORM_WAITING_LIMIT_H` (`infra/grafana/alerting/rules.json`).
