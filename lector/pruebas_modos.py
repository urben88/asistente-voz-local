"""Pruebas de los modos del asistente (spec 22). Sin audio, sin Ollama, sin tocar Handy.

Uso:  python lector/pruebas_modos.py [--exe RUTA\\asistente-modo.exe]
Salida: una linea "OK ..." por comprobacion; codigo 0 si todo pasa, 1 si no.

Todo corre sobre copias en una carpeta temporal del sistema: la configuracion real de
Handy, estado.json y el portapapeles del usuario no se tocan. Con ``--exe`` se prueba
ademas que el lanzador real recibe intacto un argumento con saltos de linea, comillas,
%, &, ^ y acentos.
"""

import copy
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

DIR = Path(__file__).resolve().parent
REPO = DIR.parent
sys.path.insert(0, str(DIR))
sys.path.append(str(REPO / "panel"))

import estado  # noqa: E402
import control  # noqa: E402
import modos  # noqa: E402
import modo_asistente as ma  # noqa: E402

fallos = []


def comprobar(nombre, condicion, detalle=""):
    if condicion:
        print(f"OK   {nombre}")
    else:
        print(f"FALLO {nombre}" + (f" -> {detalle}" if detalle else ""))
        fallos.append(nombre)


def escribir_json(ruta, datos):
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    Path(ruta).write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")


def leer_json(ruta):
    return json.loads(Path(ruta).read_text(encoding="utf-8"))


def handy_repo():
    return leer_json(REPO / "config" / "handy-settings.json")


# --- 1. Catalogo (S2) ---

def pruebas_catalogo(tmp):
    cat = modos.cargar_catalogo(REPO)
    ids = [m["id"] for m in cat]
    comprobar("catalogo del repo: Libre primero y Explicar codigo", ids[:2] == ["libre", "explicar-codigo"], ids)
    libre, explicar = cat[0], cat[1]
    comprobar("Libre es salida pegar y sin prompt", libre["salida"] == "pegar" and not libre["prompt"])
    comprobar("Explicar codigo: entrada portapapeles, salida voz, prompt .md",
              (explicar["entrada"], explicar["salida"], explicar["prompt"])
              == ("portapapeles", "voz", "prompts/explicar-codigo.md"))
    comprobar("el prompt del repo tiene {codigo} y {pregunta}",
              all(m in modos.leer_prompt(explicar, REPO) for m in ("{codigo}", "{pregunta}")))

    vacio = Path(tmp) / "sin-catalogo"
    vacio.mkdir()
    # Sin catalogo propio se usa el del repo (raiz_datos); lo que no existe en ninguna parte es solo Libre
    comprobar("catalogo ausente en la base: se usa el del repo, Libre sigue primero",
              [m["id"] for m in modos.cargar_catalogo(vacio)][:2] == ["libre", "explicar-codigo"])
    sin_repo = modos.DIR
    modos.DIR = Path(tmp) / "no-hay-repo" / "lector"
    try:
        comprobar("sin modos.json en ninguna parte queda solo Libre",
                  [m["id"] for m in modos.cargar_catalogo(vacio)] == ["libre"])
    finally:
        modos.DIR = sin_repo

    roto = Path(tmp) / "roto"
    (roto / "config").mkdir(parents=True)
    (roto / "config" / "modos.json").write_text("{esto no es json", encoding="utf-8")
    comprobar("modos.json corrupto: solo Libre y no lanza", [m["id"] for m in modos.cargar_catalogo(roto)] == ["libre"])

    # Anadir un modo es solo una entrada y su .md (sin tocar codigo); las entradas malas se saltan
    ampliado = Path(tmp) / "ampliado"
    (ampliado / "prompts").mkdir(parents=True)
    (ampliado / "prompts" / "resumir.md").write_text("Resume: {pregunta}", encoding="utf-8")
    escribir_json(ampliado / "config" / "modos.json", {"modos": [
        {"id": "resumir", "nombre": "Resumir", "entrada": "ninguna", "salida": "voz", "prompt": "prompts/resumir.md"},
        {"id": "Mal Id", "nombre": "x", "entrada": "ninguna", "salida": "voz", "prompt": "prompts/resumir.md"},
        {"id": "sin-prompt", "nombre": "x", "entrada": "ninguna", "salida": "voz"},
        {"id": "prompt-falta", "nombre": "x", "entrada": "ninguna", "salida": "voz", "prompt": "prompts/no.md"},
        {"id": "salida-rara", "nombre": "x", "entrada": "ninguna", "salida": "email", "prompt": "prompts/resumir.md"},
        {"id": "entrada-rara", "nombre": "x", "entrada": "camara", "salida": "voz", "prompt": "prompts/resumir.md"},
        {"id": "sin-nombre", "nombre": "  ", "entrada": "ninguna", "salida": "voz", "prompt": "prompts/resumir.md"},
        {"id": "resumir", "nombre": "Repetido", "entrada": "ninguna", "salida": "voz", "prompt": "prompts/resumir.md"},
        {"id": "libre", "nombre": "Otro libre", "entrada": "ninguna", "salida": "pegar"},
        "no soy un objeto",
    ]})
    cat = modos.cargar_catalogo(ampliado)
    comprobar("un modo nuevo se anade solo con datos y las 9 entradas malas se ignoran",
              [m["id"] for m in cat] == ["libre", "resumir"], [m["id"] for m in cat])
    comprobar("Libre del catalogo no se puede redefinir", cat[0]["nombre"] == "Libre")
    comprobar("modo_por_id / es_modo_voz",
              modos.es_modo_voz(modos.modo_por_id(cat, "resumir")) and not modos.es_modo_voz(modos.modo_por_id(cat, "libre"))
              and modos.modo_por_id(cat, "nada") is None)


