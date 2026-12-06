"""EnVivo · fase 4 · construcción del grafo.

Hay que implementar la carga del grafo a partir de los ficheros NDJSON de
`datos/`, con el modelo que hayáis diseñado. Las firmas **no deben cambiarse**:
son el contrato de corrección.

**Requisito central: la carga debe ser idempotente.** Ejecutarla dos veces tiene
que dejar el grafo igual que ejecutarla una, de modo que un script que falle a
mitad se pueda relanzar sin duplicar nada.
"""

import json
from pathlib import Path

from neo4j import Driver

from conftest import driver

COLECCIONES = ["recinto", "artista", "evento", "asistente", "asistencia"]


def lee_ndjson(directorio: Path, nombre: str) -> list[dict]:
    """Lee un fichero NDJSON: un documento JSON por línea."""
    ruta = Path(directorio) / f"{nombre}.json"
    return [
        json.loads(linea)
        for linea in ruta.read_text(encoding="utf-8").splitlines()
        if linea.strip()
    ]

RESTRICCIONES = [
    "CREATE CONSTRAINT recinto_nombre IF NOT EXISTS FOR (r:Recinto) REQUIRE r.nombre IS UNIQUE",
    "CREATE CONSTRAINT artista_nombre IF NOT EXISTS FOR (a:Artista) REQUIRE a.nombre IS UNIQUE",
    "CREATE CONSTRAINT evento_id IF NOT EXISTS FOR (e:Evento) REQUIRE e.id_evento IS UNIQUE",
    "CREATE CONSTRAINT asistente_email IF NOT EXISTS FOR (p:Asistente) REQUIRE p.email IS UNIQUE",
    "CREATE CONSTRAINT genero_nombre IF NOT EXISTS FOR (g:Genero) REQUIRE g.nombre IS UNIQUE",
]

def crea_restricciones(driver: Driver) -> None:
    """Crea las restricciones de unicidad del modelo.

    Todo nodo del grafo tiene que tener una etiqueta con restricción de
    unicidad sobre su clave.
    """
    with driver.session() as s:
        for consulta in RESTRICCIONES:
            s.run(consulta).consume()

CARGA_RECINTOS = """
UNWIND $filas AS f
MERGE (r:Recinto {nombre: f.nombre})
SET r.direccion = f.direccion,
    r.ciudad    = f.ciudad,
    r.aforo     = f.aforo,
    r.servicios = f.servicios
"""

CARGA_ARTISTAS = """
UNWIND $filas AS f
MERGE (a:Artista {nombre: f.nombre})
SET a.pais = f.pais, a.anio_inicio = f.anio_inicio
WITH a, f
UNWIND f.generos AS nombre_genero
MERGE (g:Genero {nombre: nombre_genero})
MERGE (a)-[:PERTENECE_A]->(g)
"""

CARGA_EVENTOS = """
UNWIND $filas AS f
MERGE (e:Evento {id_evento: f.id_evento})
SET e.titulo = f.titulo,
    e.fecha = datetime(f.fecha),
    e.entradas_vendidas = f.entradas_vendidas,
    e.estado = f.estado
WITH e, f
MATCH (r:Recinto {nombre: f.recinto})
MERGE (e)-[:EN_RECINTO]->(r)
WITH e, f
UNWIND f.artistas AS nombre_artista
MATCH (a:Artista {nombre: nombre_artista})
MERGE (a)-[:ACTUA_EN]->(e)
"""

CARGA_ASISTENTES = """
UNWIND $filas AS f
MERGE (p:Asistente {email: f.email})
SET p.nombre = f.nombre,
    p.fecha_alta = datetime(f.fecha_alta),
    p.direccion = f.direccion
WITH p, f
UNWIND f.preferencias AS nombre_genero
MERGE (g:Genero {nombre: nombre_genero})
MERGE (p)-[:PREFIERE]->(g)
"""

CARGA_ASISTENCIAS = """
UNWIND $filas AS f
MATCH (p:Asistente {email: f.email})
MATCH (e:Evento {id_evento: f.id_evento})
MERGE (p)-[a:ASISTE]->(e)
SET a.valoracion = f.valoracion
"""

def carga_grafo(driver: Driver, directorio: str | Path = "datos") -> dict[str, int]:
    """Construye el grafo completo y devuelve cuántas filas ha procesado.

    El valor de retorno es un diccionario `{"recinto": 6, "artista": 12, ...}`
    con una entrada por colección.

    Las fechas vienen en Extended JSON (`{"$date": "..."}`) y se almacenan
    como tipo temporal, no como texto.
    """
    crea_restricciones(driver)

    docs = {c: lee_ndjson(directorio, c) for c in COLECCIONES}

    eventos = [{**d, "fecha": d["fecha"]["$date"]} for d in docs["evento"]]
    asistentes = [{**d, "fecha_alta": d["fecha_alta"]["$date"]} for d in docs["asistente"]]

    pasos = [
        (CARGA_RECINTOS, docs["recinto"]),
        (CARGA_ARTISTAS, docs["artista"]),
        (CARGA_EVENTOS, eventos),
        (CARGA_ASISTENTES, asistentes),
        (CARGA_ASISTENCIAS, docs["asistencia"]),
    ]

    with driver.session() as s:
        for consulta, filas in pasos:
            s.run(consulta, filas=filas).consume()

    return {c: len(docs[c]) for c in COLECCIONES}


def vacia_grafo(driver: Driver) -> None:
    """Borra todos los nodos y relaciones del grafo."""
    with driver.session() as s:
        s.run("MATCH (n) DETACH DELETE n").consume()
