/**
 * Contraseñas sugeridas para quien da de alta a otra persona.
 *
 * Formato: tres palabras comunes y dos números, unidos con guiones, por ejemplo `pino-luna-mesa-47`. Se recuerda y
 * se teclea sin esfuerzo (palabras de todos los días, sin símbolos) y es larga. Las palabras las elige el azar, no
 * quien da el alta: lo que una persona escoge es predecible.
 *
 * Fuerza, con honestidad: con esta lista (248 palabras) son unos 30 bits. Frente a alguien que prueba contraseñas en el inicio de
 * sesión la protege el bloqueo (5 intentos por correo); frente a quien se llevara la base de datos la protege que
 * las contraseñas se guardan con scrypt, que es lento a propósito (años de una sola computadora, no días). No es
 * una contraseña para algo más delicado que un panel de ventas.
 *
 * Sin acentos ni eñes para que se pueda dictar y teclear en cualquier teclado.
 */

export const PALABRAS = [
  "abeja", "abrigo", "aceite", "agua", "aguila", "ajo", "alamo", "alba", "algodon", "almeja", "amigo", "ancla", "anillo", "arbol", "arena", "arroz",
  "atlas", "avena", "avion", "azul", "bahia", "balcon", "balsa", "bambu", "banco", "barco", "barro", "bolsa", "bosque", "botella", "brisa", "burro",
  "caballo", "cabra", "cacao", "cafe", "caja", "calle", "camino", "campo", "canoa", "capa", "carro", "casa", "cedro", "cereza", "cerro", "cesta",
  "chile", "cielo", "cinta", "ciruela", "clavo", "cobre", "cocina", "cohete", "colina", "conejo", "coral", "cuadro", "cuarzo", "cuerda", "dado", "delfin",
  "dorado", "duna", "dulce", "durazno", "elote", "encino", "escala", "espejo", "estrella", "faro", "fresa", "fuego", "fuente", "gaita", "gallo", "ganso",
  "garza", "gato", "girasol", "globo", "granja", "grillo", "guante", "guitarra", "harina", "hielo", "hierba", "higo", "hoja", "hongo", "hotel", "huerta",
  "isla", "jabon", "jardin", "jarra", "jaula", "jilguero", "joya", "juego", "junco", "lago", "lampara", "lancha", "leche", "lengua", "leon", "libro",
  "limon", "llave", "lluvia", "lobo", "luna", "madera", "mango", "mapa", "mar", "mariposa", "marmol", "mesa", "miel", "molino", "monte", "mono",
  "muelle", "naranja", "nido", "nieve", "nogal", "nube", "nuez", "oasis", "ola", "olivo", "orilla", "oro", "oso", "paloma", "pan", "papel",
  "parque", "pasto", "pato", "pavo", "pecera", "pelota", "pera", "perla", "perro", "piano", "piedra", "pino", "pizarra", "plata", "playa", "pluma",
  "pollo", "pozo", "prado", "puente", "puerta", "queso", "rama", "rana", "raton", "regalo", "reloj", "remo", "rio", "roble", "rosa", "rueda",
  "sal", "sandia", "selva", "sendero", "silla", "sol", "sombra", "sopa", "taza", "techo", "tejado", "tierra", "tigre", "tinta", "tomate", "torre",
  "trigo", "trineo", "tulipan", "uva", "valle", "vaso", "vela", "ventana", "verde", "viento", "vino", "violin", "volcan", "yate", "zapato", "zorro",
  "abanico", "alfombra", "almendra", "arcilla", "bandera", "baston", "bufanda", "cactus", "cantera", "castillo", "cebolla", "ciervo",
  "cometa", "cordero", "cuchara", "damasco", "escoba", "farol", "frijol", "galleta", "gorrion", "hamaca", "herrero", "jirafa", "kiosco", "lechuga",
  "maiz", "manta", "melon", "mirador", "moneda", "nevera", "pimienta", "pirata", "quinua", "ratona", "sabana", "tambor", "toalla", "trompeta",
];

/** Un entero de 0 a max-1, parejo (se descartan los valores que sesgarían el resultado). */
function enteroAlAzar(max: number): number {
  const limite = Math.floor(0x100000000 / max) * max;
  const buffer = new Uint32Array(1);
  do {
    crypto.getRandomValues(buffer);
  } while (buffer[0] >= limite);
  return buffer[0] % max;
}

export const NUMERO_DE_PALABRAS = 3;

/** Una contraseña sugerida: tres palabras distintas y dos números. */
export function sugerirContrasena(): string {
  const elegidas: string[] = [];
  while (elegidas.length < NUMERO_DE_PALABRAS) {
    const palabra = PALABRAS[enteroAlAzar(PALABRAS.length)];
    if (!elegidas.includes(palabra)) elegidas.push(palabra);
  }
  return `${elegidas.join("-")}-${10 + enteroAlAzar(90)}`;
}