# --- 2. Prompt (S3) ---

def pruebas_prompt():
    plantilla = modos.leer_prompt(modos.modo_por_id(modos.cargar_catalogo(REPO), "explicar-codigo"), REPO)
    codigo = 'def f(x):\n    return {"a": {x}} # {pregunta} {codigo}\n'
    p = modos.construir_prompt(plantilla, codigo, "no entiendo el return")
    comprobar("el prompt lleva el codigo completo (llaves incluidas)", codigo.strip() in p)
    comprobar("el prompt lleva la duda dictada", "no entiendo el return" in p)
    comprobar("el codigo con '{pregunta}' dentro no se vuelve a sustituir", p.count("no entiendo el return") == 1)
    comprobar("el prompt pide espanol, breve y apto para voz",
              all(t in p.lower() for t in ("español", "breve", "voz alta")))
    largo = modos.construir_prompt("{codigo}|{pregunta}", "x" * 20000, "q", maximo=100)
    comprobar("codigo enorme: se recorta y se dice", len(largo) < 200 and "recortado" in largo, len(largo))
    comprobar("plantilla sin marcadores no rompe", modos.construir_prompt("hola", "a", "b") == "hola")


# --- 3. Transformacion pura de los ajustes de Handy (S4, S5) ---

def pruebas_transformacion():
    original = handy_repo()["settings"]
    copia = copy.deepcopy(original)
    lanzador = Path("C:/x/asistente-modo.exe")
    previo = modos.aplicar_voz(copia, lanzador)
    comprobar("entrar en voz: pega con script externo", copia["paste_method"] == "external_script")
    comprobar("entrar en voz: ruta al lanzador", copia["external_script_path"] == str(lanzador))
    comprobar("entrar en voz: no toca el portapapeles despues", copia["clipboard_handling"] == "dont_modify")
    comprobar("entrar en voz: prompt de limpieza", copia["post_process_selected_prompt_id"] == "default_improve_transcriptions")
    otros = {k for k in original if original.get(k) != copia.get(k)}
    comprobar("solo cambian las 4 claves previstas", otros <= set(modos.CLAVES_HANDY), sorted(otros))
    comprobar("el previo guardado son los valores de antes",
              previo == {"paste_method": "ctrl_v", "external_script_path": None,
                         "clipboard_handling": "copy_to_clipboard",
                         "post_process_selected_prompt_id": original["post_process_selected_prompt_id"]}, previo)
    comprobar("handy_coincide con el modo de voz, no con Libre",
              modos.handy_coincide(copia, modos.modo_por_id(modos.cargar_catalogo(REPO), "explicar-codigo"), lanzador)
              and not modos.handy_coincide(copia, modos.LIBRE, lanzador))
    modos.restaurar(copia, previo)
    comprobar("volver a Libre: ajustes IGUALES a los originales (ida y vuelta)", copia == original)
    comprobar("Libre original no apunta al lanzador", modos.handy_coincide(original, modos.LIBRE, lanzador))

    # Claves ausentes (no null) se borran al restaurar
    sin = copy.deepcopy(original)
    sin.pop("external_script_path")
    sin.pop("clipboard_handling")
    p2 = modos.aplicar_voz(sin, lanzador)
    modos.restaurar(sin, p2)
    comprobar("restaurar borra las claves que no existian", "external_script_path" not in sin
              and "clipboard_handling" not in sin and sin == {k: v for k, v in original.items()
                                                              if k not in ("external_script_path", "clipboard_handling")})

    # Sin el prompt de limpieza no se cambia nada
    sin_prompt = copy.deepcopy(original)
    sin_prompt["post_process_prompts"] = [p for p in sin_prompt["post_process_prompts"]
                                          if p["id"] != "default_improve_transcriptions"]
    antes = copy.deepcopy(sin_prompt)
    try:
        modos.aplicar_voz(sin_prompt, lanzador)
        lanzo = False
    except ValueError:
        lanzo = True
    comprobar("sin prompt de limpieza: ValueError y ajustes intactos", lanzo and sin_prompt == antes)


