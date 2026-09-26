# Prueba de LangGraph: solicitud 7 (guardar un archivo en una operación)

Solo la librería (`langgraph` 1.2.12 + guardado SQLite). Sin LangChain, sin LangSmith, sin nube.
Los nodos son funciones normales; el modelo (Haiku) se llama con el SDK de Anthropic.

    python -m venv .venv && .venv/Scripts/pip install langgraph langgraph-checkpoint-sqlite anthropic python-dotenv
    .venv/Scripts/python prueba.py

## Resultado (26-sep-2026)
9 de 9 comprobaciones pasaron a la primera: nombre en el mensaje, pregunta y respuesta corta ("Duarte"),
dos coincidencias, archivo repetido, nombre de archivo como mensaje, y pregunta/reanudación en procesos
distintos. Costo del modelo: unas 8 llamadas a Haiku, menos de un centavo de dólar.

## Qué NO cubre
Postgres (se usó SQLite), operaciones y documentos reales (base falsa en memoria), leer el PDF, ligas,
varios borradores a la vez, mensajes simultáneos, el reloj de avisos.
