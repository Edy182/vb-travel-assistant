/**
 * El país de un destino, para la etiqueta de dos letras que acompaña al destino en las tablas (MX, JP, DO…).
 *
 * Una lista corta de los destinos que una agencia mexicana cotiza todo el tiempo, no un catálogo del mundo: un destino que no
 * está aquí simplemente no lleva etiqueta (nunca se adivina). Se busca sin acentos ni mayúsculas, como palabra completa dentro del
 * texto («Cancún todo incluido» sigue siendo Cancún; «romántico» no es Roma). Las letras, y no la bandera: los emoji de bandera no se dibujan en Windows.
 */

const PAISES: Record<string, string[]> = {
  MX: ["cancun", "playa del carmen", "tulum", "riviera maya", "cozumel", "isla mujeres", "holbox", "bacalar", "los cabos", "cabo san lucas", "san jose del cabo",
    "puerto vallarta", "nuevo vallarta", "mazatlan", "oaxaca", "ciudad de mexico", "cdmx", "merida", "veracruz", "guadalajara", "acapulco", "huatulco", "ixtapa",
    "zihuatanejo", "la paz", "puebla", "san miguel de allende", "chiapas", "campeche", "monterrey", "queretaro", "guanajuato", "taxco", "mexico"],
  DO: ["punta cana", "republica dominicana", "bavaro", "puerto plata", "la romana"],
  US: ["estados unidos", "miami", "orlando", "las vegas", "nueva york", "new york", "los angeles", "california", "san francisco", "houston", "san antonio", "chicago", "disney"],
  JP: ["japon", "tokio", "kioto", "osaka"],
  ES: ["espana", "madrid", "barcelona", "sevilla", "valencia"],
  FR: ["francia", "paris"],
  IT: ["italia", "roma", "venecia", "florencia", "milan"],
  GB: ["reino unido", "londres", "inglaterra", "escocia"],
  DE: ["alemania", "berlin", "munich"],
  GR: ["grecia", "santorini", "atenas", "mykonos"],
  TR: ["turquia", "estambul", "capadocia"],
  EG: ["egipto", "el cairo"],
  AE: ["dubai", "emiratos", "abu dabi"],
  TH: ["tailandia", "bangkok", "phuket"],
  KR: ["corea", "seul"],
  CN: ["china", "pekin", "shanghai"],
  CO: ["colombia", "cartagena", "bogota", "medellin"],
  PE: ["peru", "cusco", "machu picchu", "lima"],
  AR: ["argentina", "buenos aires"],
  BR: ["brasil", "rio de janeiro", "sao paulo"],
  CL: ["chile", "santiago de chile"],
  CU: ["cuba", "la habana", "varadero"],
  CR: ["costa rica"],
  PA: ["panama"],
  JM: ["jamaica"],
  AW: ["aruba"],
  BS: ["bahamas"],
  CA: ["canada", "toronto", "vancouver", "montreal"],
};

const sinAcentos = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

/** El código de país de dos letras de un destino, o null si no se sabe. */
export function paisDe(destino: string | null | undefined): string | null {
  if (!destino) return null;
  const texto = sinAcentos(destino);
  for (const [pais, lugares] of Object.entries(PAISES)) {
    if (lugares.some((l) => new RegExp(`(^|[^a-z])${l}([^a-z]|$)`).test(texto))) return pais;
  }
  return null;
}
