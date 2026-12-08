import { PublicChatView } from "@/components/PublicChatView";
import { ReturnToWebsiteBar } from "@/components/ReturnToWebsiteBar";

export default async function PublicBookingPage({
  params,
  searchParams,
}: {
  params: Promise<{ slug: string }>;
  searchParams: Promise<{ mode?: string; from?: string; return_url?: string }>;
}) {
  const { slug } = await params;
  const { mode, from, return_url } = await searchParams;
  return (
    <>
      {return_url ? <ReturnToWebsiteBar slug={slug} returnUrl={return_url} /> : null}
      <PublicChatView
        slug={slug}
        embedded={false}
        initialMode={mode === "chat" ? "chat" : undefined}
        fromApp={from === "app"}
      />
    </>
  );
}
