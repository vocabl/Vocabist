import { googleNonce } from '@/lib/server/handlers.ts';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

export async function POST(req: Request): Promise<Response> {
  return googleNonce(req);
}
