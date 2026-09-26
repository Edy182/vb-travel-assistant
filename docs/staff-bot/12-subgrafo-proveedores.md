# Subgrafo: proveedores (borrador, 26-sep-2026)

Solicitud 11 (agregar, cambiar y borrar proveedores y sus personas de contacto). Diagrama y tablas: artefacto
"Subgrafo proveedores". Las decisiones marcadas como propuesta las resolvió Claude por delegación de Edgar;
se pueden revertir.

## Estructura
- **Agregar:** `interpretar_proveedor` (modelo), `validar_contactos`, `buscar_parecidos`, `guardar_proveedor` o
  `guardar_contacto`.
- **Cambiar:** `verificar_permiso`, `identificar_proveedor`, `interpretar_proveedor`, `validar_contactos`,
  `aplicar_cambio`.
- **Borrar:** `verificar_permiso`, `identificar_proveedor`, `revisar_uso`, `confirmar_antes_de_escribir`, `borrar`.
- Un solo nodo de modelo. La carga inicial (regla 7) se hace una sola vez, fuera del chat y del grafo.

## Decisiones (propuesta)
1. **Consultar el directorio no está aquí:** se enruta al subgrafo de consultar, que ya tiene la herramienta de
   solo lectura `consultar_proveedor`. `entender` debe clasificar así; anotado en el §14 del documento 05.
   Cuando una venta (documento 06) no encuentra el proveedor, ofrece agregarlo y entra por el camino de agregar.
2. **Duplicados por similitud, con la extensión `pg_trgm` de PostgreSQL** (fuente oficial: el operador de
   similitud y sus umbrales, por defecto 0.3). Se compara el nombre normalizado (sin mayúsculas ni acentos)
   dentro de la franquicia. El umbral se ajusta con nombres reales del directorio inicial; el 0.3 por defecto
   no está probado con nuestros datos. Uno igual → "ya existe", ofrece añadir el contacto; uno parecido →
   pregunta si es el mismo (regla 1).
3. **Clave única por nombre normalizado y franquicia** en la base: dos mensajes iguales no crean dos proveedores.
4. **Teléfonos en formato internacional (E.164), con México como región por defecto**, normalizados con la
   biblioteca `phonenumbers` (versión en Python de la de Google). Apoyo: guías de terceros; la biblioteca es
   de uso corriente pero no verifiqué su documentación oficial. El correo solo se revisa por forma; no se
   confirma que exista.
5. **Borrar es marcar como borrado, no quitar de la base**, y las ventas guardan el nombre del proveedor y de su
   contacto al momento de registrarse (regla 5). Un borrado marcado se saca del directorio y de las búsquedas.
   Apoyo: guías de terceros sobre borrado lógico, que también advierten que exige filtrar en cada consulta y
   acumula datos; con este volumen es aceptable. No se purga nada por ahora.
6. **Permiso antes de preguntar:** cambiar y borrar se comprueban primero. Quien no es dueño de la franquicia
   recibe un aviso corto y la oferta de avisar al dueño; no se le hacen preguntas para nada (regla 6).
7. **Renombrar no reescribe las ventas ya registradas** (proveedor de esas ventas sigue con su nombre de ese
   momento, igual que al borrar). Pregunta abierta si un error de captura del nombre debe corregirse en las
   ventas también; propuesta: se corrige solo desde el panel, no por WhatsApp.
8. **Confirmar solo al borrar**, con botones y diciendo cuántas ventas lo mencionan. Agregar no confirma, salvo el
   aviso de parecido.

## Reglas de la solicitud 11 que aplica
1 nombre único, con aviso si existe uno igual o parecido; 2 cada contacto lleva nombre y teléfono o correo;
3 un proveedor puede quedar sin contactos; 4 se consulta por proveedor o por persona y con varios se pregunta
cuál; 5 borrar pide confirmación con botones y las ventas conservan los nombres; 6 todos consultan y agregan,
solo el dueño cambia y borra; 7 la carga inicial es una sola vez, fuera del chat; 8 al registrar una venta el
proveedor sale del directorio y, si no existe, el bot ofrece agregarlo.

## De dónde sale cada decisión
Documentación oficial: `pg_trgm` de PostgreSQL. Guías de terceros: formato E.164 y borrado lógico. Criterio
propio: enrutar la consulta a consultar, no reescribir ventas al renombrar, y qué se confirma.

**No verificado:** que el umbral 0.3 de `pg_trgm` sirva con nombres reales de proveedores (hay que probarlo con
la carga inicial); la documentación oficial de `phonenumbers`.