# --- 4. cambiar_modo sobre una copia de Handy (S1, S5, invariantes) ---

class Entorno:
    """BASE temporal + settings_store.json temporal + lanzador de mentira."""

    def __init__(self, tmp, nombre):
        self.base = Path(tmp) / nombre
        self.handy = self.base / "handy" / "settings_store.json"
        self.base.mkdir(parents=True)
        escribir_json(self.handy, handy_repo())
        self.lanzador = modos.ruta_lanzador(self.base)
        self.lanzador.parent.mkdir(parents=True)
        self.lanzador.write_bytes(b"MZ")
        estado.usar_base(self.base)
        estado.ruta_handy_settings = lambda: self.handy
        control.SIMULAR = True  # parar/arrancar Handy simulados: nunca se cierra el Handy real

    def ajustes(self):
        return leer_json(self.handy)["settings"]


def pruebas_cambiar_modo(tmp):
    e = Entorno(tmp, "cambio")
    original = e.ajustes()
    comprobar("estado inicial: Handy coincide con Libre", control.comprobar_modo().ok)

    r = control.cambiar_modo("explicar-codigo")
    a = e.ajustes()
    comprobar("cambiar a Explicar codigo: ok", r.ok, r.mensaje)
    comprobar("Handy queda en script externo + lanzador + dont_modify + limpieza",
              a["paste_method"] == "external_script" and a["external_script_path"] == str(e.lanzador)
              and a["clipboard_handling"] == "dont_modify"
              and a["post_process_selected_prompt_id"] == "default_improve_transcriptions")
    est = estado.leer_estado()
    comprobar("estado.json guarda el modo y lo de antes",
              est.get("modo_asistente") == "explicar-codigo"
              and est.get("handy_previo", {}).get("paste_method") == "ctrl_v"
              and est["handy_previo"]["external_script_path"] is None, est)
    comprobar("estado.json conserva 'lector' al guardar el modo", "lector" in est)
    estado.guardar_estado(lector=True)
    comprobar("guardar_estado (interruptor del lector) no borra el modo",
              estado.leer_estado().get("modo_asistente") == "explicar-codigo"
              and "handy_previo" in estado.leer_estado())
    comprobar("el panel ve el modo activo y Handy coincide",
              control.modo_activo()["id"] == "explicar-codigo" and control.comprobar_modo().ok)

    r = control.cambiar_modo("explicar-codigo")
    comprobar("repetir el mismo modo no toca nada", r.ok and "ya activo" in r.mensaje, r.mensaje)

    r = control.cambiar_modo("libre")
    comprobar("volver a Libre: ok", r.ok, r.mensaje)
    comprobar("tras Libre, los ajustes de Handy son IGUALES a los de antes", e.ajustes() == original)
    est = estado.leer_estado()
    comprobar("tras Libre se borra lo guardado", est.get("modo_asistente") == "libre" and "handy_previo" not in est, est)
    comprobar("tras Libre, Handy coincide", control.comprobar_modo().ok)

    # Fallos: Handy se queda como estaba y el mensaje lo dice
    e = Entorno(tmp, "fallo-lanzador")
    original = e.ajustes()
    e.lanzador.unlink()
    r = control.cambiar_modo("explicar-codigo")
    comprobar("sin lanzador: falla, lo dice y Handy intacto",
              not r.ok and "lanzador" in r.mensaje.lower() and e.ajustes() == original, r.mensaje)
    comprobar("sin lanzador: no queda modo ni previo guardado",
              estado.leer_estado().get("modo_asistente") in (None, "libre") and "handy_previo" not in estado.leer_estado())

    e = Entorno(tmp, "fallo-prompt")
    datos = leer_json(e.handy)
    datos["settings"]["post_process_prompts"] = [p for p in datos["settings"]["post_process_prompts"]
                                                 if p["id"] != "default_improve_transcriptions"]
    escribir_json(e.handy, datos)
    original = e.ajustes()
    r = control.cambiar_modo("explicar-codigo")
    comprobar("sin prompt de limpieza en Handy: falla y Handy intacto", not r.ok and e.ajustes() == original, r.mensaje)

    e = Entorno(tmp, "fallo-sin-handy")
    e.handy.unlink()
    r = control.cambiar_modo("explicar-codigo")
    comprobar("sin settings_store.json: falla con mensaje", not r.ok and "Handy" in r.mensaje, r.mensaje)

    r = control.cambiar_modo("no-existe")
    comprobar("modo desconocido: falla", not r.ok)

    # Falla el guardado del estado DESPUES de cambiar Handy: se deshace
    e = Entorno(tmp, "fallo-estado")
    original = e.ajustes()
    guardar = estado.guardar_claves

    def guardar_roto(**cambios):
        if modos.CLAVE_MODO in cambios and cambios[modos.CLAVE_MODO] == "explicar-codigo":
            return False
        return guardar(**cambios)

    estado.guardar_claves = guardar_roto
    try:
        r = control.cambiar_modo("explicar-codigo")
    finally:
        estado.guardar_claves = guardar
    comprobar("si falla guardar el modo, Handy vuelve a como estaba", not r.ok and e.ajustes() == original, r.mensaje)

    # Handy reescrito sin el modo guardado: se detecta
    e = Entorno(tmp, "desajuste")
    control.cambiar_modo("explicar-codigo")
    escribir_json(e.handy, handy_repo())  # Handy "restablecido"
    c = control.comprobar_modo()
    comprobar("Handy restablecido con modo de voz guardado: lo avisa", not c.ok and "Explicar" in c.mensaje, c.mensaje)
    r = control.cambiar_modo("explicar-codigo")
    comprobar("volver a elegir el modo lo repara", r.ok and control.comprobar_modo().ok, r.mensaje)

    # Dos modos de voz: pasar de uno a otro NO pisa lo guardado de Libre
    e = Entorno(tmp, "dos-voz")
    (e.base / "config").mkdir(parents=True, exist_ok=True)
    (e.base / "prompts").mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "prompts" / "explicar-codigo.md", e.base / "prompts" / "explicar-codigo.md")
    (e.base / "prompts" / "otro.md").write_text("{pregunta}", encoding="utf-8")
    escribir_json(e.base / "config" / "modos.json", {"modos": [
        {"id": "explicar-codigo", "nombre": "Explicar código", "entrada": "portapapeles", "salida": "voz",
         "prompt": "prompts/explicar-codigo.md"},
        {"id": "otro", "nombre": "Otro", "entrada": "ninguna", "salida": "voz", "prompt": "prompts/otro.md"}]})
    original = e.ajustes()
    control.cambiar_modo("explicar-codigo")
    r = control.cambiar_modo("otro")
    comprobar("de un modo de voz a otro: ok", r.ok and estado.leer_estado()["modo_asistente"] == "otro", r.mensaje)
    comprobar("y lo guardado de Libre sigue siendo lo original",
              estado.leer_estado()["handy_previo"]["paste_method"] == "ctrl_v")
    control.cambiar_modo("libre")
    comprobar("tras voz->voz->Libre, Handy es identico al original", e.ajustes() == original)


