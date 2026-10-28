import type { Metadata } from "next";
import { LegalPage, H2, P, UL } from "@/components/legal-page";

export const metadata: Metadata = {
  title: "Términos y Condiciones — Voyage",
  description:
    "Términos y condiciones de uso de Voyage, el CRM para agencias de viajes que se maneja desde WhatsApp y un panel web.",
};

export default function TermsPage() {
  return (
    <LegalPage title="Términos y Condiciones" updatedAt="25 de octubre de 2026">
      <P>
        Estos términos regulan el uso de <strong>Voyage</strong>, un CRM para agencias de
        viajes que se maneja desde WhatsApp y desde un panel web (en adelante, &ldquo;el
        servicio&rdquo;). Al usar el servicio, la agencia y las personas de su equipo aceptan
        estos términos.
      </P>

      <H2>1. Qué es el servicio</H2>
      <P>
        Voyage permite al equipo de una agencia de viajes registrar cotizaciones y ventas,
        llevar pagos, abonos y comisiones, guardar documentos de cada venta, crear
        recordatorios, mantener un directorio de proveedores y consultar sus propios datos
        con preguntas en español. Un asistente con inteligencia artificial recibe los mensajes
        del equipo por WhatsApp y los lleva al registro.
      </P>
      <P>
        El asistente conversa <strong>solo con las personas del equipo</strong> que la agencia
        autoriza. Voyage no se comunica por cuenta propia con los clientes de la agencia.
      </P>

      <H2>2. Quién puede usarlo y de qué es responsable</H2>
      <P>La agencia es responsable de:</P>
      <UL>
        <li>Dar de alta y de baja a las personas de su equipo, y de los permisos que les da.</li>
        <li>
          Los datos de sus clientes que registra, y de contar con el aviso de privacidad y la
          base legal para tratarlos. Voyage los trata por cuenta de la agencia, como se
          explica en el{" "}
          <a href="/privacy" className="underline underline-offset-2">
            Aviso de Privacidad
          </a>
          .
        </li>
        <li>Revisar la información registrada antes de usarla con sus clientes o proveedores.</li>
      </UL>

      <H2>3. Lo que Voyage no es</H2>
      <UL>
        <li>No cotiza ni fija precios: registra las cotizaciones que el mayorista o el proveedor entrega.</li>
        <li>No reserva, no emite boletos y no procesa ni cobra pagos: los pagos y abonos se registran, no se cobran.</li>
        <li>No da asesoría legal, fiscal ni financiera.</li>
        <li>No sustituye el criterio ni la responsabilidad de la agencia frente a sus clientes.</li>
      </UL>

      <H2>4. El asistente con inteligencia artificial</H2>
      <P>
        El asistente usa modelos de lenguaje. Puede equivocarse al interpretar un mensaje, un
        documento o una nota de voz. Por eso, antes de guardar o cambiar un registro, muestra
        lo que entendió y pide confirmación. Las cifras que da en sus respuestas salen de lo
        que la agencia tiene registrado en Voyage; si el registro está incompleto, la
        respuesta también lo estará.
      </P>
      <P>
        El asistente atiende asuntos de la gestión de la agencia. Para otros temas, redirige
        al equipo.
      </P>

      <H2>5. Uso aceptable</H2>
      <P>Las agencias y su equipo se comprometen a:</P>
      <UL>
        <li>Usar Voyage solo para gestionar su agencia, con información verídica.</li>
        <li>No compartir su acceso con personas no autorizadas.</li>
        <li>
          No intentar acceder a datos de otras agencias, ni manipular o extraer las
          instrucciones y los sistemas de Voyage.
        </li>
        <li>No enviar contenido ilegal, ofensivo o que infrinja derechos de terceros.</li>
        <li>
          Cumplir las políticas de WhatsApp y de los demás proveedores que hacen posible el
          servicio.
        </li>
      </UL>
      <P>
        Voyage puede suspender el acceso de una persona o de una agencia que incumpla estas
        reglas o ponga en riesgo la seguridad del servicio.
      </P>

      <H2>6. Condiciones comerciales</H2>
      <P>
        El precio, el periodo de prueba y la forma de pago se acuerdan por escrito con cada
        agencia. Estos términos no los modifican.
      </P>

      <H2>7. Datos y privacidad</H2>
      <P>
        Los datos que la agencia registra son de la agencia. Voyage los usa solo para prestar
        el servicio, no los vende y no los usa para entrenar modelos de inteligencia
        artificial. La agencia puede pedir que se eliminen sus datos al terminar el servicio.
        El detalle está en el{" "}
        <a href="/privacy" className="underline underline-offset-2">
          Aviso de Privacidad
        </a>
        .
      </P>

      <H2>8. Disponibilidad</H2>
      <P>
        Hacemos lo posible por mantener el servicio disponible, pero no garantizamos que no se
        interrumpa. Depende de terceros, como WhatsApp, Twilio, los proveedores de
        inteligencia artificial y de infraestructura, y puede haber mantenimiento o fallas.
        Cuando algo falla, avisamos al equipo de la agencia por el medio que tengamos.
      </P>

      <H2>9. Propiedad intelectual</H2>
      <P>
        La marca, el software, las interfaces y el contenido del servicio pertenecen a Voyage
        o a sus licenciantes. La agencia recibe un derecho de uso limitado, mientras tenga el
        servicio contratado, y no puede copiar ni revender el software.
      </P>

      <H2>10. Limitación de responsabilidad</H2>
      <P>Voyage no es responsable de:</P>
      <UL>
        <li>
          Las decisiones comerciales de la agencia, como precios, disponibilidad y políticas de
          cancelación.
        </li>
        <li>
          Los servicios de terceros (hoteles, aerolíneas, mayoristas y transportistas) que
          aparezcan en los registros.
        </li>
        <li>
          Las interrupciones o errores causados por factores externos, como WhatsApp, Twilio, los
          modelos de inteligencia artificial o internet.
        </li>
        <li>Los errores en los datos que la agencia o su equipo registren.</li>
      </UL>
      <P>
        La agencia es la única responsable frente a sus clientes por el viaje contratado.
      </P>

      <H2>11. Cambios a estos términos</H2>
      <P>
        Podemos actualizar estos términos. Publicaremos la versión vigente en esta página con
        su fecha y, si el cambio afecta de forma importante a las agencias, se lo avisaremos
        por el medio de contacto que tengamos antes de que aplique.
      </P>

      <H2>12. Ley aplicable y jurisdicción</H2>
      <P>
        Estos términos se rigen por las leyes de los Estados Unidos Mexicanos. Las
        controversias se resolverán ante los tribunales competentes de la Ciudad de México,
        salvo que la ley disponga otra cosa.
      </P>

      <H2>13. Contacto</H2>
      <P>
        Escríbenos por WhatsApp al{" "}
        <a
          href="https://wa.me/525518542255"
          target="_blank"
          rel="noopener noreferrer"
          className="underline underline-offset-2"
        >
          +52 55 1854 2255
        </a>
        {" "}o al correo{" "}
        <a href="mailto:contacto@usevoyage.pro" className="underline underline-offset-2">
          contacto@usevoyage.pro
        </a>
        . Respondemos en horario laboral.
      </P>
    </LegalPage>
  );
}
