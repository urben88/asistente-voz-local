# Spec 21 — Listo para GitHub: instalar en 1 clic en Windows y Linux

Estado: aprobada (petición del usuario 2026-10-28), pendiente de implementar.

## Petición (literal)

> «quiero que lo dejes preparado para subir a github con el redmi fácil con el instalador para que
> solo tengas que darle a instalar si quieres para linux mac bueno en este caso linux y windows lo
> que haya hecho para que pueda descargar el instalador y poder instalar esta herramienta con lo que
> te comento»

## Requisitos

- **R1 — Linux igual que Windows (spec 20).** `Instalar.sh` / `scripts/install.sh` preguntan
  Recomendado (por defecto) o Calidad, con `--modelos recomendado|calidad` para no preguntar, y
  con la opción recomendada instalan lo mismo que Windows: Whisper turbo q8_0 (sha256),
  `asistente-gemma4-e2b` con el Modelfile de `config/` y `OLLAMA_KEEP_ALIVE=-1` (servicio
  systemd de Ollama o entorno del usuario, según cómo esté instalado).
- **R2 — README fácil.** Arriba: qué es (3 líneas), descarga (ZIP de GitHub o `git clone`) y
  «doble clic en `Instalar.cmd`» / «`./Instalar.sh`». Luego: los cuatro atajos, el panel, las dos
  opciones de modelos con descarga y VRAM, requisitos (GPU NVIDIA recomendada, espacio en disco).
  El detalle técnico, al final o en `docs/`. Nada que solo valga para esta máquina.
- **R3 — Repo limpio.** No se suben logs, `.wav`, `.atl/` ni rutas personales en la config.

## Fuera de alcance

macOS. Publicar (push, release): lo decide el usuario.