# --- 5. Fichero de peticion (S4) ---

def pruebas_peticion(tmp):
    base = Path(tmp) / "peticion"
    comprobar("sin fichero no hay peticion", modos.tomar_peticion(base) is None)
    ok = modos.escribir_peticion("Hola mundo. Segunda frase con ñ.", "leer", base)
    comprobar("escribir_peticion devuelve True", ok)
    comprobar("no queda .tmp (escritura atomica)", not list(base.glob("*.tmp")))
    p = modos.tomar_peticion(base)
    comprobar("se lee tal cual", p == {"tipo": "leer", "texto": "Hola mundo. Segunda frase con ñ."}, p)
    comprobar("al leerla se borra (no se lee dos veces)", modos.tomar_peticion(base) is None and not modos.ruta_peticion(base).exists())
    modos.escribir_peticion("Ojo", "aviso", base)
    comprobar("tipo aviso", modos.tomar_peticion(base) == {"tipo": "aviso", "texto": "Ojo"})
    modos.ruta_peticion(base).write_text("{no json", encoding="utf-8")
    comprobar("peticion corrupta: se ignora y se borra", modos.tomar_peticion(base) is None and not modos.ruta_peticion(base).exists())
    escribir_json(modos.ruta_peticion(base), {"tipo": "leer", "texto": "viejo", "creada": time.time() - 3600})
    comprobar("peticion vieja (lector que no estaba): se descarta", modos.tomar_peticion(base) is None)
    escribir_json(modos.ruta_peticion(base), {"tipo": "borrar", "texto": "x", "creada": time.time()})
    comprobar("tipo desconocido: se descarta", modos.tomar_peticion(base) is None)
    modos.escribir_peticion("   ", "leer", base)
    comprobar("texto vacio: se descarta", modos.tomar_peticion(base) is None)


