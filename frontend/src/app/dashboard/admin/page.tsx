"use client";

import { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { getTenants, createTenant } from "@/lib/api";
import { Users, Plus, X, Building2 } from "lucide-react";
import { cn } from "@/lib/utils";

interface Tenant {
  id: number;
  slug: string;
  name: string;
  email: string;
  is_admin: boolean;
  active: boolean;
  created_at: string;
}

const ease = [0.23, 1, 0.32, 1] as const;

export default function AdminPage() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [loading, setLoading] = useState(true);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({ name: "", slug: "", email: "", password: "", twilio_account_sid: "", twilio_auth_token: "", twilio_phone: "", notify_numbers: "" });
  const [saving, setSaving] = useState(false);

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
      setForm({ name: "", slug: "", email: "", password: "", twilio_account_sid: "", twilio_auth_token: "", twilio_phone: "", notify_numbers: "" });
      load();
    } catch (err) { console.error(err); }
    finally { setSaving(false); }
  }

  return (
    <div className="min-h-screen">
      {/* Purple/indigo gradient for admin */}
      <div className="pointer-events-none fixed left-[20%] top-[5%] -z-10 h-[500px] w-[500px] rounded-full opacity-15 blur-[140px]"
        style={{ background: "linear-gradient(135deg, #a855f7 0%, #6366f1 100%)" }} />
      <div className="pointer-events-none fixed bottom-[10%] right-[15%] -z-10 h-[400px] w-[400px] rounded-full opacity-10 blur-[140px]"
        style={{ background: "linear-gradient(135deg, #667eea 0%, #764ba2 100%)" }} />

      <div
        className="sticky top-0 z-30 border-b border-white/60 px-8 py-5 backdrop-blur-2xl"
        style={{ background: "rgba(250,250,250,0.7)" }}
      >
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">Franquicias</h1>
            <p className="mt-0.5 text-[13px] text-[#888]">Administrar agencias</p>
          </div>
          <motion.button
            onClick={() => setShowForm(!showForm)}
            className="flex h-9 items-center gap-2 rounded-lg bg-[#0a0a0a] px-4 text-[13px] font-medium text-white"
            whileHover={{ scale: 1.02 }}
            whileTap={{ scale: 0.98 }}
            style={{ boxShadow: "0 1px 3px rgba(0,0,0,0.12)" }}
          >
            {showForm ? <X className="h-4 w-4" /> : <Plus className="h-4 w-4" />}
            {showForm ? "Cancelar" : "Agregar"}
          </motion.button>
        </div>
      </div>

      <div className="p-8 space-y-6">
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
                className="rounded-2xl border border-[#635bff]/20 bg-white/80 p-6 backdrop-blur-xl"
                style={{ boxShadow: "0 4px 16px rgba(99,91,255,0.06)" }}
              >
                <div className="grid grid-cols-2 gap-4">
                  {[
                    { key: "name", label: "Nombre", placeholder: "Viajes Bumeran CDMX" },
                    { key: "slug", label: "Slug", placeholder: "bumeran-cdmx" },
                    { key: "email", label: "Email", placeholder: "agente@email.com" },
                    { key: "password", label: "Contraseña", placeholder: "••••••••", type: "password" },
                    { key: "twilio_phone", label: "WhatsApp número", placeholder: "whatsapp:+1..." },
                    { key: "notify_numbers", label: "Notificar a", placeholder: "whatsapp:+52..." },
                  ].map((field) => (
                    <div key={field.key}>
                      <label className="mb-1.5 block text-[12px] font-medium text-[#444]">{field.label}</label>
                      <input
                        type={field.type || "text"}
                        placeholder={field.placeholder}
                        value={form[field.key as keyof typeof form]}
                        onChange={(e) => setForm({ ...form, [field.key]: e.target.value })}
                        className="h-10 w-full rounded-lg border border-black/[0.1] bg-white px-3 text-[13px] text-[#0a0a0a] placeholder-[#bbb] outline-none transition-all duration-200 focus:border-[#635bff]/40 focus:ring-2 focus:ring-[#635bff]/10"
                        required={["name", "slug", "email", "password"].includes(field.key)}
                      />
                    </div>
                  ))}
                </div>
                <motion.button
                  type="submit"
                  disabled={saving}
                  className="mt-5 h-10 rounded-lg bg-[#635bff] px-6 text-[13px] font-semibold text-white disabled:opacity-50"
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
        {loading && [1, 2].map((i) => (
          <div key={i} className="animate-pulse rounded-2xl border border-white/60 bg-white/50 p-5 backdrop-blur-xl">
            <div className="flex items-center gap-3"><div className="h-10 w-10 rounded-full bg-gray-100" /><div><div className="h-4 w-32 rounded bg-gray-100" /><div className="mt-1.5 h-3 w-44 rounded bg-gray-50" /></div></div>
          </div>
        ))}

        {/* Tenant list */}
        {!loading && tenants.length === 0 && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex flex-col items-center py-32">
            <div className="flex h-16 w-16 items-center justify-center rounded-2xl" style={{ background: "linear-gradient(135deg, rgba(168,85,247,0.08) 0%, rgba(99,102,241,0.06) 100%)" }}>
              <Building2 className="h-7 w-7 text-purple-500" strokeWidth={1.5} />
            </div>
            <h3 className="mt-6 text-[16px] font-semibold text-[#0a0a0a]">Sin franquicias</h3>
            <p className="mt-1.5 text-[13px] text-[#999]">Agrega tu primera agencia</p>
          </motion.div>
        )}

        <div className="space-y-3">
          {tenants.map((t, i) => (
            <motion.div
              key={t.id}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: i * 0.04, ease }}
            >
              <div
                className="flex items-center gap-4 rounded-2xl border border-white/60 bg-white/70 px-6 py-4 backdrop-blur-xl transition-all duration-200 hover:bg-white/90 hover:shadow-[0_4px_16px_rgba(0,0,0,0.04)]"
                style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.02)" }}
              >
                <div
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-[14px] font-bold text-white"
                  style={{
                    background: t.is_admin
                      ? "linear-gradient(135deg, #a855f7 0%, #6366f1 100%)"
                      : "linear-gradient(135deg, #635bff 0%, #764ba2 100%)",
                    boxShadow: "0 2px 8px rgba(99,91,255,0.25)",
                  }}
                >
                  {t.name[0].toUpperCase()}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-[14px] font-semibold text-[#0a0a0a]">{t.name}</p>
                  <p className="text-[12px] text-[#999]">{t.email} · {t.slug}</p>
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
                </div>
              </div>
            </motion.div>
          ))}
        </div>
      </div>
    </div>
  );
}
