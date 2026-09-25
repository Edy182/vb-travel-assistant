import { redirect } from "next/navigation";

export default function Home() {
  // La página pública está apagada. Vendía el producto que ya no es —el bot
  // que atiende a los clientes y los scrapers de cotizaciones— y el precio
  // que anunciaba todavía no está decidido. Enseñar una propuesta vieja a
  // quien llega por primera vez es peor que no enseñar nada.
  //
  // El archivo de `/pricing` se queda donde está: cuando se reescriba con la
  // propuesta nueva, esto vuelve a apuntar ahí y ya.
  redirect("/login");
}
