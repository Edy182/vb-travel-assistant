import { redirect } from "next/navigation";

export default function Home() {
  // Public visitors see the pricing page; logged-in users go to dashboard.
  // For now, redirect to /pricing. When we add auth-aware routing, this
  // can check the session and redirect accordingly.
  redirect("/pricing");
}
