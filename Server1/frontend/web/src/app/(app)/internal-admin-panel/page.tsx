import { auth } from "@clerk/nextjs/server";
import { headers } from "next/headers";
import { notFound } from "next/navigation";
import { AdminPage } from "@/features/admin";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.trim() || "http://localhost:8000";

async function ensureAdminAccessOr404(): Promise<void> {
  const session = await auth();
  if (!session.userId) {
    notFound();
  }

  const token = await session.getToken();
  if (!token) {
    notFound();
  }

  try {
    const response = await fetch(`${API_BASE}/api/v1/admin/me`, {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`
      },
      cache: "no-store"
    });
    if (!response.ok) {
      notFound();
    }
  } catch {
    notFound();
  }
}

async function ensureSlugRewriteOr404(): Promise<void> {
  const incomingHeaders = await headers();
  if (incomingHeaders.get("x-admin-slug-rewrite") !== "1") {
    notFound();
  }
}

export default async function Page() {
  await ensureSlugRewriteOr404();
  await ensureAdminAccessOr404();
  return <AdminPage />;
}
