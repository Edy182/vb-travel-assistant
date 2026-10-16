import type { Metadata } from "next";
import { LegalPage, H2, P, UL } from "@/components/legal-page";
import { LEGAL, isPending } from "@/lib/legal-config";

export const metadata: Metadata = {
  title: "Aviso de Privacidad",
  description: "Aviso de privacidad de la plataforma para dueños y vendedores de agencias de viajes.",
};

/** A fact that is still unknown is shown highlighted: this page must not be published while any is. */
function F({ value }: { value: string }) {
  return isPending(value) ? (
    <mark className="rounded bg-amber-100 px-1 text-amber-900">{value}</mark>
  ) : (
    <strong>{value}</strong>
  );
}

export default function PrivacyPage() {
  return (
    <LegalPage title="Aviso de Privacidad" updatedAt={LEGAL.updatedAt}>
      <P>
        Este aviso explica cómo tratamos los datos personales de las personas que usan la plataforma{" "}
        <F value={LEGAL.brand} />: los dueños y los vendedores de las agencias de viajes. Los datos de los
        clientes finales de cada agencia (los viajeros) los trata la agencia como responsable, y nosotros
        solo los tratamos por su cuenta para que el servicio funcione; ese caso lo regula el contrato con la
        agencia y el aviso de privacidad que ella da a sus clientes.
      </P>

      <H2>1. Responsable</H2>
      <P>
        El responsable del tratamiento de tus datos es <F value={LEGAL.provider} />, con domicilio en{" "}
        <F value={LEGAL.address} />. Para cualquier asunto de privacidad escribe a{" "}
        <F value={LEGAL.privacyEmail} />.
      </P>

      <H2>2. Datos que tratamos de ti</H2>
      <UL>
        <li>Nombre, correo electrónico y número de WhatsApp.</li>
        <li>Tu rol (dueño o vendedor) y la agencia a la que perteneces.</li>
        <li>Los mensajes que le escribes al asistente por WhatsApp y sus respuestas, y los archivos que le mandas.</li>
        <li>Registros técnicos de uso y de errores.</li>
        <li>La fecha y la versión de los términos que aceptaste.</li>
      </UL>
      <P>No te pedimos datos personales sensibles.</P>

      <H2>3. Para qué los usamos</H2>
      <P>
        Para crear y proteger tu cuenta, para que el asistente entienda tus mensajes y registre lo que
        confirmas, para darte soporte, para la seguridad del servicio y la prevención de abusos, y para cobrar y
        facturar a tu agencia. No usamos tus datos para publicidad.
      </P>

      <H2>4. Quién más puede ver tus datos</H2>
      <UL>
        <li>
          <strong>El dueño de tu agencia</strong> ve en el panel las cotizaciones, ventas, pagos y recordatorios
          que registras, y recibe avisos de los recordatorios que te asigna.
        </li>
        <li>
          <strong>Administradores de la plataforma</strong> pueden abrir tus conversaciones con el asistente
          únicamente para soporte técnico, diagnóstico de fallos y mejora de la calidad del servicio. Cada vez
          que se abre una conversación queda un registro de quién la abrió, cuándo y de qué persona.
        </li>
        <li>
          <strong>Proveedores tecnológicos</strong> que hacen posible el servicio: WhatsApp (Meta) y Twilio para
          los mensajes, Anthropic para el modelo de inteligencia artificial que entiende los mensajes, Google para
          transcribir las notas de voz, y Railway y Vercel para el alojamiento. Varios están fuera de México.
        </li>
        <li>
          <strong>Herramienta de observabilidad</strong> (Langfuse, con servidores en Estados Unidos): para detectar y
          corregir fallas del asistente, durante el piloto guarda por 30 días el texto de las conversaciones de las
          agencias que lo aceptan, con teléfonos, números de cuenta y correos ocultos (los nombres y montos no se
          ocultan). De las demás agencias solo recibe datos técnicos: tiempos, costos y errores, sin el texto. Esta
          herramienta no lleva el registro de quién consulta las conversaciones que se describe arriba. <F value="[PENDIENTE: confirmar con el abogado la redacción y la razón social de Langfuse]" />
        </li>
      </UL>

      <H2>5. Inteligencia artificial</H2>
      <P>
        El contenido que le mandas al asistente se envía a un proveedor de modelos de inteligencia artificial para
        poder entenderlo. El asistente propone y tú confirmas: nada importante se guarda sin tu confirmación. Aun
        así puede equivocarse, así que revisa lo que confirmas.
      </P>

      <H2>6. Tus derechos</H2>
      <P>
        Puedes pedir acceso a tus datos, que los corrijamos, que los cancelemos u oponerte a su uso, y puedes
        revocar tu consentimiento. Escribe a <F value={LEGAL.privacyEmail} />; te respondemos en{" "}
        <F value={LEGAL.arcoDays} />. Si consideras que se vulneraron tus derechos puedes acudir a la Secretaría
        Anticorrupción y Buen Gobierno, autoridad en materia de protección de datos personales.
      </P>

      <H2>7. Menores de edad</H2>
      <P>El servicio no está dirigido a menores de edad.</P>

      <H2>8. Cambios a este aviso</H2>
      <P>
        Publicaremos aquí la versión nueva con su fecha. Si cambia una finalidad del tratamiento, te avisaremos
        antes de que entre en vigor.
      </P>
    </LegalPage>
  );
}
