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

/** The database handle or an open transaction: every helper can join the caller's transaction. */
export type DbExecutor = typeof db | Parameters<Parameters<typeof db.transaction>[0]>[0];

export class InsufficientFundsError extends Error {
  constructor(public available: number) {
    super('Insufficient balance for this transfer.');
  }
}

function accountWhere(userId: number | null, accountType: LedgerAccountType) {
  return userId === null
    ? and(isNull(ledgerAccounts.userId), eq(ledgerAccounts.accountType, accountType))
    : and(eq(ledgerAccounts.userId, userId), eq(ledgerAccounts.accountType, accountType));
}

/** Find or create the account. Safe under concurrency thanks to the unique indexes on ledger_accounts. */
export async function getOrCreateLedgerAccount(
  userId: number | null,
  accountType: LedgerAccountType,
  exec: DbExecutor = db,
) {
  const [existing] = await exec.select().from(ledgerAccounts).where(accountWhere(userId, accountType)).orderBy(ledgerAccounts.id).limit(1);
  if (existing) return existing;
  await exec.insert(ledgerAccounts).values({ userId, accountType, currency: 'INR' }).onConflictDoNothing();
  const [created] = await exec.select().from(ledgerAccounts).where(accountWhere(userId, accountType)).orderBy(ledgerAccounts.id).limit(1);
  return created;
}

export async function getLedgerBalance(accountId: number, exec: DbExecutor = db): Promise<number> {
  const rows = await exec
    .select({
      credits: sql<number>`COALESCE(SUM(CASE WHEN ${ledgerEntries.direction} = 'credit' THEN ${ledgerEntries.amountInr} ELSE 0 END), 0)`,
      debits: sql<number>`COALESCE(SUM(CASE WHEN ${ledgerEntries.direction} = 'debit' THEN ${ledgerEntries.amountInr} ELSE 0 END), 0)`,
    })
    .from(ledgerEntries)
    .where(eq(ledgerEntries.accountId, accountId));

  const row = rows[0];
  return Number(row?.credits ?? 0) - Number(row?.debits ?? 0);
}

/**
 * Serialise money movements on one account for the rest of the transaction
 * (concurrent payouts or escrow releases wait instead of all reading the same balance).
 */
export async function lockLedgerAccount(tx: DbExecutor, accountId: number) {
  await tx.execute(sql`SELECT pg_advisory_xact_lock(${7_000_000_000 + accountId})`);
}

export async function recordBalancedLedgerTransfer(
  params: {
    debitAccountId: number;
    creditAccountId: number;
    amountInr: number;
    referenceType: string;
    referenceId: string;
    description: string;
    idempotencyKey: string;
    /** Refuse the transfer if the debited account would go below zero (escrow and payable accounts). */
    requireFunds?: boolean;
  },
  exec?: DbExecutor,
) {
  if (!Number.isInteger(params.amountInr) || params.amountInr <= 0) {
    throw new Error('Transfer amount must be a positive whole number of rupees.');
  }

  const run = async (tx: DbExecutor) => {
    const existing = await tx
      .select()
      .from(ledgerEntries)
      .where(eq(ledgerEntries.idempotencyKey, `${params.idempotencyKey}:debit`))
      .limit(1);

    if (existing.length > 0) {
      return { duplicate: true, transactionGroupId: existing[0].transactionGroupId };
    }

    if (params.requireFunds) {
      await lockLedgerAccount(tx, params.debitAccountId);
      const available = await getLedgerBalance(params.debitAccountId, tx);
      if (available < params.amountInr) throw new InsufficientFundsError(available);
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
  };

  return exec ? run(exec) : db.transaction(run);
}
