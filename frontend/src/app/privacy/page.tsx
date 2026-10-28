import type { Metadata } from "next";
import { LegalPage, H2, H3, P, UL } from "@/components/legal-page";

export const metadata: Metadata = {
  title: "Aviso de Privacidad — Voyage",
  description:
    "Aviso de privacidad de Voyage, el CRM para agencias de viajes que se maneja desde WhatsApp y un panel web, conforme a la ley mexicana de protección de datos personales en posesión de los particulares.",
};

export default function PrivacyPage() {
  return (
    <LegalPage title="Aviso de Privacidad" updatedAt="25 de octubre de 2026">
      <P>
        <strong>Voyage</strong> es un CRM para agencias de viajes: el equipo de la agencia
        registra cotizaciones, ventas, pagos, comisiones y recordatorios, y consulta sus
        propios datos por WhatsApp o en un panel web. Este aviso explica qué datos se
        tratan, para qué y con quién, conforme a la ley mexicana de protección de datos
        personales en posesión de los particulares.
      </P>
      <P>
        <strong>Voyage no se comunica con los clientes de la agencia.</strong> El asistente
        de Voyage conversa solo con las personas del equipo de la agencia que tienen
        acceso.
      </P>

      <H2>1. Quién es el responsable</H2>
      <UL>
        <li>
          <strong>De los datos de los clientes de la agencia</strong> (viajeros, titulares de
          cotizaciones y ventas), el responsable es <strong>la agencia</strong> que los
          registra. Voyage los trata por cuenta de la agencia, como <strong>encargado</strong>
          , y solo para prestarle el servicio.
        </li>
        <li>
          <strong>De los datos de las personas del equipo de la agencia</strong> (cuenta,
          teléfono, permisos y uso del servicio), el responsable es Voyage:{" "}
          <strong>[POR COMPLETAR: nombre o razón social del responsable y domicilio]</strong>.
        </li>
      </UL>
      <P>
        Si eres cliente de una agencia y quieres saber quién trató tus datos, pregúntaselo a
        la agencia que te atendió.
      </P>

      <H2>2. Qué datos se tratan</H2>
      <H3>Del equipo de la agencia</H3>
      <UL>
        <li>Nombre, número de WhatsApp, correo de acceso al panel y permisos de cada persona.</li>
        <li>
          Los mensajes que cada persona envía al asistente: texto, notas de voz (se
          transcriben y el audio no se conserva), documentos e imágenes.
        </li>
        <li>
          Registros técnicos de uso y seguridad: fechas de acceso, intentos fallidos de
          inicio de sesión y consumo del servicio.
        </li>
      </UL>
      <H3>De los clientes de la agencia, que la agencia o su equipo registran</H3>
      <UL>
        <li>Nombre y, si la agencia lo registra, datos de contacto.</li>
        <li>
          Datos del viaje: destino, fechas, viajeros, proveedor, precio, comisión, pagos,
          abonos y fechas límite.
        </li>
        <li>
          Documentos que el equipo guarda en una venta: cotizaciones, itinerarios, vouchers y
          enlaces.
        </li>
        <li>Notas y recordatorios que el equipo escribe sobre una venta o un cliente.</li>
      </UL>
      <P>
        Voyage no pide ni necesita contraseñas, datos bancarios completos, copias de
        identificaciones ni datos de salud. Pedimos a las agencias no subirlos; si un
        documento los contiene, la agencia es responsable de haberlo subido.
      </P>

      <H2>3. Para qué se usan</H2>
      <H3>Finalidades necesarias para el servicio</H3>
      <UL>
        <li>Registrar y consultar cotizaciones, ventas, pagos, comisiones y proveedores.</li>
        <li>Crear recordatorios y avisos al equipo de la agencia.</li>
        <li>
          Responder a las preguntas del equipo sobre los datos de su propia agencia, con el
          apoyo de modelos de inteligencia artificial.
        </li>
        <li>Mantener la seguridad del servicio, evitar abusos y atender fallas.</li>
      </UL>
      <H3>Finalidades no necesarias</H3>
      <UL>
        <li>
          Medir el uso y los costos del servicio con cifras agregadas, para mejorarlo. Puedes
          oponerte escribiéndonos.
        </li>
      </UL>
      <P>
        Voyage no usa el contenido de las agencias para entrenar modelos de inteligencia
        artificial, y no vende ni renta datos personales.
      </P>

      <H2>4. Con quién se comparten los datos</H2>
      <P>
        Para prestar el servicio usamos proveedores que procesan datos por cuenta de Voyage.
        Varios están en Estados Unidos, así que los datos pueden tratarse fuera de México.
      </P>
      <UL>
        <li>
          <strong>Twilio y WhatsApp (Meta)</strong>: transportan los mensajes de WhatsApp y
          reciben el número de teléfono de quien escribe.
        </li>
        <li>
          <strong>Anthropic</strong>: modelos de lenguaje que interpretan los mensajes y
          redactan las respuestas.
        </li>
        <li>
          <strong>Google</strong>: transcribe las notas de voz que envía el equipo.
        </li>
        <li>
          <strong>Railway</strong>: servidores, base de datos, sitio web y panel (región de Estados Unidos).
        </li>
        <li>
          <strong>Cloudflare</strong>: administra el dominio usevoyage.pro, reenvía el correo de contacto
          y guarda respaldos cifrados de la base de datos y de los documentos.
        </li>
        <li>
          <strong>Langfuse</strong>: observabilidad técnica del servicio (Estados Unidos).
          Recibe datos técnicos; el texto de las conversaciones solo se envía de las agencias
          que lo autorizaron por escrito, con teléfonos, correos y números largos
          enmascarados.
        </li>
      </UL>
      <P>
        WhatsApp es una marca de Meta. Voyage es independiente y no está afiliado ni
        respaldado por Meta.
      </P>
      <P>
        Fuera de estos proveedores, solo compartimos datos si una autoridad competente lo
        exige conforme a la ley.
      </P>

      <H2>5. Seguridad</H2>
      <UL>
        <li>Conexiones cifradas (TLS) entre el panel, los proveedores y la base de datos.</li>
        <li>Acceso al panel con inicio de sesión y límite de intentos fallidos.</li>
        <li>
          Cada persona del equipo ve solo lo que sus permisos permiten, y los datos de cada
          agencia están separados de los de las demás.
        </li>
        <li>Respaldos diarios cifrados y guardados fuera del servidor principal.</li>
        <li>
          Los mensajes de WhatsApp que llegan a Voyage se verifican con la firma del
          proveedor antes de procesarse.
        </li>
      </UL>
      <P>
        Ningún sistema es infalible. Si ocurre una vulneración que afecte de forma
        significativa tus derechos, te lo informaremos por el medio de contacto que
        tengamos.
      </P>

      <H2>6. Cuánto tiempo se conservan</H2>
      <P>
        Los datos se conservan mientras la agencia use Voyage. Al terminar el servicio, la
        agencia puede pedir que se eliminen sus datos; los respaldos cifrados se borran al
        cumplirse su ciclo de rotación, que es de <strong>30 días</strong>.
        Podemos conservar lo que la ley exija, por el tiempo que la ley exija.
      </P>

      <H2>7. Tus derechos</H2>
      <P>
        Puedes <strong>acceder</strong>, <strong>rectificar</strong>,{" "}
        <strong>cancelar</strong> u <strong>oponerte</strong> al tratamiento de tus datos
        personales (derechos ARCO), y revocar tu consentimiento.
      </P>
      <UL>
        <li>
          <strong>Si eres cliente de una agencia</strong>, haz la solicitud a la agencia, que es
          la responsable de tus datos. Voyage le ayuda a atenderla.
        </li>
        <li>
          <strong>Si eres parte del equipo de una agencia</strong>, o no sabes a quién dirigirte,
          escríbenos por el medio de la sección 9 y responderemos dentro de los plazos que
          marca la ley.
        </li>
      </UL>

      <H2>8. Cambios a este aviso</H2>
      <P>
        Si cambiamos este aviso, publicaremos la versión vigente en esta página con su fecha
        de actualización. Si el cambio afecta de forma importante cómo tratamos tus datos, lo
        avisaremos a las agencias por el medio de contacto que tengamos.
      </P>

      <H2>9. Contacto</H2>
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
        <a href="mailto:privacidad@usevoyage.pro" className="underline underline-offset-2">
          privacidad@usevoyage.pro
        </a>
        . Respondemos en
        horario laboral.
      </P>
    </LegalPage>
  );
}
