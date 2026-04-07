import type { Metadata } from "next";
import { LegalPage, H2, H3, P, UL } from "@/components/legal-page";

export const metadata: Metadata = {
  title: "Aviso de Privacidad — Voyage",
  description:
    "Aviso de privacidad de Voyage AI conforme a la Ley Federal de Protección de Datos Personales en Posesión de los Particulares (LFPDPPP) de México.",
};

export default function PrivacyPage() {
  return (
    <LegalPage title="Aviso de Privacidad" updatedAt="7 de abril de 2026">
      <P>
        Este Aviso de Privacidad describe cómo <strong>Voyage AI</strong> y las
        agencias de viajes que utilizan nuestra plataforma (en adelante, &ldquo;la
        Agencia&rdquo;) recolectan, usan, almacenan y protegen los datos
        personales de sus clientes, en cumplimiento de la{" "}
        <strong>
          Ley Federal de Protección de Datos Personales en Posesión de los
          Particulares (LFPDPPP)
        </strong>{" "}
        y su Reglamento, vigentes en los Estados Unidos Mexicanos.
      </P>

      <H2>1. Identidad del responsable</H2>
      <P>
        El responsable del tratamiento de tus datos personales es la Agencia
        que opera la cuenta a través de la cual contactas con nosotros. Voyage
        AI actúa como <strong>encargado del tratamiento</strong> en términos
        del artículo 3, fracción IX de la LFPDPPP, prestando la infraestructura
        tecnológica que la Agencia utiliza para atenderte.
      </P>
      <P>
        Si tienes dudas sobre quién es el responsable específico de tus datos,
        revisa los mensajes recibidos por WhatsApp: el nombre comercial que
        aparece corresponde a la Agencia que recolecta tus datos.
      </P>

      <H2>2. Datos personales que recolectamos</H2>
      <P>
        Cuando interactúas con el asistente virtual de la Agencia a través de
        WhatsApp o del chat web, podemos recolectar los siguientes datos:
      </P>
      <UL>
        <li>
          <strong>Datos de identificación:</strong> nombre completo que tú
          mismo proporcionas al solicitar tu cotización.
        </li>
        <li>
          <strong>Datos de contacto:</strong> número telefónico de WhatsApp
          desde el cual nos escribes (recibido automáticamente por Twilio).
        </li>
        <li>
          <strong>Datos del viaje solicitado:</strong> destino, fechas de ida
          y vuelta, número de adultos y niños (incluyendo edades, si las
          proporcionas), ciudad o aeropuerto de salida, categoría y tipo de
          hotel, preferencias adicionales que decidas compartir.
        </li>
        <li>
          <strong>Historial de conversación:</strong> los mensajes que
          intercambias con el asistente, almacenados para dar continuidad a la
          atención y para que un agente humano pueda revisar el contexto de tu
          solicitud cuando sea necesario.
        </li>
      </UL>

      <H3>Datos sensibles</H3>
      <P>
        <strong>NO te pediremos</strong> datos sensibles. Nunca te
        solicitaremos contraseñas, números de tarjeta bancaria, fotografías de
        identificaciones, datos de pasaporte, RFC, información de salud, ni
        cualquier otro dato personal sensible o financiero a través del
        asistente virtual. Si necesitas pagar una reservación, un agente humano
        autorizado te contactará por canales seguros.
      </P>

      <H2>3. Finalidades del tratamiento</H2>
      <P>Tus datos se usan exclusivamente para las siguientes finalidades:</P>
      <H3>Finalidades primarias (necesarias para el servicio)</H3>
      <UL>
        <li>Preparar y entregarte una cotización de viaje personalizada.</li>
        <li>
          Mantener la conversación con el asistente virtual y permitir que un
          agente humano dé seguimiento si lo necesitas.
        </li>
        <li>
          Coordinar la respuesta operativa de la Agencia y notificar a sus
          agentes cuando tu solicitud requiere atención humana.
        </li>
      </UL>
      <H3>Finalidades secundarias (no esenciales)</H3>
      <UL>
        <li>
          Generar métricas agregadas y anónimas sobre el uso del servicio para
          mejorar la calidad del asistente.
        </li>
      </UL>
      <P>
        Si no deseas que tus datos se usen para las finalidades secundarias,
        puedes manifestarlo en cualquier momento contactando a la Agencia
        responsable.
      </P>

      <H2>4. Derechos ARCO</H2>
      <P>
        En todo momento puedes ejercer tus derechos de <strong>Acceso</strong>,{" "}
        <strong>Rectificación</strong>, <strong>Cancelación</strong> u{" "}
        <strong>Oposición</strong> (derechos ARCO) al tratamiento de tus datos
        personales, así como revocar el consentimiento que hayas otorgado.
      </P>
      <P>
        Para ejercer estos derechos, escríbele a la Agencia por el mismo número
        de WhatsApp con un mensaje claro como{" "}
        <em>&ldquo;quiero borrar mis datos&rdquo;</em> o{" "}
        <em>&ldquo;solicitud de eliminación de datos&rdquo;</em>. El asistente
        registrará automáticamente tu solicitud y nuestro equipo la procesará
        en un plazo máximo de 24 horas hábiles.
      </P>

      <H2>5. Transferencias de datos</H2>
      <P>
        Tus datos pueden ser tratados por los siguientes proveedores
        tecnológicos, todos ellos bajo acuerdos de confidencialidad y
        protección de datos:
      </P>
      <UL>
        <li>
          <strong>Twilio Inc.</strong> — Proveedor de la API de WhatsApp
          Business. Recibe el mensaje y el número telefónico para entregarlo a
          nuestra plataforma.
        </li>
        <li>
          <strong>Anthropic PBC</strong> — Proveedor del modelo de lenguaje
          (Claude) que genera las respuestas del asistente virtual. Recibe el
          contenido de la conversación para producir la siguiente respuesta;
          NO almacena los mensajes para entrenamiento.
        </li>
        <li>
          <strong>Railway</strong> y <strong>Vercel</strong> — Proveedores de
          infraestructura de servidores en los que se hospeda el sistema y
          la base de datos.
        </li>
      </UL>
      <P>
        No vendemos ni rentamos tus datos personales a terceros con fines
        publicitarios o comerciales bajo ninguna circunstancia.
      </P>

      <H2>6. Almacenamiento y seguridad</H2>
      <P>
        Tus datos se almacenan en una base de datos PostgreSQL operada en la
        infraestructura de Railway, con cifrado en tránsito (TLS) y respaldos
        automáticos. El acceso a la información está restringido únicamente al
        personal autorizado de la Agencia mediante autenticación con
        contraseña.
      </P>

      <H2>7. Plazo de conservación</H2>
      <P>
        Conservamos tu información durante el tiempo necesario para cumplir las
        finalidades antes descritas y, posteriormente, durante el periodo
        requerido por las disposiciones fiscales y de protección al consumidor
        aplicables en México. Una vez transcurrido ese plazo, los datos son
        eliminados de forma segura, salvo que ejerzas tu derecho de
        cancelación antes.
      </P>

      <H2>8. Cambios al aviso</H2>
      <P>
        Nos reservamos el derecho de actualizar este Aviso de Privacidad. La
        versión vigente se publicará en esta misma página, indicando la fecha
        de última actualización en la parte superior. Te recomendamos
        revisarlo periódicamente.
      </P>

      <H2>9. Contacto</H2>
      <P>
        Para cualquier duda sobre este Aviso o sobre el tratamiento de tus
        datos personales, puedes contactarnos respondiendo al mismo número de
        WhatsApp por el cual recibes nuestra atención, o escribiéndole
        directamente a la Agencia responsable. El equipo te responderá en
        horario laboral (lunes a viernes, 9:00 a 17:00, hora del centro de
        México).
      </P>
    </LegalPage>
  );
}