# --- 6. Flujo del script con dependencias falsas (S3, S4, S6) ---

class Falsos:
    def __init__(self, tmp, nombre, modo="explicar-codigo", portapapeles="def f(): pass", vivo=True,
                 respuesta="Esta funcion no hace nada.", error=None, copia_ok=True):
        self.base = Path(tmp) / nombre
        self.base.mkdir(parents=True)
        estado.usar_base(self.base)
        estado.guardar_claves(**{modos.CLAVE_MODO: modo})
        self.portapapeles = portapapeles
        self.vivo = vivo
        self.respuesta = respuesta
        self.error = error
        self.copia_ok = copia_ok
        self.avisos = []
        self.prompts = []
        self.escritos = []

    def leer(self):
        return self.portapapeles

    def escribir(self, texto):
        self.escritos.append(texto)
        if self.copia_ok:
            self.portapapeles = texto
        return self.copia_ok

    def preguntar(self, modelo, prompt):
        self.prompts.append((modelo, prompt))
        if self.error:
            raise ma.ErrorModo(self.error)
        return self.respuesta

    def avisar(self, texto, base=None):
        self.avisos.append(texto)

    def procesar(self, duda):
        return ma.procesar(duda, self.base, leer_cb=self.leer, escribir_cb=self.escribir,
                           preguntar=self.preguntar, modelo=lambda: "gemma-falso", avisar_cb=self.avisar,
                           lector_vivo=lambda: self.vivo)


