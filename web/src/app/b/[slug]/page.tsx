import { PublicChatView } from "@/components/PublicChatView";

export default async function PublicBookingPage({
  params,
  searchParams,
}: {
  params: Promise<{ slug: string }>;
  searchParams: Promise<{ mode?: string }>;
}) {
  const { slug } = await params;
  const { mode } = await searchParams;
  return (
    <PublicChatView
      slug={slug}
      embedded={false}
      initialMode={mode === "chat" ? "chat" : undefined}
    />
  );
}
