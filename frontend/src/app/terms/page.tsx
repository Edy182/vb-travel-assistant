import type { Metadata } from "next";
import { LegalPage, H2, P, UL } from "@/components/legal-page";

export const metadata: Metadata = {
  title: "Términos y Condiciones — Voyage",
  description:
    "Términos y condiciones de uso del asistente virtual de Voyage AI para la solicitud de cotizaciones de viaje.",
};

export default function TermsPage() {
  return (
    <LegalPage title="Términos y Condiciones" updatedAt="7 de abril de 2026">
      <P>
        Bienvenido a <strong>Voyage AI</strong>. Estos Términos y Condiciones
        regulan el uso del asistente virtual de cotización de viajes que
        opera la agencia de viajes con la que estás conversando (en adelante,
        &ldquo;la Agencia&rdquo;), apoyada por la plataforma tecnológica de
        Voyage AI.
      </P>
      <P>
        Al iniciar una conversación con el asistente virtual a través de
        WhatsApp o del chat web, aceptas estos términos. Si no estás de
        acuerdo con alguna parte, te pedimos que no utilices el servicio.
      </P>

      <H2>1. Descripción del servicio</H2>
      <P>
        El asistente virtual es un sistema automatizado, asistido por
        inteligencia artificial, cuyo único propósito es <strong>recopilar
        los datos necesarios para preparar una cotización de viaje</strong>.
        La cotización en sí es revisada y completada por agentes humanos de
        la Agencia, quienes consultan precios y disponibilidad reales con sus
        proveedores antes de enviártela.
      </P>
      <P>
        El asistente virtual <strong>no es</strong>:
      </P>
      <UL>
        <li>Un sistema de reservación instantánea.</li>
        <li>Un buscador de precios en tiempo real.</li>
        <li>Un servicio de pago o emisión de boletos.</li>
        <li>Un canal para gestionar reservaciones existentes.</li>
      </UL>
      <P>
        Para reservar, modificar, cancelar o pagar un viaje, un agente humano
        autorizado de la Agencia te contactará por canales seguros una vez que
        recibas y aceptes una cotización.
      </P>

      <H2>2. Uso aceptable</H2>
      <P>Al usar el asistente virtual, te comprometes a:</P>
      <UL>
        <li>
          Proporcionar información verídica al solicitar tu cotización
          (destino, fechas, número de viajeros, etc.).
        </li>
        <li>
          No usar el servicio para enviar contenido ofensivo, ilegal,
          amenazante, discriminatorio o que infrinja derechos de terceros.
        </li>
        <li>
          No intentar acceder, interferir, o manipular los sistemas
          subyacentes (modelos de IA, bases de datos, infraestructura).
        </li>
        <li>
          No utilizar el servicio para fines distintos a la búsqueda
          legítima de un viaje.
        </li>
      </UL>
      <P>
        La Agencia se reserva el derecho de finalizar la atención y bloquear
        a cualquier usuario que incumpla estas reglas.
      </P>

      <H2>3. Limitaciones de la cotización</H2>
      <P>
        Las cotizaciones generadas por el asistente y completadas por los
        agentes humanos están <strong>sujetas a disponibilidad y a cambios
        sin previo aviso</strong>. Los precios pueden variar entre el momento
        en que recibes la cotización y el momento en que decides reservar,
        especialmente en temporada alta o ante fluctuaciones de tipo de
        cambio.
      </P>
      <P>
        La cotización tiene una vigencia aproximada de <strong>48 horas</strong>{" "}
        desde su entrega, salvo que la Agencia indique expresamente otro
        plazo. Después de ese periodo, los precios y la disponibilidad deben
        revalidarse.
      </P>

      <H2>4. Naturaleza del asistente con IA</H2>
      <P>
        El asistente virtual está apoyado por modelos de lenguaje de gran
        escala (LLMs). Aunque hacemos nuestro mejor esfuerzo para que las
        respuestas sean precisas y útiles:
      </P>
      <UL>
        <li>
          El asistente puede ocasionalmente cometer errores al interpretar lo
          que escribes, o malentender una preferencia.
        </li>
        <li>
          El asistente <strong>nunca</strong> da precios, tarifas, ni
          estimados específicos. Cualquier información sobre precios solo
          puede ser proporcionada por un agente humano de la Agencia.
        </li>
        <li>
          Si percibes un error o una respuesta confusa, pídele al asistente
          hablar con un agente humano y un agente real te contactará lo
          antes posible en horario de atención.
        </li>
      </UL>

      <H2>5. Horario de atención humana</H2>
      <P>
        Los agentes humanos de la Agencia atienden de{" "}
        <strong>lunes a viernes, 9:00 a 17:00 (hora del centro de México)</strong>.
        Las solicitudes hechas fuera de este horario son atendidas al
        siguiente día hábil. El asistente virtual está disponible las 24
        horas, todos los días, para iniciar tu solicitud.
      </P>

      <H2>6. Privacidad y datos personales</H2>
      <P>
        El tratamiento de tus datos personales se rige por nuestro{" "}
        <a href="/privacy" className="text-[#ec4899] underline underline-offset-2 hover:text-[#4b45c6]">
          Aviso de Privacidad
        </a>
        , conforme a la Ley Federal de Protección de Datos Personales en
        Posesión de los Particulares (LFPDPPP). Te recomendamos leerlo antes
        de usar el servicio.
      </P>

      <H2>7. Propiedad intelectual</H2>
      <P>
        Todos los derechos sobre la marca, el software, los modelos de IA,
        las interfaces, el contenido textual y los elementos visuales del
        servicio pertenecen a Voyage AI o a sus licenciantes. No se concede
        ningún derecho de uso comercial, reproducción o explotación más allá
        del uso personal del servicio descrito en estos términos.
      </P>

      <H2>8. Limitación de responsabilidad</H2>
      <P>
        Voyage AI, en su rol de proveedor de la plataforma tecnológica, no es
        responsable por:
      </P>
      <UL>
        <li>
          Las decisiones comerciales que tome la Agencia respecto a precios,
          disponibilidad o políticas de cancelación.
        </li>
        <li>
          La calidad, seguridad o cumplimiento de los servicios prestados por
          terceros (hoteles, aerolíneas, transportistas terrestres) que
          aparezcan en la cotización.
        </li>
        <li>
          Demoras o interrupciones causadas por factores externos como
          mantenimiento de WhatsApp, fallas de Twilio, fallas de los modelos
          de IA, o interrupciones de internet.
        </li>
      </UL>
      <P>
        La Agencia es la única responsable frente al cliente por la entrega y
        el cumplimiento del viaje contratado.
      </P>

      <H2>9. Modificaciones a estos términos</H2>
      <P>
        Estos términos pueden ser actualizados en cualquier momento. La
        versión vigente se publicará en esta misma página con la fecha de
        última actualización en la parte superior. El uso continuado del
        servicio después de una modificación implica la aceptación de los
        nuevos términos.
      </P>

      <H2>10. Ley aplicable y jurisdicción</H2>
      <P>
        Estos Términos y Condiciones se rigen por las leyes de los Estados
        Unidos Mexicanos. Cualquier controversia derivada del uso del
        servicio se resolverá ante los tribunales competentes de la Ciudad
        de México, salvo que la legislación mexicana de protección al
        consumidor disponga otra cosa.
      </P>

      <H2>11. Contacto</H2>
      <P>
        Para preguntas sobre estos términos, contacta a la Agencia
        respondiendo por el mismo número de WhatsApp por el cual recibes
        atención. Te responderemos en horario laboral.
      </P>
    </LegalPage>
  );
}
