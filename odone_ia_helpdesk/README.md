# Odone IA Helpdesk

Diagnóstico automático de tickets de nómina con IA (Claude Opus 4.8) ejecutado
en un servidor dedicado.

## Arquitectura

```
Ticket (helpdesk.ticket)
   │  Botón "🤖 Resolver con IA"  (grupo: Usuario diagnóstico IA)
   ▼
POST http://<ia_runner_host>:<puerto>/api/v1/jobs   (X-API-Key)
   │  payload: id, asunto, descripción, adjuntos b64,
   │           ssh_connection y versión Odoo del cliente
   ▼
Runner (148.113.207.234, /home/ubuntu/ticket-runner/runner.py, systemd: ticket-runner)
   1. git worktree del repo de la versión (rama T<id_ticket>)
   2. claude -p (modelo claude-opus-4-8) con la skill de nómina adaptada
      - análisis desde hr_payroll_co
      - validación SOLO LECTURA vía SSH del cliente (si está configurada)
      - escribe result.html con el informe
   3. Si hubo cambios de código: commit + push rama T<id> + PR con gh
   ▼
Cron "Helpdesk IA: consultar diagnósticos pendientes" (cada 2 min)
   → GET /api/v1/jobs/<job_id> → escribe resultado HTML en el ticket,
     publica en el chatter (con link al PR si existe) y notifica al solicitante
```

## Estados del diagnóstico en el ticket

- **Sin diagnóstico**: botón visible (solo grupo Usuario diagnóstico IA).
- **Esperando diagnóstico**: el botón se oculta y no se permite reenviar; se
  muestra un aviso y un botón para refrescar el estado manualmente.
- **Diagnóstico recibido**: resultado en la pestaña "Diagnóstico IA" (HTML).
  Si hubo fix de código se muestra la rama y el enlace al Pull Request.
  Los administradores pueden reenviar el ticket a la IA.
- **Error**: se muestra el detalle y el botón vuelve a estar disponible.

## Configuración

1. **Compañía** (pestaña "Servidor IA", solo grupo Administrador diagnóstico IA):
   host, puerto, API key del runner y credenciales SSH referenciales.
2. **Cliente** (ficha del contacto, pestaña "Diagnóstico IA"): campo
   **SSH conexión** (`usuario@host`) para la validación solo lectura contra su
   base, y **Versión Odoo (IA)** que decide el repo/rama base (15.0–19.0).
3. **Grupos**: asignar "Usuario diagnóstico IA" y/o "Administrador diagnóstico
   IA" en Ajustes → Usuarios.

## Servidor runner (148.113.207.234)

- Código: `/home/ubuntu/ticket-runner/` (`runner.py`, `prompt_template.md`,
  `config.env`, jobs en `jobs/`, repos base en `repos/`).
- Servicio: `sudo systemctl status ticket-runner` (puerto 8100).
- `config.env`: `RUNNER_API_KEY` (la misma de la compañía), `CLAUDE_MODEL`,
  y opcionales `ANTHROPIC_API_KEY`/`CLAUDE_CODE_OAUTH_TOKEN` (autenticación de
  Claude si el usuario ubuntu no tiene sesión iniciada) y `GH_TOKEN` (crear PRs
  con gh; sin él, se hace push de la rama y se retorna la URL de compare).
- Repos por versión según `/home/ubuntu/tickets/base_repo.txt`.
