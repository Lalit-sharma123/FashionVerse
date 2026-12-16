import { useEffect, useState } from 'react';
import {
  Briefcase,
  CalendarCheck,
  CheckCircle2,
  MessageSquare,
  Send,
  ShieldCheck,
  Wallet,
} from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/firebase.ts';
import type { CampaignItem, UserProfile } from '../types/fashionverse.ts';
import { CommunityBattlesView } from './CommunityBattlesView.tsx';

interface MarketplacePortalsViewProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  onSelectUsername?: (username: string) => void;
  initialPortal?: 'creator' | 'brand' | 'stylists' | 'community' | 'messages' | 'admin';
  initialMessageRecipientId?: number | null;
  onClearInitialRecipient?: () => void;
}

export function MarketplacePortalsView({
  currentUser,
  onRequireSignIn,
  onSelectUsername,
  initialPortal,
  initialMessageRecipientId,
  onClearInitialRecipient,
}: MarketplacePortalsViewProps) {
  const [portal, setPortal] = useState<
    'creator' | 'brand' | 'stylists' | 'community' | 'messages' | 'admin'
  >(initialPortal || 'creator');
  const [statusMsg, setStatusMsg] = useState('');
  const [errorMsg, setErrorMsg] = useState('');

  const [creatorAnalytics, setCreatorAnalytics] = useState<{
    followersCount: number;
    followingCount: number;
    postsCount: number;
    totalImpressions: number;
    engagementRatePct: number;
    affiliateClicks: number;
    affiliateOrders: number;
  } | null>(null);
  const [brandAnalytics, setBrandAnalytics] = useState<{
    hasBrand: boolean;
    metrics: {
      followersCount: number;
      productsCount: number;
      productClicks: number;
      activeCampaignsCount: number;
      totalBudgetInr: number;
    } | null;
  } | null>(null);

  // Creator & Brand shared marketplace state
  const [campaigns, setCampaigns] = useState<CampaignItem[]>([]);
  const [collaborations, setCollaborations] = useState<
    Array<{
      id: number;
      campaignTitle: string;
      brandName: string;
      creatorName: string;
      agreedAmountInr: number;
      platformFeePct: number;
      deliverableUrl: string;
      status: string;
    }>
  >([]);
  const [applications, setApplications] = useState<
    Array<{
      id: number;
      campaignTitle: string;
      creatorName: string;
      creatorUsername: string;
      pitch: string;
      proposedRateInr: number;
      status: string;
    }>
  >([]);

  // Creator earnings & affiliates
  const [earnings, setEarnings] = useState<{
    availableBalanceInr: number;
    withdrawableInr: number;
    pendingPayoutInr: number;
    ledgerEntries: Array<{
      id: number;
      direction: string;
      amountInr: number;
      referenceType: string;
      description: string;
      createdAt: string;
    }>;
    payoutRequests: Array<{
      id: number;
      amountInr: number;
      payoutMethod: string;
      status: string;
      createdAt: string;
    }>;
  } | null>(null);
  const [affiliateLinks, setAffiliateLinks] = useState<
    Array<{
      id: number;
      productName: string;
      productPriceInr: number;
      trackingCode: string;
      clicksCount: number;
      conversionsCount: number;
      creatorSharePct: number;
    }>
  >([]);
  const [payoutAmount, setPayoutAmount] = useState('500');
  const [payoutMethod, setPayoutMethod] = useState('upi://creator@okaxis');
  const [convOrderAmount, setConvOrderAmount] = useState('14200');

  // Campaign Application form
  const [applyCampaignId, setApplyCampaignId] = useState<number>(0);
  const [applyPitch, setApplyPitch] = useState('');
  const [applyRate, setApplyRate] = useState('18000');

  // Brand Creation & Campaign Creation
  const [brandName, setBrandName] = useState('');
  const [brandDesc, setBrandDesc] = useState('');
  const [campTitle, setCampTitle] = useState('');
  const [campDesc, setCampDesc] = useState('');
  const [campBudget, setCampBudget] = useState('120000');
  const [prodName, setProdName] = useState('');
  const [prodPrice, setProdPrice] = useState('7500');
  const [prodCategory, setProdCategory] = useState('Jackets');

  // Stylists & Bookings
  const [stylists, setStylists] = useState<
    Array<{
      id: number;
      displayName: string;
      specialty: string;
      experienceYears: number;
      bio: string;
      ratingAvg: number;
      reviewsCount: number;
      services: Array<{
        id: number;
        title: string;
        description: string;
        durationMinutes: number;
        priceInr: number;
        deliveryMode: string;
      }>;
    }>
  >([]);
  const [bookings, setBookings] = useState<
    Array<{
      id: number;
      serviceTitle: string;
      clientName: string;
      scheduledSlot: string;
      amountInr: number;
      status: string;
      reviewRating: number | null;
    }>
  >([]);
  const [bookingSlot, setBookingSlot] = useState('Saturday, 11:00 AM IST');
  const [newServiceTitle, setNewServiceTitle] = useState('');
  const [newServicePrice, setNewServicePrice] = useState('3500');

  // Messaging & Notifications
  const [conversations, setConversations] = useState<Array<{ id: number; title: string }>>([]);
  const [directoryUsers, setDirectoryUsers] = useState<
    Array<{ id: number; displayName: string; username: string; role: string }>
  >([]);
  const [activeConvId, setActiveConvId] = useState<number>(0);
  const [messagesList, setMessagesList] = useState<
    Array<{ id: number; senderName: string; content: string; createdAt: string }>
  >([]);
  const [msgText, setMsgText] = useState('');
  const [notificationsList, setNotificationsList] = useState<
    Array<{ id: number; title: string; body: string; isRead: boolean; createdAt: string }>
  >([]);

  // Admin Console
  const [adminOverview, setAdminOverview] = useState<{
    metrics: Record<string, number>;
    revenueBySource: Record<string, number>;
  } | null>(null);
  const [adminUsers, setAdminUsers] = useState<UserProfile[]>([]);
  const [adminVerifs, setAdminVerifs] = useState<
    Array<{
      id: number;
      userName: string;
      username: string;
      targetRole: string;
      businessName: string;
      status: string;
    }>
  >([]);
  const [adminReports, setAdminReports] = useState<
    Array<{ id: number; targetType: string; targetId: number; reason: string; status: string }>
  >([]);
  const [adminPayouts, setAdminPayouts] = useState<
    Array<{
      id: number;
      displayName: string;
      amountInr: number;
      payoutMethod: string;
      status: string;
    }>
  >([]);
  const [platformSettings, setPlatformSettings] = useState<
    Array<{ key: string; value: string; description: string }>
  >([]);

  const loadAll = async () => {
    setErrorMsg('');
    const [campRes, stylRes] = await Promise.all([
      optionalAuthFetch('/api/v1/campaigns'),
      fetch('/api/v1/stylists'),
    ]);
    const [cData, sData] = await Promise.all([campRes.json(), stylRes.json()]);
    setCampaigns(cData.campaigns || []);
    setStylists(sData.stylists || []);
    if (cData.campaigns?.[0] && !applyCampaignId) setApplyCampaignId(cData.campaigns[0].id);

    if (!currentUser) return;

    const [collabRes, earnRes, affRes, bookRes, convRes, notifRes, cAnaRes, bAnaRes] =
      await Promise.all([
        authFetch('/api/v1/collaborations'),
        authFetch('/api/v1/earnings'),
        authFetch('/api/v1/affiliates'),
        authFetch('/api/v1/bookings'),
        authFetch('/api/v1/messages/conversations'),
        authFetch('/api/v1/notifications'),
        authFetch('/api/v1/analytics/creator'),
        authFetch('/api/v1/analytics/brand'),
      ]);
    const [co, ea, af, bk, cv, nf, ca, ba] = await Promise.all([
      collabRes.json(),
      earnRes.json(),
      affRes.json(),
      bookRes.json(),
      convRes.json(),
      notifRes.json(),
      cAnaRes.json(),
      bAnaRes.json(),
    ]);
    setCollaborations(co.collaborations || []);
    setApplications(co.applications || []);
    setEarnings(ea);
    setAffiliateLinks(af.links || []);
    setBookings(bk.bookings || []);
    setConversations(cv.conversations || []);
    setDirectoryUsers(cv.directory || []);
    setNotificationsList(nf.notifications || []);
    if (cAnaRes.ok) setCreatorAnalytics(ca);
    if (bAnaRes.ok) setBrandAnalytics(ba);

    if (currentUser.role === 'admin' || currentUser.role === 'moderator') {
      const [ov, vr, rp] = await Promise.all([
        authFetch('/api/v1/admin/overview'),
        authFetch('/api/v1/admin/verifications'),
        authFetch('/api/v1/admin/reports'),
      ]);
      if (ov.ok) setAdminOverview(await ov.json());
      if (vr.ok) setAdminVerifs((await vr.json()).verifications || []);
      if (rp.ok) setAdminReports((await rp.json()).reports || []);

      if (currentUser.role === 'admin') {
        const [us, py, st] = await Promise.all([
          authFetch('/api/v1/admin/users'),
          authFetch('/api/v1/admin/payouts'),
          authFetch('/api/v1/admin/settings'),
        ]);
        if (us.ok) setAdminUsers((await us.json()).users || []);
        if (py.ok) setAdminPayouts((await py.json()).payouts || []);
        if (st.ok) setPlatformSettings((await st.json()).settings || []);
      }
    }
  };

  useEffect(() => {
    void loadAll();
  }, [currentUser?.id, currentUser?.role]);

  useEffect(() => {
    if (initialPortal) setPortal(initialPortal);
  }, [initialPortal]);

  useEffect(() => {
    if (initialMessageRecipientId && currentUser) {
      setPortal('messages');
      void handleStartConversation(initialMessageRecipientId).then(() => {
        onClearInitialRecipient?.();
      });
    }
  }, [initialMessageRecipientId, currentUser?.id]);

  const loadMessages = async (convId: number) => {
    setActiveConvId(convId);
    const res = await authFetch(`/api/v1/messages/${convId}`);
    const data = await res.json();
    if (res.ok) setMessagesList(data.messages || []);
  };

  const handleApplyCampaign = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) return onRequireSignIn();
    setStatusMsg('');
    setErrorMsg('');
    const res = await authFetch(`/api/v1/campaigns/${applyCampaignId}/apply`, {
      method: 'POST',
      body: JSON.stringify({ pitch: applyPitch, proposedRateInr: Number(applyRate) }),
    });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Application failed.');
    setStatusMsg('Campaign application submitted.');
    setApplyPitch('');
    await loadAll();
  };

  const handleSubmitDeliverable = async (collabId: number) => {
    const res = await authFetch(`/api/v1/collaborations/${collabId}/submit`, {
      method: 'POST',
      body: JSON.stringify({
        deliverableUrl: 'https://fashionverse.app/editorial/deliverable',
        deliverableNotes: 'Published with #Sponsored disclosure and tagged catalog products.',
      }),
    });
    if (res.ok) {
      setStatusMsg('Deliverables submitted for brand review.');
      await loadAll();
    }
  };

  const handleApproveDeliverable = async (collabId: number) => {
    setErrorMsg('');
    const res = await authFetch(`/api/v1/collaborations/${collabId}/approve`, { method: 'POST' });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Approval failed.');
    setStatusMsg(
      `Deliverable approved. Creator credited ₹${data.creatorPayoutInr.toLocaleString('en-IN')}; Platform fee ₹${data.platformFeeInr.toLocaleString('en-IN')}.`,
    );
    await loadAll();
  };

  const handleAcceptApplication = async (appId: number) => {
    setErrorMsg('');
    const res = await authFetch(`/api/v1/applications/${appId}/accept`, { method: 'POST' });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Could not accept application.');
    setStatusMsg('Application accepted & collaboration escrow funded.');
    await loadAll();
  };

  const handleRecordAffiliateConversion = async (trackingCode: string) => {
    const res = await authFetch('/api/v1/affiliates/conversions', {
      method: 'POST',
      body: JSON.stringify({ trackingCode, orderAmountInr: Number(convOrderAmount) }),
    });
    const data = await res.json();
    if (res.ok) {
      setStatusMsg(
        `Verified order recorded: Creator earned ₹${data.event.creatorShareInr}, Platform earned ₹${data.event.platformShareInr}.`,
      );
      await loadAll();
    }
  };

  const handleRequestPayout = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    const res = await authFetch('/api/v1/payouts/request', {
      method: 'POST',
      body: JSON.stringify({ amountInr: Number(payoutAmount), payoutMethod }),
    });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Payout request failed.');
    setStatusMsg('Payout request queued for verification.');
    await loadAll();
  };

  const handleRegisterBrand = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) return onRequireSignIn();
    const res = await authFetch('/api/v1/brands', {
      method: 'POST',
      body: JSON.stringify({ name: brandName, description: brandDesc }),
    });
    if (res.ok) {
      setBrandName('');
      setBrandDesc('');
      setStatusMsg('Brand house registered. You can now add products and launch campaigns.');
      await loadAll();
    }
  };

  const handleLaunchCampaign = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    const res = await authFetch('/api/v1/campaigns', {
      method: 'POST',
      body: JSON.stringify({
        title: campTitle,
        description: campDesc,
        budgetInr: Number(campBudget),
      }),
    });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Failed to launch campaign.');
    setCampTitle('');
    setCampDesc('');
    setStatusMsg('Campaign published to Creator Marketplace.');
    await loadAll();
  };

  const handleAddBrandProduct = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    const res = await authFetch('/api/v1/products', {
      method: 'POST',
      body: JSON.stringify({
        name: prodName,
        priceInr: Number(prodPrice),
        category: prodCategory,
      }),
    });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Failed to add product.');
    setProdName('');
    setStatusMsg('Product added to brand catalog.');
  };

  const handleBookStylist = async (serviceId: number) => {
    if (!currentUser) return onRequireSignIn();
    const res = await authFetch('/api/v1/bookings', {
      method: 'POST',
      body: JSON.stringify({ serviceId, scheduledSlot: bookingSlot }),
    });
    if (res.ok) {
      setStatusMsg('Consultation booked and placed in escrow.');
      await loadAll();
    }
  };

  const handleCompleteBooking = async (bookingId: number) => {
    const res = await authFetch(`/api/v1/bookings/${bookingId}/complete`, {
      method: 'POST',
      body: JSON.stringify({ reviewRating: 5, reviewText: 'Insightful wardrobe edit.' }),
    });
    if (res.ok) {
      setStatusMsg('Session completed and stylist payout credited.');
      await loadAll();
    }
  };

  const handleCreateStylistService = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) return onRequireSignIn();
    const res = await authFetch('/api/v1/stylists/services', {
      method: 'POST',
      body: JSON.stringify({
        title: newServiceTitle,
        description: 'Personalized 1-on-1 styling consultation.',
        priceInr: Number(newServicePrice),
      }),
    });
    if (res.ok) {
      setNewServiceTitle('');
      setStatusMsg('Styling package published.');
      await loadAll();
    }
  };

  const handleStartConversation = async (recipientUserId: number) => {
    const res = await authFetch('/api/v1/messages/conversations', {
      method: 'POST',
      body: JSON.stringify({ recipientUserId }),
    });
    const data = await res.json();
    if (res.ok && data.conversation) {
      await loadAll();
      await loadMessages(data.conversation.id);
    }
  };

  const handleSendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeConvId || !msgText.trim()) return;
    const res = await authFetch(`/api/v1/messages/${activeConvId}`, {
      method: 'POST',
      body: JSON.stringify({ content: msgText }),
    });
    const data = await res.json();
    if (res.ok && data.message) {
      setMessagesList((prev) => [...prev, data.message]);
      setMsgText('');
    }
  };

  return (
    <div className="space-y-8">
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4 border-b border-[#E7E2DA] dark:border-zinc-800 pb-6">
        <div>
          <p className="text-xs uppercase tracking-widest text-[#6E6963] dark:text-zinc-400">
            Ecosystem Portals &amp; Ledger
          </p>
          <h2 className="font-editorial text-3xl sm:text-4xl font-semibold mt-1">
            Marketplace, Stylists, Communities &amp; Governance
          </h2>
        </div>

        <div className="inline-flex flex-wrap items-center gap-1 p-1 bg-[#EFEAE2] dark:bg-zinc-900 rounded-lg self-start">
          {(
            [
              { id: 'creator', label: 'Creator Hub' },
              { id: 'brand', label: 'Brand Portal' },
              { id: 'stylists', label: 'Stylist Bookings' },
              { id: 'community', label: 'Communities & Battles' },
              { id: 'messages', label: 'Messages' },
              ...(currentUser?.role === 'admin' || currentUser?.role === 'moderator'
                ? [{ id: 'admin', label: 'Admin Console' }]
                : []),
            ] as Array<{ id: typeof portal; label: string }>
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setPortal(t.id)}
              className={`px-3.5 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 ${
                portal === t.id
                  ? 'bg-white dark:bg-zinc-800 text-[#141312] dark:text-white shadow-xs'
                  : 'text-[#6E6963] dark:text-zinc-400'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {statusMsg && (
        <div className="p-3.5 text-xs border border-emerald-300 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300 rounded-md">
          {statusMsg}
        </div>
      )}
      {errorMsg && (
        <div className="p-3.5 text-xs border border-red-300 dark:border-red-900 bg-red-50 dark:bg-red-950/30 text-red-800 dark:text-red-300 rounded-md">
          {errorMsg}
        </div>
      )}

      {/* CREATOR HUB */}
      {portal === 'creator' && (
        <div className="space-y-8">
          {/* Ledger Metrics Strip */}
          {earnings && (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg">
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">Available Ledger Balance</p>
                <p className="font-mono text-2xl font-semibold tabular-nums mt-1">
                  ₹{earnings.availableBalanceInr.toLocaleString('en-IN')}
                </p>
              </div>
              <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg">
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">Withdrawable Now</p>
                <p className="font-mono text-2xl font-semibold tabular-nums mt-1">
                  ₹{earnings.withdrawableInr.toLocaleString('en-IN')}
                </p>
              </div>
              <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg">
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">Pending Payouts</p>
                <p className="font-mono text-2xl font-semibold tabular-nums mt-1">
                  ₹{earnings.pendingPayoutInr.toLocaleString('en-IN')}
                </p>
              </div>
            </div>
          )}

          {creatorAnalytics && (
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-4">
              {[
                { label: 'Followers', value: creatorAnalytics.followersCount },
                { label: 'Look Impressions', value: creatorAnalytics.totalImpressions },
                { label: 'Engagement Rate', value: `${creatorAnalytics.engagementRatePct}%` },
                { label: 'Affiliate Clicks', value: creatorAnalytics.affiliateClicks },
                { label: 'Affiliate Orders', value: creatorAnalytics.affiliateOrders },
              ].map((m) => (
                <div
                  key={m.label}
                  className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg"
                >
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400">{m.label}</p>
                  <p className="font-mono text-lg font-semibold tabular-nums mt-1">{m.value}</p>
                </div>
              ))}
            </div>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
            <div className="lg:col-span-7 space-y-6">
              <h3 className="font-editorial text-2xl font-semibold">Open Brand Campaigns</h3>
              {campaigns.map((c) => (
                <div
                  key={c.id}
                  className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3"
                >
                  <div className="flex items-center justify-between text-xs text-[#6E6963] dark:text-zinc-400">
                    <span>
                      {c.brandName} · {c.category}
                    </span>
                    <span className="font-mono tabular-nums">
                      Budget: ₹{c.budgetInr.toLocaleString('en-IN')} ({c.platformFeePct}% fee)
                    </span>
                  </div>
                  <h4 className="font-editorial text-xl font-semibold">{c.title}</h4>
                  <p className="text-xs text-[#57524C] dark:text-zinc-300">{c.description}</p>
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                    Deliverables: {c.deliverables} · Min Followers:{' '}
                    {c.minFollowers.toLocaleString('en-IN')}
                  </p>
                </div>
              ))}

              {/* Collaborations */}
              <div className="space-y-3 pt-4">
                <h3 className="font-editorial text-2xl font-semibold">My Collaborations</h3>
                {collaborations.length === 0 ? (
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                    Apply to a campaign on the right to begin a brand partnership.
                  </p>
                ) : (
                  collaborations.map((col) => (
                    <div
                      key={col.id}
                      className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                    >
                      <div>
                        <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                          {col.brandName} · Status: {col.status}
                        </p>
                        <p className="font-semibold text-sm">{col.campaignTitle}</p>
                        <p className="font-mono text-xs tabular-nums">
                          Agreed: ₹{col.agreedAmountInr.toLocaleString('en-IN')}
                        </p>
                      </div>
                      {col.status === 'active' && (
                        <button
                          type="button"
                          onClick={() => handleSubmitDeliverable(col.id)}
                          className="px-3.5 py-2 text-xs font-medium bg-violet-700 text-white rounded-md shrink-0"
                        >
                          Submit Deliverables
                        </button>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>

            <div className="lg:col-span-5 space-y-6">
              {/* Apply form */}
              <form
                onSubmit={handleApplyCampaign}
                className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3"
              >
                <h4 className="font-editorial text-xl font-semibold">Apply to Campaign</h4>
                <select
                  value={applyCampaignId}
                  onChange={(e) => setApplyCampaignId(Number(e.target.value))}
                  className="w-full px-3 py-2 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                >
                  {campaigns.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.title} ({c.brandName})
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  value={applyRate}
                  onChange={(e) => setApplyRate(e.target.value)}
                  placeholder="Proposed Rate (₹)"
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
                <textarea
                  rows={2}
                  required
                  value={applyPitch}
                  onChange={(e) => setApplyPitch(e.target.value)}
                  placeholder="Why your aesthetic fits this collection..."
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
                <button
                  type="submit"
                  className="w-full py-2 text-xs font-medium bg-violet-700 text-white rounded-md"
                >
                  Submit Pitch
                </button>
              </form>

              {/* Affiliate Links */}
              <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3">
                <h4 className="font-editorial text-xl font-semibold">Affiliate Tracking Links</h4>
                {affiliateLinks.length === 0 ? (
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                    Generate affiliate links from any product in Discover to earn configurable commission splits.
                  </p>
                ) : (
                  <div className="space-y-2.5">
                    <div className="flex items-center gap-2">
                      <label className="text-xs shrink-0">Order Value (₹):</label>
                      <input
                        type="number"
                        value={convOrderAmount}
                        onChange={(e) => setConvOrderAmount(e.target.value)}
                        className="w-28 px-2 py-1 text-xs font-mono border border-[#D7D0C5] dark:border-zinc-700 rounded bg-transparent"
                      />
                    </div>
                    {affiliateLinks.map((l) => (
                      <div
                        key={l.id}
                        className="p-3 border border-[#EFEAE2] dark:border-zinc-800 rounded-md space-y-1.5 text-xs"
                      >
                        <div className="flex justify-between font-medium">
                          <span>{l.productName}</span>
                          <span className="font-mono">{l.trackingCode}</span>
                        </div>
                        <div className="flex items-center justify-between text-[#6E6963] dark:text-zinc-400">
                          <span className="tabular-nums">
                            {l.clicksCount} clicks · {l.conversionsCount} orders · {l.creatorSharePct}% split
                          </span>
                          <button
                            type="button"
                            onClick={() => handleRecordAffiliateConversion(l.trackingCode)}
                            className="text-violet-700 dark:text-violet-400 font-medium hover:underline"
                          >
                            Record Order
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Payout Request */}
              {currentUser && (
                <form
                  onSubmit={handleRequestPayout}
                  className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3"
                >
                  <h4 className="font-editorial text-xl font-semibold flex items-center gap-2">
                    <Wallet className="w-4 h-4 text-violet-700 dark:text-violet-400" />
                    Request Ledger Payout
                  </h4>
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="number"
                      min={100}
                      value={payoutAmount}
                      onChange={(e) => setPayoutAmount(e.target.value)}
                      className="px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                    />
                    <input
                      type="text"
                      value={payoutMethod}
                      onChange={(e) => setPayoutMethod(e.target.value)}
                      className="px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                    />
                  </div>
                  <button
                    type="submit"
                    className="w-full py-2 text-xs font-medium border border-violet-700 text-violet-700 dark:text-violet-400 rounded-md hover:bg-violet-50 dark:hover:bg-violet-950/30"
                  >
                    Submit Payout Request
                  </button>
                </form>
              )}
            </div>
          </div>
        </div>
      )}

      {/* BRAND PORTAL */}
      {portal === 'brand' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <div className="lg:col-span-5 space-y-6">
            <form
              onSubmit={handleRegisterBrand}
              className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3"
            >
              <h3 className="font-editorial text-2xl font-semibold flex items-center gap-2">
                <Briefcase className="w-4 h-4" />
                Register Brand House
              </h3>
              <input
                type="text"
                required
                value={brandName}
                onChange={(e) => setBrandName(e.target.value)}
                placeholder="Brand Name (e.g. Vana Loom)"
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <textarea
                rows={2}
                required
                value={brandDesc}
                onChange={(e) => setBrandDesc(e.target.value)}
                placeholder="Brand story, craft focus, and sustainability standards..."
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <button
                type="submit"
                className="w-full py-2 text-xs font-medium bg-violet-700 text-white rounded-md"
              >
                Create Brand Account
              </button>
            </form>

            <form
              onSubmit={handleAddBrandProduct}
              className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3"
            >
              <h4 className="font-editorial text-xl font-semibold">Add Catalog Product</h4>
              <input
                type="text"
                required
                value={prodName}
                onChange={(e) => setProdName(e.target.value)}
                placeholder="Product Name"
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="number"
                  required
                  value={prodPrice}
                  onChange={(e) => setProdPrice(e.target.value)}
                  placeholder="Price (₹)"
                  className="px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
                <input
                  type="text"
                  value={prodCategory}
                  onChange={(e) => setProdCategory(e.target.value)}
                  placeholder="Category"
                  className="px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <button
                type="submit"
                className="w-full py-2 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
              >
                Publish Product
              </button>
            </form>

            <form
              onSubmit={handleLaunchCampaign}
              className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3"
            >
              <h4 className="font-editorial text-xl font-semibold">Launch Creator Campaign</h4>
              <input
                type="text"
                required
                value={campTitle}
                onChange={(e) => setCampTitle(e.target.value)}
                placeholder="Campaign Title"
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <textarea
                rows={2}
                required
                value={campDesc}
                onChange={(e) => setCampDesc(e.target.value)}
                placeholder="Deliverables and styling brief..."
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <input
                type="number"
                required
                value={campBudget}
                onChange={(e) => setCampBudget(e.target.value)}
                placeholder="Total Budget (₹)"
                className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <button
                type="submit"
                className="w-full py-2 text-xs font-medium bg-violet-700 text-white rounded-md"
              >
                Publish Campaign
              </button>
            </form>
          </div>

          <div className="lg:col-span-7 space-y-6">
            {brandAnalytics?.hasBrand && brandAnalytics.metrics && (
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                {[
                  { label: 'Brand Followers', val: brandAnalytics.metrics.followersCount },
                  { label: 'Catalog Items', val: brandAnalytics.metrics.productsCount },
                  { label: 'Merchant Clicks', val: brandAnalytics.metrics.productClicks },
                  {
                    label: 'Campaign Budget',
                    val: `₹${brandAnalytics.metrics.totalBudgetInr.toLocaleString('en-IN')}`,
                  },
                ].map((bm) => (
                  <div
                    key={bm.label}
                    className="p-3.5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg"
                  >
                    <p className="text-[11px] text-[#6E6963] dark:text-zinc-400">{bm.label}</p>
                    <p className="font-mono text-base font-semibold tabular-nums mt-0.5">{bm.val}</p>
                  </div>
                ))}
              </div>
            )}

            <h3 className="font-editorial text-2xl font-semibold">
              Creator Applications &amp; Deliverable Approvals
            </h3>

            {applications.length === 0 && collaborations.length === 0 ? (
              <div className="p-10 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-lg bg-white dark:bg-[#141418]">
                <p className="text-sm text-[#6E6963] dark:text-zinc-400">
                  No applications or active collaborations yet.
                </p>
              </div>
            ) : (
              <div className="space-y-4">
                {applications.map((app) => (
                  <div
                    key={app.id}
                    className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                  >
                    <div>
                      <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                        {app.campaignTitle} · Status: {app.status}
                      </p>
                      <p className="font-semibold text-sm">
                        <button
                          type="button"
                          onClick={() => onSelectUsername?.(app.creatorUsername)}
                          className="hover:text-violet-700 dark:hover:text-violet-400 underline"
                        >
                          {app.creatorName} (@{app.creatorUsername})
                        </button>{' '}
                        — ₹{app.proposedRateInr.toLocaleString('en-IN')}
                      </p>
                      <p className="text-xs text-[#57524C] dark:text-zinc-300 mt-0.5">{app.pitch}</p>
                    </div>
                    {app.status === 'pending' && (
                      <button
                        type="button"
                        onClick={() => handleAcceptApplication(app.id)}
                        className="px-3.5 py-2 text-xs font-medium bg-violet-700 text-white rounded-md shrink-0"
                      >
                        Accept &amp; Fund Escrow
                      </button>
                    )}
                  </div>
                ))}

                {collaborations.map((col) => (
                  <div
                    key={col.id}
                    className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                  >
                    <div>
                      <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                        Collaboration · {col.creatorName} · {col.status}
                      </p>
                      <p className="font-semibold text-sm">{col.campaignTitle}</p>
                      <p className="text-xs font-mono tabular-nums">
                        ₹{col.agreedAmountInr.toLocaleString('en-IN')} ({col.platformFeePct}% fee)
                      </p>
                    </div>
                    {col.status === 'submitted' && (
                      <button
                        type="button"
                        onClick={() => handleApproveDeliverable(col.id)}
                        className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium bg-emerald-700 text-white rounded-md shrink-0"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        Approve &amp; Release Payment
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* STYLIST MARKETPLACE */}
      {portal === 'stylists' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <div className="lg:col-span-7 space-y-6">
            <div className="flex items-center justify-between">
              <h3 className="font-editorial text-2xl font-semibold">Professional Fashion Stylists</h3>
              <input
                type="text"
                value={bookingSlot}
                onChange={(e) => setBookingSlot(e.target.value)}
                className="px-3 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded-md bg-white dark:bg-[#141418]"
                aria-label="Preferred booking slot"
              />
            </div>

            {stylists.map((s) => (
              <div
                key={s.id}
                className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-4"
              >
                <div>
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                    {s.specialty} · {s.experienceYears} yrs exp · {s.ratingAvg}.0/5 ({s.reviewsCount}{' '}
                    reviews)
                  </p>
                  <h4 className="font-editorial text-2xl font-semibold">{s.displayName}</h4>
                  <p className="text-sm text-[#57524C] dark:text-zinc-300 mt-1">{s.bio}</p>
                </div>

                <div className="space-y-2.5 pt-2 border-t border-[#EFEAE2] dark:border-zinc-800">
                  {s.services.map((srv) => (
                    <div
                      key={srv.id}
                      className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 p-3 rounded-md bg-[#FAF8F5] dark:bg-zinc-900"
                    >
                      <div>
                        <p className="text-sm font-medium">{srv.title}</p>
                        <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                          {srv.durationMinutes} min · {srv.deliveryMode.replace('_', ' ')} · ₹
                          {srv.priceInr.toLocaleString('en-IN')}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => handleBookStylist(srv.id)}
                        className="px-3.5 py-1.5 text-xs font-medium bg-violet-700 text-white rounded-md shrink-0"
                      >
                        Book Consultation
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>

          <div className="lg:col-span-5 space-y-6">
            {currentUser && (
              <form
                onSubmit={handleCreateStylistService}
                className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3"
              >
                <h4 className="font-editorial text-xl font-semibold">Offer a Styling Package</h4>
                <input
                  type="text"
                  required
                  value={newServiceTitle}
                  onChange={(e) => setNewServiceTitle(e.target.value)}
                  placeholder="Service Title (e.g. Travel Capsule Edit)"
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
                <input
                  type="number"
                  required
                  value={newServicePrice}
                  onChange={(e) => setNewServicePrice(e.target.value)}
                  placeholder="Price (₹)"
                  className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
                <button
                  type="submit"
                  className="w-full py-2 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
                >
                  Publish Styling Service
                </button>
              </form>
            )}

            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3">
              <h4 className="font-editorial text-xl font-semibold flex items-center gap-2">
                <CalendarCheck className="w-4 h-4 text-violet-700 dark:text-violet-400" />
                My Consultation Bookings
              </h4>
              {bookings.length === 0 ? (
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  No active bookings yet.
                </p>
              ) : (
                bookings.map((b) => (
                  <div
                    key={b.id}
                    className="p-3 border border-[#EFEAE2] dark:border-zinc-800 rounded-md space-y-1.5 text-xs"
                  >
                    <p className="font-semibold">{b.serviceTitle}</p>
                    <p className="text-[#6E6963] dark:text-zinc-400">
                      {b.scheduledSlot} · ₹{b.amountInr.toLocaleString('en-IN')} · {b.status}
                    </p>
                    {b.status === 'confirmed' && (
                      <button
                        type="button"
                        onClick={() => handleCompleteBooking(b.id)}
                        className="text-violet-700 dark:text-violet-400 font-medium hover:underline"
                      >
                        Mark Completed &amp; Leave 5-Star Review
                      </button>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* COMMUNITIES & BATTLES */}
      {portal === 'community' && (
        <CommunityBattlesView
          currentUser={currentUser}
          onRequireSignIn={onRequireSignIn}
          onSelectUsername={onSelectUsername}
        />
      )}

      {/* MESSAGES & NOTIFICATIONS */}
      {portal === 'messages' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
          <div className="lg:col-span-4 space-y-4">
            <h3 className="font-editorial text-2xl font-semibold">Direct Messages</h3>
            <div className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-2">
              <p className="text-xs font-medium text-[#6E6963] dark:text-zinc-400">
                Start Conversation
              </p>
              <div className="flex flex-wrap gap-1.5">
                {directoryUsers.slice(0, 6).map((u) => (
                  <button
                    key={u.id}
                    type="button"
                    onClick={() => handleStartConversation(u.id)}
                    className="px-2.5 py-1 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded hover:bg-[#FAF8F5] dark:hover:bg-zinc-900"
                  >
                    {u.displayName}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              {conversations.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => loadMessages(c.id)}
                  className={`w-full text-left p-3 rounded-lg border text-sm ${
                    activeConvId === c.id
                      ? 'border-violet-700 bg-violet-50/40 dark:bg-violet-950/20'
                      : 'border-[#E7E2DA] dark:border-zinc-800 bg-white dark:bg-[#141418]'
                  }`}
                >
                  {c.title}
                </button>
              ))}
            </div>
          </div>

          <div className="lg:col-span-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg p-5 flex flex-col min-h-[360px]">
            <h4 className="font-editorial text-xl font-semibold pb-3 border-b border-[#EFEAE2] dark:border-zinc-800 flex items-center gap-2">
              <MessageSquare className="w-4 h-4" />
              Conversation Thread
            </h4>
            <div className="flex-1 py-4 space-y-3 overflow-y-auto max-h-72">
              {messagesList.length === 0 ? (
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  Select a conversation or start one from the member list.
                </p>
              ) : (
                messagesList.map((m) => (
                  <div key={m.id} className="text-xs space-y-0.5">
                    <span className="font-semibold">{m.senderName}: </span>
                    <span>{m.content}</span>
                  </div>
                ))
              )}
            </div>
            {activeConvId > 0 && (
              <form onSubmit={handleSendMessage} className="flex gap-2 pt-3 border-t border-[#EFEAE2] dark:border-zinc-800">
                <input
                  type="text"
                  value={msgText}
                  onChange={(e) => setMsgText(e.target.value)}
                  placeholder="Write a message..."
                  className="flex-1 px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
                <button
                  type="submit"
                  className="px-4 py-2 text-xs font-medium bg-violet-700 text-white rounded-md inline-flex items-center gap-1"
                >
                  <Send className="w-3.5 h-3.5" />
                  Send
                </button>
              </form>
            )}
          </div>

          <div className="lg:col-span-3 space-y-3">
            <div className="flex items-center justify-between">
              <h4 className="font-editorial text-xl font-semibold">Notifications</h4>
              {notificationsList.some((n) => !n.isRead) && (
                <button
                  type="button"
                  onClick={async () => {
                    await authFetch('/api/v1/notifications/read-all', { method: 'POST' });
                    setNotificationsList((prev) => prev.map((n) => ({ ...n, isRead: true })));
                  }}
                  className="text-xs text-violet-700 dark:text-violet-400 hover:underline"
                >
                  Mark all read
                </button>
              )}
            </div>
            {notificationsList.length === 0 ? (
              <p className="text-xs text-[#6E6963] dark:text-zinc-400">All caught up.</p>
            ) : (
              notificationsList.slice(0, 8).map((n) => (
                <div
                  key={n.id}
                  className={`p-3 border rounded-lg text-xs space-y-0.5 ${
                    n.isRead
                      ? 'bg-white dark:bg-[#141418] border-[#E7E2DA] dark:border-zinc-800'
                      : 'bg-violet-50/40 dark:bg-violet-950/20 border-violet-300 dark:border-violet-800'
                  }`}
                >
                  <p className="font-semibold">{n.title}</p>
                  <p className="text-[#57524C] dark:text-zinc-400">{n.body}</p>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* ADMIN CONSOLE */}
      {portal === 'admin' && (
        <div className="space-y-8">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <ShieldCheck className="w-4 h-4 text-violet-700 dark:text-violet-400" />
            Platform Administration &amp; Financial Ledger Governance
          </div>

          {adminOverview && (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                {[
                  { label: 'Total Users', val: adminOverview.metrics.totalUsers },
                  { label: 'Published Looks', val: adminOverview.metrics.totalPosts },
                  { label: 'Active Campaigns', val: adminOverview.metrics.activeCampaigns },
                  {
                    label: 'Platform Revenue (INR)',
                    val: `₹${(adminOverview.metrics.totalPlatformRevenueInr || 0).toLocaleString('en-IN')}`,
                  },
                ].map((kpi) => (
                  <div
                    key={kpi.label}
                    className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg"
                  >
                    <p className="text-xs text-[#6E6963] dark:text-zinc-400">{kpi.label}</p>
                    <p className="font-mono text-xl font-semibold tabular-nums mt-1">{kpi.val}</p>
                  </div>
                ))}
              </div>

              {/* Revenue Breakdown SVG Chart */}
              <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3">
                <h4 className="font-editorial text-xl font-semibold">Revenue by Stream (Ledger Verified)</h4>
                <div className="space-y-2.5">
                  {Object.entries(adminOverview.revenueBySource).map(([source, amount]) => {
                    const max = Math.max(
                      1,
                      ...Object.values(adminOverview.revenueBySource),
                    );
                    const pct = Math.round((amount / max) * 100);
                    return (
                      <div key={source} className="space-y-1 text-xs">
                        <div className="flex justify-between">
                          <span className="capitalize">{source.replace('_', ' ')}</span>
                          <span className="font-mono tabular-nums">
                            ₹{amount.toLocaleString('en-IN')}
                          </span>
                        </div>
                        <div className="h-2 bg-[#EFEAE2] dark:bg-zinc-800 rounded-full overflow-hidden">
                          <div
                            className="h-full bg-violet-700"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Verification Requests */}
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3">
              <h4 className="font-editorial text-xl font-semibold">Verification Queue</h4>
              {adminVerifs.length === 0 ? (
                <p className="text-xs text-[#6E6963]">No verification requests.</p>
              ) : (
                adminVerifs.map((v) => (
                  <div
                    key={v.id}
                    className="p-3 border border-[#EFEAE2] dark:border-zinc-800 rounded flex items-center justify-between text-xs gap-2"
                  >
                    <div>
                      <p className="font-semibold">
                        {v.userName} → {v.targetRole}
                      </p>
                      <p className="text-[#6E6963]">
                        {v.businessName} · Status: {v.status}
                      </p>
                    </div>
                    {v.status === 'pending' && (
                      <div className="flex gap-1.5">
                        <button
                          type="button"
                          onClick={async () => {
                            await authFetch(`/api/v1/admin/verifications/${v.id}/decide`, {
                              method: 'POST',
                              body: JSON.stringify({ decision: 'approved' }),
                            });
                            await loadAll();
                          }}
                          className="px-2.5 py-1 bg-emerald-700 text-white rounded"
                        >
                          Approve
                        </button>
                        <button
                          type="button"
                          onClick={async () => {
                            await authFetch(`/api/v1/admin/verifications/${v.id}/decide`, {
                              method: 'POST',
                              body: JSON.stringify({ decision: 'rejected' }),
                            });
                            await loadAll();
                          }}
                          className="px-2.5 py-1 border border-[#D7D0C5] rounded"
                        >
                          Reject
                        </button>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>

            {/* Payout Queue */}
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3">
              <h4 className="font-editorial text-xl font-semibold">Payout Disbursements</h4>
              {adminPayouts.length === 0 ? (
                <p className="text-xs text-[#6E6963]">No payout requests.</p>
              ) : (
                adminPayouts.map((p) => (
                  <div
                    key={p.id}
                    className="p-3 border border-[#EFEAE2] dark:border-zinc-800 rounded flex items-center justify-between text-xs"
                  >
                    <div>
                      <p className="font-semibold">
                        {p.displayName} · ₹{p.amountInr.toLocaleString('en-IN')}
                      </p>
                      <p className="text-[#6E6963]">
                        {p.payoutMethod} · {p.status}
                      </p>
                    </div>
                    {p.status === 'pending' && (
                      <button
                        type="button"
                        onClick={async () => {
                          await authFetch(`/api/v1/admin/payouts/${p.id}/process`, {
                            method: 'POST',
                            body: JSON.stringify({ action: 'paid' }),
                          });
                          await loadAll();
                        }}
                        className="px-3 py-1 bg-violet-700 text-white rounded"
                      >
                        Mark Paid
                      </button>
                    )}
                  </div>
                ))
              )}
            </div>

            {/* Configurable Commission Settings */}
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3">
              <h4 className="font-editorial text-xl font-semibold">Configurable Commission Rates</h4>
              {platformSettings.map((s) => (
                <div key={s.key} className="flex items-center justify-between gap-3 text-xs">
                  <div className="min-w-0">
                    <p className="font-mono font-medium truncate">{s.key}</p>
                    <p className="text-[#6E6963] truncate">{s.description}</p>
                  </div>
                  <input
                    type="text"
                    defaultValue={s.value}
                    onBlur={async (e) => {
                      if (e.target.value !== s.value) {
                        await authFetch('/api/v1/admin/settings', {
                          method: 'PUT',
                          body: JSON.stringify({ key: s.key, value: e.target.value }),
                        });
                        setStatusMsg(`Updated ${s.key} = ${e.target.value}`);
                      }
                    }}
                    className="w-20 px-2 py-1 text-right font-mono border border-[#D7D0C5] dark:border-zinc-700 rounded bg-transparent"
                  />
                </div>
              ))}
            </div>

            {/* Moderation Reports */}
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3">
              <h4 className="font-editorial text-xl font-semibold">Moderation Reports</h4>
              {adminReports.length === 0 ? (
                <p className="text-xs text-[#6E6963]">No open reports.</p>
              ) : (
                adminReports.map((r) => (
                  <div
                    key={r.id}
                    className="p-3 border border-[#EFEAE2] dark:border-zinc-800 rounded flex items-center justify-between text-xs gap-2"
                  >
                    <div>
                      <p className="font-semibold">
                        {r.targetType} #{r.targetId} · {r.status}
                      </p>
                      <p className="text-[#6E6963]">{r.reason}</p>
                    </div>
                    {r.status === 'open' && (
                      <button
                        type="button"
                        onClick={async () => {
                          await authFetch(`/api/v1/admin/reports/${r.id}/resolve`, {
                            method: 'POST',
                            body: JSON.stringify({ status: 'resolved', removeTargetPost: true }),
                          });
                          await loadAll();
                        }}
                        className="px-2.5 py-1 bg-red-600 text-white rounded shrink-0"
                      >
                        Remove &amp; Resolve
                      </button>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>

          {/* User RBAC Table */}
          {adminUsers.length > 0 && (
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg overflow-x-auto">
              <h4 className="font-editorial text-xl font-semibold mb-3">User RBAC Directory</h4>
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#E7E2DA] dark:border-zinc-800 text-[#6E6963]">
                    <th className="py-2 pr-4">User</th>
                    <th className="py-2 pr-4">Email</th>
                    <th className="py-2 pr-4">Role</th>
                    <th className="py-2 pr-4">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {adminUsers.map((u) => (
                    <tr
                      key={u.id}
                      className="border-b border-[#EFEAE2] dark:border-zinc-900 last:border-none"
                    >
                      <td className="py-2.5 pr-4 font-medium">
                        {u.displayName} (@{u.username})
                      </td>
                      <td className="py-2.5 pr-4 text-[#6E6963]">{u.email}</td>
                      <td className="py-2.5 pr-4">
                        <select
                          value={u.role}
                          onChange={async (e) => {
                            await authFetch(`/api/v1/admin/users/${u.id}`, {
                              method: 'PATCH',
                              body: JSON.stringify({ role: e.target.value }),
                            });
                            await loadAll();
                          }}
                          className="px-2 py-1 border border-[#D7D0C5] dark:border-zinc-700 rounded bg-transparent"
                        >
                          {['user', 'creator', 'brand', 'stylist', 'agency', 'moderator', 'admin'].map(
                            (r) => (
                              <option key={r} value={r}>
                                {r}
                              </option>
                            ),
                          )}
                        </select>
                      </td>
                      <td className="py-2.5 pr-4">
                        <button
                          type="button"
                          onClick={async () => {
                            await authFetch(`/api/v1/admin/users/${u.id}`, {
                              method: 'PATCH',
                              body: JSON.stringify({ isSuspended: !u.isSuspended }),
                            });
                            await loadAll();
                          }}
                          className="text-violet-700 dark:text-violet-400 hover:underline"
                        >
                          {u.isSuspended ? 'Suspended (Restore)' : 'Active (Suspend)'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