def pruebas_flujo(tmp):
    f = Falsos(tmp, "feliz")
    r = f.procesar("no entiendo el return")
    comprobar("flujo feliz: ok", r.ok, r.mensaje)
    comprobar("el prompt enviado lleva codigo + duda y usa el modelo de Handy",
              f.prompts and "def f(): pass" in f.prompts[0][1] and "no entiendo el return" in f.prompts[0][1]
              and f.prompts[0][0] == "gemma-falso")
    comprobar("la respuesta queda en el portapapeles", f.portapapeles == "Esta funcion no hace nada.")
    p = modos.tomar_peticion(f.base)
    comprobar("y se pide al lector que la lea (camino normal)", p == {"tipo": "leer", "texto": "Esta funcion no hace nada."}, p)
    comprobar("sin avisos cuando todo va bien", f.avisos == [])

    # Segunda duda sin copiar nada nuevo: el portapapeles ya es la respuesta -> se reutiliza el codigo
    f.respuesta = "Segunda explicacion."
    f.procesar("¿y el pass?")
    comprobar("segunda duda: se usa el codigo anterior, no la respuesta",
              "def f(): pass" in f.prompts[1][1] and "Esta funcion no hace nada." not in f.prompts[1][1])
    f.portapapeles = "otro codigo nuevo()"
    f.procesar("¿qué es esto?")
    comprobar("si copia codigo nuevo, se usa el nuevo", "otro codigo nuevo()" in f.prompts[2][1]
              and "def f(): pass" not in f.prompts[2][1])

    f = Falsos(tmp, "vacio", portapapeles="   \n")
    r = f.procesar("no entiendo")
    comprobar("portapapeles vacio: aviso 'Copia primero el código'", not r.ok and f.avisos == ["Copia primero el código"], f.avisos)
    comprobar("portapapeles vacio: no se llama a Ollama ni se escribe nada", not f.prompts and not f.escritos)

    f = Falsos(tmp, "ollama-caido", error="Ollama no responde: ¿está abierto?")
    r = f.procesar("no entiendo")
    comprobar("Ollama caido: aviso con el motivo", not r.ok and f.avisos == ["Ollama no responde: ¿está abierto?"], f.avisos)
    comprobar("Ollama caido: el portapapeles no se toca y el lector no recibe nada",
              f.portapapeles == "def f(): pass" and modos.tomar_peticion(f.base) is None)

    f = Falsos(tmp, "lector-apagado", vivo=False)
    r = f.procesar("no entiendo")
    comprobar("lector apagado: la respuesta queda en el portapapeles", f.portapapeles == "Esta funcion no hace nada.")
    comprobar("lector apagado: aviso exacto", f.avisos == ["Lector apagado: la respuesta está en el portapapeles"], f.avisos)
    comprobar("lector apagado: no se escribe peticion que nadie leeria", modos.tomar_peticion(f.base) is None)

    f = Falsos(tmp, "sin-duda")
    r = f.procesar("   ")
    comprobar("duda vacia: aviso y sin llamar a Ollama", not r.ok and f.avisos == ["No he oído la duda"] and not f.prompts)

    f = Falsos(tmp, "libre", modo="libre")
    r = f.procesar("hola que tal")
    comprobar("Handy apunta al script pero el modo es Libre: el dictado no se pierde",
              f.portapapeles == "hola que tal" and not f.prompts and len(f.avisos) == 1)

    f = Falsos(tmp, "sin-copia", copia_ok=False)
    r = f.procesar("no entiendo")
    comprobar("si no se puede copiar, igual se avisa al lector", r.ok and modos.tomar_peticion(f.base) is not None)

    # Mensajes de Ollama reales (servidor falso en local)
    class Manejador(http.server.BaseHTTPRequestHandler):
        modo = "ok"
        recibido = {}

        def do_POST(self):
            cuerpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            Manejador.recibido = {"ruta": self.path, "cuerpo": cuerpo}
            if Manejador.modo == "404":
                self.send_response(404)
                self.end_headers()
                return
            if Manejador.modo == "vacio":
                salida = {"message": {"role": "assistant", "content": "  "}}
            else:
                salida = {"message": {"role": "assistant", "content": "<think>pienso</think>\nRespuesta ñ."}}
            datos = json.dumps(salida).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Length", str(len(datos)))
            self.end_headers()
            self.wfile.write(datos)

        def log_message(self, *a):
            pass

    servidor = http.server.HTTPServer(("127.0.0.1", 0), Manejador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{servidor.server_address[1]}"
    try:
        r = ma.preguntar_ollama("m1", "PROMPT", url=url, timeout=5)
        comprobar("Ollama: devuelve el contenido sin <think>", r == "Respuesta ñ.", r)
        comprobar("Ollama: /api/chat, modelo y prompt, sin streaming",
                  Manejador.recibido["ruta"] == "/api/chat" and Manejador.recibido["cuerpo"]["model"] == "m1"
                  and Manejador.recibido["cuerpo"]["messages"][0]["content"] == "PROMPT"
                  and Manejador.recibido["cuerpo"]["stream"] is False)
        for modo, esperado in (("404", "no tiene el modelo m1"), ("vacio", "no ha contestado")):
            Manejador.modo = modo
            try:
                ma.preguntar_ollama("m1", "P", url=url, timeout=5)
                msg = ""
            except ma.ErrorModo as e:
                msg = str(e)
            comprobar(f"Ollama ({modo}): mensaje claro", esperado in msg, msg)
    finally:
        servidor.shutdown()
        servidor.server_close()
    try:
        ma.preguntar_ollama("m1", "P", url=url, timeout=10)  # el servidor ya no esta (Windows tarda ~2 s en rechazar)
        msg = ""
    except ma.ErrorModo as e:
        msg = str(e)
    comprobar("Ollama apagado: 'Ollama no responde'", "Ollama no responde" in msg, msg)

    ajustes = handy_repo()
    base = Path(tmp) / "modelo"
    escribir_json(base / "h.json", ajustes)
    estado.ruta_handy_settings = lambda: base / "h.json"
    comprobar("el modelo sale de los ajustes de Handy", ma.modelo_ollama() == "gemma4:e4b", ma.modelo_ollama())


# --- 7. Lector: lee la peticion por su camino normal (S4) ---

def pruebas_lector(tmp):
    try:
        import lector
    except ImportError as e:
        print(f"SALTA lector (faltan dependencias de audio: {e})")
        return
    base = Path(tmp) / "lector"
    base.mkdir()
    lector.VIVO = base / "lector-vivo.json"
    lec = lector.Lector(dict(lector.CONFIG_DEFECTO))
    lec.parar = __import__("threading").Event()
    llamadas = []
    lec.alternar = lambda texto=None, forzar=False: llamadas.append(texto)
    lec._aviso_visible = lambda texto="": llamadas.append(("aviso", texto))
    lector.avisar = lambda: None

    lec.atender_peticion()
    comprobar("sin peticion no hace nada", llamadas == [])
    modos.escribir_peticion("Dice esto en voz alta.", "leer", base)
    lec.atender_peticion()
    comprobar("peticion de lectura -> mismo camino que el atajo (alternar con el texto)",
              llamadas == ["Dice esto en voz alta."], llamadas)
    llamadas.clear()
    modos.escribir_peticion("Copia primero el código", "aviso", base)
    lec.atender_peticion()
    comprobar("peticion de aviso -> pildora con el mensaje", llamadas == [("aviso", "Copia primero el código")], llamadas)
    lec.atender_peticion()
    comprobar("la peticion no se atiende dos veces", len(llamadas) == 1)

    # Llega mientras carga la voz: se lee ESE texto al terminar (no el portapapeles ni la seleccion)
    lec2 = lector.Lector(dict(lector.CONFIG_DEFECTO))
    lec2._cargando = True
    lec2.alternar("Texto que llego cargando.")
    comprobar("peticion durante la carga: queda pendiente con su texto",
              lec2._leer_cuando_listo and lec2._texto_pendiente == "Texto que llego cargando.")
    lec2 = lector.Lector(dict(lector.CONFIG_DEFECTO))
    lec2._cargando = True
    lec2.alternar()
    comprobar("el atajo durante la carga sigue leyendo el portapapeles (sin texto pendiente)",
              lec2._leer_cuando_listo and lec2._texto_pendiente is None)
    comprobar("seleccion.py sigue encontrando leer/escribir_portapapeles en lector",
              callable(getattr(lector, "leer_portapapeles", None)) and callable(getattr(lector, "escribir_portapapeles", None)))


# --- 8. Lanzador real (opcional): argumento intacto (S4) ---

TEXTO_DIFICIL = (
    "Línea 1: \"comillas\" y 'simples'\r\n"
    "línea 2 con %PATH% & ^ | > < !x\n"
    "\tcódigo: print(\"¿qué hace %d?\" % n) \\ \"fin\\\"\n"
    "Ejemplo con ñ, é, ü, 日本語 y emoji 😀 \\\\"
)


def prueba_exe(exe, tmp):
    import subprocess
    exe = Path(exe).resolve()
    volcado = Path(tmp) / "volcado.json"
    trabajador = Path(str(volcado) + ".trabajador")
    entorno = {**os.environ, "ASISTENTE_MODO_VOLCAR": str(volcado), "ASISTENTE_VOZ_BASE": str(tmp)}
    t0 = time.time()
    r = subprocess.run([str(exe), TEXTO_DIFICIL], env=entorno, timeout=60)
    dur = time.time() - t0
    comprobar(f"lanzador .exe: termina con codigo 0 y al instante ({dur:.2f} s)", r.returncode == 0 and dur < 5)
    for _ in range(100):
        if trabajador.exists():
            break
        time.sleep(0.1)
    for etiqueta, ruta in (("el .exe", volcado), ("el trabajador suelto", trabajador)):
        try:
            argv = leer_json(ruta)["argv"]
        except (OSError, ValueError, KeyError):
            argv = None
        comprobar(f"argumento intacto en {etiqueta} (saltos de linea, comillas, %, &, ^, acentos, emoji)",
                  argv == [TEXTO_DIFICIL], repr(argv))


def main():
    exe = None
    if "--exe" in sys.argv:
        exe = sys.argv[sys.argv.index("--exe") + 1]
    tmp = tempfile.mkdtemp(prefix="pruebas-modos-")
    try:
        pruebas_catalogo(tmp)
        pruebas_prompt()
        pruebas_transformacion()
        pruebas_cambiar_modo(tmp)
        pruebas_peticion(tmp)
        pruebas_flujo(tmp)
        pruebas_lector(tmp)
        comprobar("ruta del lanzador: .exe en Windows, sin extension en Linux",
                  modos.ruta_lanzador(tmp).name == ("asistente-modo.exe" if sys.platform == "win32" else "asistente-modo"))
        if exe:
            prueba_exe(exe, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{len(fallos)} fallo(s)")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
