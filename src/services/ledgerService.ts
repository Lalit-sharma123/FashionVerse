import { and, eq, isNull, sql } from 'drizzle-orm';
import { randomUUID } from 'crypto';
import { db } from '../db/index.ts';
import { ledgerAccounts, ledgerEntries } from '../db/schema.ts';

export type LedgerAccountType =
  | 'creator_payable'
  | 'stylist_payable'
  | 'brand_billing'
  | 'platform_revenue'
  | 'escrow';

export async function getOrCreateLedgerAccount(
  userId: number | null,
  accountType: LedgerAccountType,
) {
  const existing = await db
    .select()
    .from(ledgerAccounts)
    .where(
      userId === null
        ? and(isNull(ledgerAccounts.userId), eq(ledgerAccounts.accountType, accountType))
        : and(eq(ledgerAccounts.userId, userId), eq(ledgerAccounts.accountType, accountType)),
    )
    .limit(1);

  if (existing.length > 0) return existing[0];

  const [created] = await db
    .insert(ledgerAccounts)
    .values({ userId, accountType, currency: 'INR' })
    .returning();
  return created;
}

export async function recordBalancedLedgerTransfer(params: {
  debitAccountId: number;
  creditAccountId: number;
  amountInr: number;
  referenceType: string;
  referenceId: string;
  description: string;
  idempotencyKey: string;
}) {
  if (params.amountInr <= 0) {
    throw new Error('Transfer amount must be positive.');
  }

  return db.transaction(async (tx) => {
    const existing = await tx
      .select()
      .from(ledgerEntries)
      .where(eq(ledgerEntries.idempotencyKey, `${params.idempotencyKey}:debit`))
      .limit(1);

    if (existing.length > 0) {
      return { duplicate: true, transactionGroupId: existing[0].transactionGroupId };
    }

    const groupId = randomUUID();

    await tx.insert(ledgerEntries).values([
      {
        transactionGroupId: groupId,
        accountId: params.debitAccountId,
        direction: 'debit',
        amountInr: params.amountInr,
        referenceType: params.referenceType,
        referenceId: params.referenceId,
        description: params.description,
        idempotencyKey: `${params.idempotencyKey}:debit`,
      },
      {
        transactionGroupId: groupId,
        accountId: params.creditAccountId,
        direction: 'credit',
        amountInr: params.amountInr,
        referenceType: params.referenceType,
        referenceId: params.referenceId,
        description: params.description,
        idempotencyKey: `${params.idempotencyKey}:credit`,
      },
    ]);

    return { duplicate: false, transactionGroupId: groupId };
  });
}

export async function getLedgerBalance(accountId: number): Promise<number> {
  const rows = await db
    .select({
      credits: sql<number>`COALESCE(SUM(CASE WHEN ${ledgerEntries.direction} = 'credit' THEN ${ledgerEntries.amountInr} ELSE 0 END), 0)`,
      debits: sql<number>`COALESCE(SUM(CASE WHEN ${ledgerEntries.direction} = 'debit' THEN ${ledgerEntries.amountInr} ELSE 0 END), 0)`,
    })
    .from(ledgerEntries)
    .where(eq(ledgerEntries.accountId, accountId));

  const row = rows[0];
  return Number(row?.credits ?? 0) - Number(row?.debits ?? 0);
}
