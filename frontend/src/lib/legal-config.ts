/**
 * The facts the legal pages need and the code cannot know (2026-10-13, draft: docs/legal/borrador-legal-v0.md).
 * Fill each one in ONE place. A value that still starts with «[» is shown highlighted as pending on the page so that
 * nobody publishes it by mistake: the pages must not go to production while any is pending.
 */
export const LEGAL = {
  /** The commercial name. Today «Voyage» is a working name that is going to change. */
  brand: "Voyage",
  /** Who provides the service and is responsible for the data of the people who use it: legal name. */
  provider: "Edgar Josue Duarte Albarran",
  /** Address for notices. */
  address: "[PENDIENTE: domicilio]",
  /** Where people send their ARCO requests. */
  privacyEmail: "[PENDIENTE: correo de privacidad]",
  /** Days to answer an ARCO request: the term of the previous law; the lawyer confirms it against the 2025 law. */
  arcoDays: "20 días hábiles",
  updatedAt: "13 de octubre de 2026 (borrador)",
} as const;

export const isPending = (value: string) => value.startsWith("[");
