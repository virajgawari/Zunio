import { PublicChatView } from "@/components/PublicChatView";

export default async function PublicBookingPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  return <PublicChatView slug={slug} embedded={false} />;
}
