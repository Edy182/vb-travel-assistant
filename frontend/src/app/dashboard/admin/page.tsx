"use client";

import { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { getTenants, createTenant, updateTenant } from "@/lib/api";
import Link from "next/link";
import { Plus, X, Building2, Pencil, Monitor as MonitorIcon, AlertTriangle } from "lucide-react";
import { cn } from "@/lib/utils";
import { PageTransition } from "@/components/page-transition";
import { AnimatedGradient } from "@/components/animated-gradient";
import { TenantRowSkeleton } from "@/components/shimmer-skeleton";
import { HotelDoRefreshButton } from "@/components/hoteldo-refresh-button";

interface Tenant {
  id: number;
  slug: string;
  name: string;
  email: string;
  is_admin: boolean;
  active: boolean;
  auto_scrape_enabled?: boolean;
  bot_clientes_activo?: boolean;
  twilio_phone?: string;
  notify_numbers?: string;
  created_at: string;
}

const ease = [0.23, 1, 0.32, 1] as const;

type EditForm = {
  name: string;
  slug: string;
  email: string;
  password: string;
  twilio_account_sid: string;
  twilio_auth_token: string;
  twilio_phone: string;
  notify_numbers: string;
  // Boolean — sent on every save (unlike the strings, which are only
  // sent when filled in). Pre-populated from the current tenant value
  // when openEdit runs.
  auto_scrape_enabled: boolean;
  bot_clientes_activo: boolean;
};

const emptyForm: EditForm = { name: "", slug: "", email: "", password: "", twilio_account_sid: "", twilio_auth_token: "", twilio_phone: "", notify_numbers: "", auto_scrape_enabled: false, bot_clientes_activo: false };

export default function AdminPage() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  // Las inactivas no se borran —tienen ventas colgando— pero tampoco tienen
  // por qué estar en la lista todos los días. Entre ellas está la agencia
  // de pruebas, que existe para que la suite de evaluación no siembre
  // ventas falsas en una franquicia de verdad.
  const [verInactivas, setVerInactivas] = useState(false);
  const [loading, setLoading] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState<EditForm>(emptyForm);
  const [saving, setSaving] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editForm, setEditForm] = useState<EditForm>(emptyForm);
  const [editSaving, setEditSaving] = useState(false);

  async function load() {
    try { setTenants(await getTenants()); } catch (e) { console.error(e); }
    finally { setLoading(false); }
  }

  useEffect(() => { load(); }, []);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      await createTenant(form);
      setShowForm(false);
      setForm(emptyForm);
      load();
    } catch (err) { console.error(err); }
    finally { setSaving(false); }
  }

  function openEdit(t: Tenant) {
    setEditingId(t.id);
    setEditForm({
      name: t.name || "",
      slug: t.slug || "",
      email: t.email || "",
      password: "",
      twilio_account_sid: "",
      twilio_auth_token: "",
      twilio_phone: t.twilio_phone || "",
      notify_numbers: t.notify_numbers || "",
      auto_scrape_enabled: !!t.auto_scrape_enabled,
      bot_clientes_activo: !!t.bot_clientes_activo,
    });
  }

  function closeEdit() {
    setEditingId(null);
    setEditForm(emptyForm);
  }

  async function handleEdit(e: React.FormEvent) {
    e.preventDefault();
    if (editingId == null) return;
    setEditSaving(true);
    try {
      // Only send string fields the user actually filled in (so we don't
      // blank out Twilio creds or password just because the form was
      // empty). Boolean fields are always sent — they're checkboxes
      // with no "empty" state, so the explicit value is the intent.
      const payload: Record<string, unknown> = {
        auto_scrape_enabled: editForm.auto_scrape_enabled,
        bot_clientes_activo: editForm.bot_clientes_activo,
      };
      (Object.keys(editForm) as (keyof EditForm)[]).forEach((k) => {
        if (k === "auto_scrape_enabled") return; // already handled above
        if (k === "bot_clientes_activo") return; // idem
        const v = editForm[k];
        if (typeof v === "string" && v !== "") payload[k] = v;
      });
      await updateTenant(editingId, payload);
      closeEdit();
      load();
    } catch (err) { console.error(err); }
    finally { setEditSaving(false); }
  }

  return (
    <PageTransition><div className="min-h-screen">
      <AnimatedGradient variant="purple" intensity="soft" />

      <div
        className="sticky top-14 z-30 border-b border-[#eee] bg-white px-4 py-5 md:top-0 md:px-8 md:py-6"
      >
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">Administración</h1>
            <p className="mt-0.5 text-[14px] text-[#888]">Franquicias y operación</p>
          </div>
          <motion.button
            onClick={() => setShowForm(!showForm)}
            className="flex h-9 items-center gap-2 rounded-lg bg-[#0a0a0a] px-4 text-[14px] font-medium text-white"
            whileHover={{ scale: 1.02 }}
            whileTap={{ scale: 0.98 }}
            style={{ boxShadow: "0 1px 3px rgba(0,0,0,0.12)" }}
          >
            {showForm ? <X className="h-4 w-4" /> : <Plus className="h-4 w-4" />}
            {showForm ? "Cancelar" : "Agregar"}
          </motion.button>
        </div>

        {/* Las otras dos herramientas de operar el SaaS. Viven aquí y no en
            el menú del franquiciatario: no son suyas. */}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Link
            href="/dashboard/monitor"
            className="flex h-8 items-center gap-1.5 rounded-lg border border-black/[0.08] bg-white px-3 text-[13px] text-[#555] transition-colors hover:bg-[#f7f7f7]"
          >
            <MonitorIcon className="h-3.5 w-3.5" strokeWidth={1.5} /> Monitor
          </Link>
          <Link
            href="/dashboard/errors"
            className="flex h-8 items-center gap-1.5 rounded-lg border border-black/[0.08] bg-white px-3 text-[13px] text-[#555] transition-colors hover:bg-[#f7f7f7]"
          >
            <AlertTriangle className="h-3.5 w-3.5" strokeWidth={1.5} /> Errores
          </Link>
          <label className="ml-auto flex cursor-pointer items-center gap-2 text-[13px] text-[#888]">
            <input
              type="checkbox"
              checked={verInactivas}
              onChange={(e) => setVerInactivas(e.target.checked)}
              className="h-3.5 w-3.5 cursor-pointer rounded border-black/20 text-[#635bff] focus:ring-2 focus:ring-[#635bff]/30"
            />
            Ver inactivas
          </label>
        </div>
      </div>

      <div className="p-4 space-y-6 md:p-8">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-end">
          <HotelDoRefreshButton />
        </div>

        {/* Add form */}
        <AnimatePresence>
          {showForm && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ ease }}
            >
              <form
                onSubmit={handleCreate}
                className="rounded-lg border border-[#635bff]/20 bg-white p-6"
                style={{ boxShadow: "0 4px 16px rgba(99,91,255,0.06)" }}
              >
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  {[
                    { key: "name", label: "Nombre", placeholder: "Viajes Bumeran CDMX" },
                    { key: "slug", label: "Slug", placeholder: "bumeran-cdmx" },
                    { key: "email", label: "Email", placeholder: "agente@email.com" },
                    { key: "password", label: "Contraseña", placeholder: "••••••••", type: "password" },
                    { key: "twilio_phone", label: "WhatsApp número", placeholder: "whatsapp:+1..." },
                    { key: "notify_numbers", label: "Notificar a", placeholder: "whatsapp:+52..." },
                  ].map((field) => (
                    <div key={field.key}>
                      <label className="mb-1.5 block text-[13px] font-medium text-[#444]">{field.label}</label>
                      <input
                        type={field.type || "text"}
                        placeholder={field.placeholder}
                        value={form[field.key as keyof typeof form] as string}
                        onChange={(e) => setForm({ ...form, [field.key]: e.target.value })}
                        className="h-10 w-full rounded-lg border border-black/[0.1] bg-white px-3 text-[14px] text-[#0a0a0a] placeholder-[#bbb] outline-none transition-all duration-200 focus:border-[#635bff]/40 focus:ring-2 focus:ring-[#635bff]/10"
                        required={["name", "slug", "email", "password"].includes(field.key)}
                      />
                    </div>
                  ))}
                </div>
                <motion.button
                  type="submit"
                  disabled={saving}
                  className="mt-5 h-10 rounded-lg bg-[#635bff] px-6 text-[14px] font-semibold text-white disabled:opacity-50"
                  whileHover={{ scale: 1.02 }}
                  whileTap={{ scale: 0.98 }}
                  style={{ boxShadow: "0 1px 3px rgba(99,91,255,0.3)" }}
                >
                  {saving ? "Creando..." : "Crear franquicia"}
                </motion.button>
              </form>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Loading */}
        {loading && (
          <div role="status" aria-label="Cargando franquicias" aria-busy="true" className="space-y-3">
            {[0, 1].map((i) => <TenantRowSkeleton key={i} delay={i * 0.05} />)}
          </div>
        )}

        {/* Tenant list */}
        {!loading && tenants.length === 0 && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex flex-col items-center py-32">
            <div className="flex h-14 w-14 items-center justify-center rounded-lg border border-[#635bff]/15 bg-[#635bff]/5">
              <Building2 className="h-6 w-6 text-[#635bff]" strokeWidth={1.5} />
            </div>
            <h3 className="mt-6 text-[16px] font-semibold text-[#0a0a0a]">Sin franquicias</h3>
            <p className="mt-1.5 text-[14px] text-[#999]">Agrega tu primera agencia</p>
          </motion.div>
        )}

        <div className="space-y-3">
          {tenants.filter((t) => verInactivas || t.active).map((t, i) => (
            <motion.div
              key={t.id}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: i * 0.04, ease }}
            >
              <div
                role="article"
                aria-label={`Franquicia ${t.name}${t.is_admin ? ", administrador" : ""}, ${t.active ? "activa" : "inactiva"}`}
                className="flex items-center gap-4 rounded-lg border border-[#e5e7eb] bg-white px-6 py-4 transition-colors hover:border-[#635bff]/30"
                style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.02)" }}
              >
                <div
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-[15px] font-bold text-white"
                  style={{
                    background: "linear-gradient(135deg, #f59e0b 0%, #f43f5e 50%, #c026d3 100%)",
                    boxShadow: "0 2px 8px rgba(244,63,94,0.3)",
                  }}
                >
                  {t.name[0].toUpperCase()}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-[15px] font-semibold text-[#0a0a0a]">{t.name}</p>
                  <p className="text-[13px] text-[#999]">{t.email} · {t.slug}</p>
                </div>
                <div className="flex items-center gap-2">
                  {t.is_admin && (
                    <span className="rounded-full bg-purple-500/10 px-2.5 py-0.5 text-[10px] font-semibold text-purple-600">
                      Admin
                    </span>
                  )}
                  <span className={cn(
                    "rounded-full px-2.5 py-0.5 text-[10px] font-semibold",
                    t.active ? "bg-emerald-500/10 text-emerald-600" : "bg-red-500/10 text-red-500"
                  )}>
                    {t.active ? "Activo" : "Inactivo"}
                  </span>
                  <motion.button
                    onClick={() => openEdit(t)}
                    className="flex h-8 w-8 items-center justify-center rounded-lg border border-black/[0.08] bg-white text-[#444] hover:bg-[#f7f7f7]"
                    whileHover={{ scale: 1.05 }}
                    whileTap={{ scale: 0.95 }}
                    aria-label={`Editar ${t.name}`}
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </motion.button>
                </div>
              </div>
            </motion.div>
          ))}
        </div>
      </div>

      {/* Edit modal */}
      <AnimatePresence>
        {editingId != null && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 backdrop-blur-sm p-4"
            onClick={closeEdit}
          >
            <motion.form
              onSubmit={handleEdit}
              onClick={(e) => e.stopPropagation()}
              initial={{ opacity: 0, y: 12, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 8, scale: 0.98 }}
              transition={{ ease }}
              className="w-full max-w-xl rounded-lg border border-[#e5e7eb] bg-white p-6 shadow-lg"
            >
              <div className="mb-5 flex items-center justify-between">
                <h2 className="text-[16px] font-bold tracking-[-0.02em] text-[#0a0a0a]">Editar franquicia</h2>
                <button
                  type="button"
                  onClick={closeEdit}
                  className="flex h-8 w-8 items-center justify-center rounded-lg text-[#666] hover:bg-[#f7f7f7]"
                  aria-label="Cerrar"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <p className="mb-4 text-[12px] text-[#888]">
                Deja un campo en blanco para no modificarlo. La contraseña y las credenciales de Twilio solo se actualizan si las escribes.
              </p>

              <div className="grid grid-cols-2 gap-4">
                {[
                  { key: "name", label: "Nombre", placeholder: "Viajes Bumeran CDMX" },
                  { key: "slug", label: "Slug", placeholder: "bumeran-cdmx" },
                  { key: "email", label: "Email", placeholder: "agente@email.com" },
                  { key: "password", label: "Nueva contraseña", placeholder: "(dejar vacío para no cambiar)", type: "password" },
                  { key: "twilio_phone", label: "WhatsApp número", placeholder: "whatsapp:+1..." },
                  { key: "notify_numbers", label: "Notificar a", placeholder: "whatsapp:+52..." },
                  { key: "twilio_account_sid", label: "Twilio SID", placeholder: "AC..." },
                  { key: "twilio_auth_token", label: "Twilio token", placeholder: "(dejar vacío para no cambiar)", type: "password" },
                ].map((field) => (
                  <div key={field.key}>
                    <label className="mb-1.5 block text-[13px] font-medium text-[#444]">{field.label}</label>
                    <input
                      type={field.type || "text"}
                      placeholder={field.placeholder}
                      value={editForm[field.key as keyof EditForm] as string}
                      onChange={(e) => setEditForm({ ...editForm, [field.key]: e.target.value })}
                      className="h-10 w-full rounded-lg border border-black/[0.1] bg-white px-3 text-[14px] text-[#0a0a0a] placeholder-[#bbb] outline-none transition-all duration-200 focus:border-[#635bff]/40 focus:ring-2 focus:ring-[#635bff]/10"
                    />
                  </div>
                ))}
              </div>

              {/* Auto-scrape feature flag — boolean toggle, not a text field */}
              <div className="mt-5 flex items-start gap-3 rounded-xl border border-black/[0.05] bg-[#f4f4f5]/60 p-4">
                <input
                  type="checkbox"
                  id={`edit-auto-scrape-${editingId}`}
                  checked={editForm.auto_scrape_enabled}
                  onChange={(e) => setEditForm({ ...editForm, auto_scrape_enabled: e.target.checked })}
                  className="mt-0.5 h-4 w-4 cursor-pointer rounded border-black/20 text-[#635bff] focus:ring-2 focus:ring-[#635bff]/30"
                />
                <label htmlFor={`edit-auto-scrape-${editingId}`} className="cursor-pointer">
                  <span className="block text-[14px] font-semibold text-[#0a0a0a]">
                    Búsqueda automática de proveedores
                  </span>
                  <span className="mt-0.5 block text-[12px] text-[#888]">
                    Cuando un cliente solicita una cotización, la plataforma busca opciones automáticamente en TravelInn y las muestra en el panel del agente. Requiere credenciales de TravelInn configuradas en el servidor.
                  </span>
                </label>
              </div>

              {/* El bot que atiende a los CLIENTES. Apagado por omisión: el
                  flujo de atención al cliente todavía no está definido, y
                  contestarle a medias al cliente de alguien más hace más
                  daño que no contestarle. El bot del staff no se toca aquí
                  — ése es el producto y va siempre prendido. */}
              <div className="mt-3 flex items-start gap-3 rounded-xl border border-black/[0.05] bg-[#f4f4f5]/60 p-4">
                <input
                  type="checkbox"
                  id={`edit-bot-clientes-${editingId}`}
                  checked={editForm.bot_clientes_activo}
                  onChange={(e) => setEditForm({ ...editForm, bot_clientes_activo: e.target.checked })}
                  className="mt-0.5 h-4 w-4 cursor-pointer rounded border-black/20 text-[#635bff] focus:ring-2 focus:ring-[#635bff]/30"
                />
                <label htmlFor={`edit-bot-clientes-${editingId}`} className="cursor-pointer">
                  <span className="block text-[14px] font-semibold text-[#0a0a0a]">
                    Bot de atención a clientes
                  </span>
                  <span className="mt-0.5 block text-[12px] text-[#888]">
                    Contesta a los clientes finales por WhatsApp y por el chat de la web, y les toma los datos del viaje. Apagado, un número que no sea del staff no recibe respuesta y el chat de la web queda cerrado. No afecta al bot del staff.
                  </span>
                </label>
              </div>

              <div className="mt-6 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={closeEdit}
                  className="h-10 rounded-lg border border-black/[0.08] bg-white px-4 text-[14px] font-medium text-[#444] hover:bg-[#f7f7f7]"
                >
                  Cancelar
                </button>
                <motion.button
                  type="submit"
                  disabled={editSaving}
                  className="h-10 rounded-lg bg-[#635bff] px-6 text-[14px] font-semibold text-white disabled:opacity-50"
                  whileHover={{ scale: 1.02 }}
                  whileTap={{ scale: 0.98 }}
                  style={{ boxShadow: "0 1px 3px rgba(99,91,255,0.3)" }}
                >
                  {editSaving ? "Guardando..." : "Guardar"}
                </motion.button>
              </div>
            </motion.form>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
    </PageTransition>
  );
}
