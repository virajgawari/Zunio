import { PublicChatView } from "@/components/PublicChatView";

export default async function EmbedBookingPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  return <PublicChatView slug={slug} embedded={true} />;
}
