import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, BadgeCheck, Loader2, MessageCircle, Search, Send, ShoppingBag, SquarePen, X } from 'lucide-react';
import { authFetch } from '../lib/auth.ts';
import { MESSAGE_QUICK_REPLIES } from '../lib/fashionSocial.ts';
import type { Product, UserProfile } from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';

const THREAD_POLL_MS = 4000;
/** Placeholder text the API stores when only a post or product is shared. */
const AUTO_SHARE_TEXT = new Set(['Shared a look', 'Shared a product', 'Shared a Lookbook post', 'Shared a catalog piece']);
const LIST_POLL_MS = 10000;

interface Member {
  id: number;
  username: string;
  displayName: string;
  avatarUrl: string;
  isVerified?: boolean;
}

interface Conversation {
  id: number;
  title: string;
  isGroup: boolean;
  members: Member[];
  lastMessage: { content: string; senderId: number; createdAt: string } | null;
  unreadCount: number;
  updatedAt: string;
}

interface ChatMessage {
  id: number;
  senderId: number;
  senderName: string;
  senderAvatarUrl?: string;
  content: string;
  createdAt: string;
  sharedPost: { id: number; title: string; imageUrl: string } | null;
  sharedProduct: { id: number; name: string; priceInr: number; imageUrl: string } | null;
}

function shortAgo(iso: string): string {
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (mins < 1) return 'now';
  if (mins < 60) return `${mins}m`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h`;
  const days = Math.floor(hours / 24);
  return days < 7 ? `${days}d` : `${Math.floor(days / 7)}w`;
}

function Avatar({ src, name, className }: { src?: string; name: string; className: string }) {
  return (
    <span className={`block shrink-0 rounded-full overflow-hidden bg-neutral-200 dark:bg-neutral-800 ${className}`}>
      <MediaImage src={src} alt={name} className="w-full h-full object-cover" fallbackLabel={name[0]} variant="avatar" />
    </span>
  );
}

interface MessagesViewProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  onSelectUsername: (username: string) => void;
  initialRecipientId?: number | null;
  onClearInitialRecipient?: () => void;
}

export function MessagesView({
  currentUser,
  onRequireSignIn,
  onSelectUsername,
  initialRecipientId,
  onClearInitialRecipient,
}: MessagesViewProps) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [directory, setDirectory] = useState<Member[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [thread, setThread] = useState<ChatMessage[]>([]);
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [newOpen, setNewOpen] = useState(false);
  const [shopOpen, setShopOpen] = useState(false);
  const [shopProducts, setShopProducts] = useState<Product[] | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const lastCountRef = useRef(0);

  const loadList = useCallback(async () => {
    try {
      const res = await authFetch('/api/v1/messages/conversations');
      if (!res.ok) return;
      const data = await res.json();
      setConversations(data.conversations || []);
      setDirectory(data.directory || []);
    } finally {
      setLoadingList(false);
    }
  }, []);

  const loadThread = useCallback(async (id: number) => {
    const res = await authFetch(`/api/v1/messages/${id}`);
    if (!res.ok) return;
    const data = await res.json();
    setThread(data.messages || []);
  }, []);

  const openConversation = useCallback(
    async (id: number) => {
      setActiveId(id);
      setThread([]);
      lastCountRef.current = 0;
      setError('');
      await loadThread(id);
      // Opening a chat marks it read, so refresh the unread counts.
      void loadList();
    },
    [loadThread, loadList],
  );

  const startWith = useCallback(
    async (userId: number) => {
      setError('');
      const res = await authFetch('/api/v1/messages/conversations', {
        method: 'POST',
        body: JSON.stringify({ recipientUserId: userId }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.conversation) {
        setError(data.error || 'Could not open the conversation.');
        return;
      }
      setNewOpen(false);
      await loadList();
      await openConversation(data.conversation.id);
    },
    [loadList, openConversation],
  );

  useEffect(() => {
    if (!currentUser) return;
    void loadList();
    const t = window.setInterval(() => {
      if (document.visibilityState === 'visible') void loadList();
    }, LIST_POLL_MS);
    return () => window.clearInterval(t);
  }, [currentUser?.id, loadList]);

  useEffect(() => {
    if (!activeId) return;
    const t = window.setInterval(() => {
      if (document.visibilityState === 'visible') void loadThread(activeId);
    }, THREAD_POLL_MS);
    return () => window.clearInterval(t);
  }, [activeId, loadThread]);

  useEffect(() => {
    if (initialRecipientId && currentUser) {
      void startWith(initialRecipientId).finally(() => onClearInitialRecipient?.());
    }
  }, [initialRecipientId, currentUser?.id]);

  // Scroll to the newest message when new ones arrive.
  useEffect(() => {
    if (thread.length !== lastCountRef.current) {
      lastCountRef.current = thread.length;
      bottomRef.current?.scrollIntoView({ block: 'end' });
    }
  }, [thread]);

  useEffect(() => {
    if (!currentUser || !shopOpen || shopProducts) return;
    authFetch('/api/v1/products')
      .then((r) => (r.ok ? r.json() : { products: [] }))
      .then((d) => setShopProducts(d.products || []))
      .catch(() => setShopProducts([]));
  }, [currentUser, shopOpen, shopProducts]);

  if (!currentUser) {
    return (
      <div className="flex flex-col items-center justify-center text-center py-24 gap-4">
        <span className="w-24 h-24 rounded-full border-2 border-neutral-900 dark:border-white flex items-center justify-center">
          <MessageCircle className="w-12 h-12" strokeWidth={1.2} />
        </span>
        <h2 className="text-xl">Your messages</h2>
        <p className="text-sm text-neutral-500">Sign in to send private messages to friends and creators.</p>
        <button
          type="button"
          onClick={onRequireSignIn}
          className="px-4 py-2 text-sm font-semibold rounded-lg bg-violet-600 hover:bg-violet-700 text-white"
        >
          Sign in
        </button>
      </div>
    );
  }

  const active = conversations.find((c) => c.id === activeId) ?? null;
  const partner = (c: Conversation): Member =>
    c.members[0] ?? { id: 0, username: c.title, displayName: c.title, avatarUrl: '' };

  const deliver = async (body: { content?: string; sharedProductId?: number }) => {
    if (!activeId || sending) return;
    setSending(true);
    setError('');
    try {
      const res = await authFetch(`/api/v1/messages/${activeId}`, {
        method: 'POST',
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Message not sent.');
      if (body.content !== undefined) setText('');
      setShopOpen(false);
      await Promise.all([loadThread(activeId), loadList()]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Message not sent.');
    } finally {
      setSending(false);
    }
  };

  const send = (e: React.FormEvent) => {
    e.preventDefault();
    const content = text.trim();
    if (content) void deliver({ content });
  };

  return (
    <div className="flex h-[calc(100dvh-7.5rem)] md:h-[calc(100dvh-4rem)] border border-neutral-200 dark:border-neutral-800 md:rounded-xl overflow-hidden bg-white dark:bg-black">
      {/* Inbox */}
      <aside
        className={`${active ? 'hidden md:flex' : 'flex'} w-full md:w-[340px] shrink-0 flex-col border-r border-neutral-200 dark:border-neutral-800`}
      >
        <div className="flex items-center justify-between px-5 h-16 shrink-0">
          <span className="text-lg font-bold truncate">{currentUser.username}</span>
          <button type="button" onClick={() => setNewOpen(true)} aria-label="New message" title="New message">
            <SquarePen className="w-6 h-6" />
          </button>
        </div>
        <p className="px-5 pb-2 text-base font-bold">Messages</p>
        <div className="flex-1 overflow-y-auto">
          {loadingList ? (
            <div className="flex justify-center py-10">
              <Loader2 className="w-5 h-5 animate-spin text-neutral-400" />
            </div>
          ) : conversations.length === 0 ? (
            <div className="px-5 py-10 text-center text-sm text-neutral-500 space-y-3">
              <p>No messages yet.</p>
              <button type="button" onClick={() => setNewOpen(true)} className="font-semibold text-violet-600">
                Start a conversation
              </button>
            </div>
          ) : (
            conversations.map((c) => {
              const p = partner(c);
              const unread = c.unreadCount > 0;
              const preview = c.lastMessage
                ? `${c.lastMessage.senderId === currentUser.id ? 'You: ' : ''}${c.lastMessage.content}`
                : 'Say hi 👋';
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => openConversation(c.id)}
                  className={`w-full flex items-center gap-3 px-5 py-2.5 text-left hover:bg-neutral-100 dark:hover:bg-neutral-900 ${
                    c.id === activeId ? 'bg-neutral-100 dark:bg-neutral-900' : ''
                  }`}
                >
                  <Avatar src={p.avatarUrl} name={p.displayName} className="w-14 h-14" />
                  <span className="min-w-0 flex-1">
                    <span className={`block text-sm truncate ${unread ? 'font-bold' : ''}`}>
                      {c.isGroup ? c.title : p.displayName}
                    </span>
                    <span className={`flex gap-1 text-xs ${unread ? 'font-semibold text-neutral-900 dark:text-white' : 'text-neutral-500'}`}>
                      <span className="truncate">{preview}</span>
                      <span className="shrink-0">· {shortAgo(c.updatedAt)}</span>
                    </span>
                  </span>
                  {unread && <span className="w-2 h-2 rounded-full bg-violet-600 shrink-0" aria-label={`${c.unreadCount} unread`} />}
                </button>
              );
            })
          )}
        </div>
      </aside>

      {/* Thread */}
      <section className={`${active ? 'flex' : 'hidden md:flex'} flex-1 min-w-0 flex-col`}>
        {!active ? (
          <div className="flex-1 flex flex-col items-center justify-center text-center gap-3 p-6">
            <span className="w-24 h-24 rounded-full border-2 border-neutral-900 dark:border-white flex items-center justify-center">
              <MessageCircle className="w-12 h-12" strokeWidth={1.2} />
            </span>
            <h2 className="text-xl">Your messages</h2>
            <p className="text-sm text-neutral-500">Send private messages to a friend, creator or brand.</p>
            <button
              type="button"
              onClick={() => setNewOpen(true)}
              className="px-4 py-2 text-sm font-semibold rounded-lg bg-violet-600 hover:bg-violet-700 text-white"
            >
              Send message
            </button>
          </div>
        ) : (
          <>
            <header className="flex items-center gap-3 px-4 h-16 shrink-0 border-b border-neutral-200 dark:border-neutral-800">
              <button type="button" className="md:hidden" onClick={() => setActiveId(null)} aria-label="Back">
                <ArrowLeft className="w-6 h-6" />
              </button>
              <button
                type="button"
                onClick={() => onSelectUsername(partner(active).username)}
                className="flex items-center gap-3 min-w-0"
              >
                <Avatar src={partner(active).avatarUrl} name={partner(active).displayName} className="w-11 h-11" />
                <span className="min-w-0 text-left">
                  <span className="flex items-center gap-1 font-semibold text-sm truncate">
                    {active.isGroup ? active.title : partner(active).displayName}
                    {partner(active).isVerified && <BadgeCheck className="w-4 h-4 text-white fill-sky-500" />}
                  </span>
                  <span className="block text-xs text-neutral-500 truncate">{partner(active).username}</span>
                </span>
              </button>
            </header>

            <div className="flex-1 overflow-y-auto px-4 py-4 space-y-1">
              {thread.length === 0 && (
                <div className="flex flex-col items-center gap-2 py-10 text-center">
                  <Avatar src={partner(active).avatarUrl} name={partner(active).displayName} className="w-24 h-24" />
                  <p className="font-semibold">{partner(active).displayName}</p>
                  <p className="text-sm text-neutral-500">Talk style: ask about a look, or share a piece from the shop.</p>
                </div>
              )}
              {thread.map((m, i) => {
                const mine = m.senderId === currentUser.id;
                const nextSame = thread[i + 1]?.senderId === m.senderId;
                return (
                  <div key={m.id} className={`flex items-end gap-2 ${mine ? 'justify-end' : 'justify-start'} ${nextSame ? '' : 'pb-2'}`}>
                    {!mine &&
                      (nextSame ? (
                        <span className="w-7 shrink-0" />
                      ) : (
                        <Avatar src={m.senderAvatarUrl} name={m.senderName} className="w-7 h-7" />
                      ))}
                    <div className={`max-w-[70%] space-y-1 ${mine ? 'items-end' : 'items-start'} flex flex-col`}>
                      {(m.sharedPost || m.sharedProduct) && (
                        <div className="w-56 rounded-2xl overflow-hidden border border-neutral-200 dark:border-neutral-800">
                          <MediaImage
                            src={m.sharedPost?.imageUrl || m.sharedProduct?.imageUrl}
                            alt={m.sharedPost?.title || m.sharedProduct?.name || 'Shared item'}
                            className="w-full aspect-square object-cover"
                          />
                          <p className="px-3 py-2 text-xs font-semibold truncate">
                            {m.sharedPost?.title ||
                              `${m.sharedProduct?.name} · ₹${m.sharedProduct?.priceInr.toLocaleString('en-IN')}`}
                          </p>
                        </div>
                      )}
                      {m.content && !(m.sharedPost || m.sharedProduct ? AUTO_SHARE_TEXT.has(m.content) : false) && (
                        <p
                          title={new Date(m.createdAt).toLocaleString()}
                          className={`px-3.5 py-2 text-sm rounded-3xl whitespace-pre-wrap break-words ${
                            mine
                              ? 'bg-violet-600 text-white'
                              : 'bg-neutral-100 dark:bg-neutral-800 text-neutral-900 dark:text-neutral-100'
                          }`}
                        >
                          {m.content}
                        </p>
                      )}
                    </div>
                  </div>
                );
              })}
              <div ref={bottomRef} />
            </div>

            {error && <p className="px-4 pb-1 text-xs text-red-600">{error}</p>}
            {shopOpen && (
              <div className="mx-4 mb-1 p-2 rounded-2xl border border-neutral-200 dark:border-neutral-800">
                <div className="flex items-center justify-between px-1 pb-1.5">
                  <p className="text-xs font-semibold">Share a piece from the shop</p>
                  <button type="button" onClick={() => setShopOpen(false)} aria-label="Close shop picker">
                    <X className="w-4 h-4" />
                  </button>
                </div>
                <div className="flex gap-2 overflow-x-auto no-scrollbar">
                  {shopProducts === null ? (
                    <p className="p-2 text-xs text-neutral-500">Loading…</p>
                  ) : (
                    shopProducts.slice(0, 30).map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        disabled={sending}
                        onClick={() => void deliver({ sharedProductId: p.id })}
                        className="w-20 shrink-0 text-left rounded-lg p-1 hover:bg-neutral-50 dark:hover:bg-neutral-900 disabled:opacity-50"
                      >
                        <span className="block aspect-square rounded-md overflow-hidden bg-neutral-100 dark:bg-neutral-800">
                          <MediaImage src={p.imageUrl} alt={p.name} className="w-full h-full object-cover" />
                        </span>
                        <span className="block mt-1 text-[11px] leading-tight line-clamp-2">{p.name}</span>
                        <span className="block text-[11px] text-neutral-500 tabular-nums">₹{p.priceInr.toLocaleString('en-IN')}</span>
                      </button>
                    ))
                  )}
                </div>
              </div>
            )}
            {!text && !shopOpen && (
              <div className="px-4 flex gap-1.5 overflow-x-auto no-scrollbar" role="group" aria-label="Quick replies">
                {MESSAGE_QUICK_REPLIES.map((reply) => (
                  <button
                    key={reply}
                    type="button"
                    onClick={() => setText(reply)}
                    className="shrink-0 px-3 py-1 rounded-full border border-neutral-200 dark:border-neutral-800 text-xs hover:bg-neutral-50 dark:hover:bg-neutral-900"
                  >
                    {reply}
                  </button>
                ))}
              </div>
            )}
            <form onSubmit={send} className="p-4 pt-2 shrink-0">
              <div className="flex items-center gap-2 px-4 py-2 rounded-full border border-neutral-300 dark:border-neutral-700">
                <button
                  type="button"
                  onClick={() => setShopOpen((v) => !v)}
                  aria-expanded={shopOpen}
                  aria-label="Share a product"
                  title="Share a product"
                  className={`-ml-1 p-1 rounded-full ${shopOpen ? 'text-violet-600' : 'text-neutral-500 hover:text-neutral-900 dark:hover:text-white'}`}
                >
                  <ShoppingBag className="w-5 h-5" />
                </button>
                <input
                  type="text"
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  maxLength={1000}
                  placeholder="Message…"
                  className="flex-1 bg-transparent text-sm outline-none py-1"
                  aria-label="Message"
                />
                {text.trim() && (
                  <button
                    type="submit"
                    disabled={sending}
                    className="text-sm font-semibold text-violet-600 hover:text-violet-800 disabled:opacity-50 inline-flex items-center gap-1"
                  >
                    {sending ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
                    Send
                  </button>
                )}
              </div>
            </form>
          </>
        )}
      </section>

      {newOpen && (
        <NewMessageDialog
          suggested={directory}
          selfId={currentUser.id}
          onClose={() => setNewOpen(false)}
          onPick={(id) => void startWith(id)}
          error={error}
        />
      )}
    </div>
  );
}

function NewMessageDialog({
  suggested,
  selfId,
  onClose,
  onPick,
  error,
}: {
  suggested: Member[];
  selfId: number;
  onClose: () => void;
  onPick: (userId: number) => void;
  error: string;
}) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<Member[] | null>(null);

  useEffect(() => {
    const q = query.trim();
    if (!q) {
      setResults(null);
      return;
    }
    const t = window.setTimeout(async () => {
      const res = await authFetch(`/api/v1/users/directory?q=${encodeURIComponent(q)}`);
      if (res.ok) setResults(((await res.json()).users || []).filter((u: Member) => u.id !== selfId));
    }, 250);
    return () => window.clearTimeout(t);
  }, [query]);

  const list = results ?? suggested;

  return (
    <div className="fixed inset-0 z-[70] bg-black/60 flex items-center justify-center p-4" role="dialog" aria-modal="true" onClick={onClose}>
      <div
        className="w-full max-w-md max-h-[70vh] flex flex-col bg-white dark:bg-neutral-900 rounded-xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-4 h-12 border-b border-neutral-200 dark:border-neutral-800">
          <span className="w-6" />
          <p className="font-bold text-sm">New message</p>
          <button type="button" onClick={onClose} aria-label="Close">
            <X className="w-6 h-6" />
          </button>
        </div>
        <div className="flex items-center gap-3 px-4 py-2 border-b border-neutral-200 dark:border-neutral-800">
          <span className="font-semibold text-sm">To:</span>
          <Search className="w-4 h-4 text-neutral-400" />
          <input
            autoFocus
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search…"
            className="flex-1 bg-transparent text-sm outline-none py-1.5"
          />
        </div>
        {error && <p className="px-4 pt-2 text-xs text-red-600">{error}</p>}
        <div className="flex-1 overflow-y-auto py-2">
          {!results && <p className="px-4 py-1 text-sm font-semibold">Suggested</p>}
          {list.length === 0 ? (
            <p className="px-4 py-6 text-sm text-neutral-500">No account found.</p>
          ) : (
            list.map((u) => (
              <button
                key={u.id}
                type="button"
                onClick={() => onPick(u.id)}
                className="w-full flex items-center gap-3 px-4 py-2 text-left hover:bg-neutral-100 dark:hover:bg-neutral-800"
              >
                <Avatar src={u.avatarUrl} name={u.displayName} className="w-11 h-11" />
                <span className="min-w-0">
                  <span className="block text-sm font-semibold truncate">{u.displayName}</span>
                  <span className="block text-xs text-neutral-500 truncate">{u.username}</span>
                </span>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
