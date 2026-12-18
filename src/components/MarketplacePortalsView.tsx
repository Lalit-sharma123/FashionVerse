import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  Briefcase,
  CalendarCheck,
  CheckCircle2,
  Download,
  FileText,
  Megaphone,
  Scissors,
  Sparkles,
  Users,
  X,
  ChevronDown,
  Package,
  MessageSquare,
  Search,
  Send,
  ShieldCheck,
  Tag,
  TicketCheck,
  Wallet,
} from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/auth.ts';
import type {
  AdCampaign,
  AgencyClient,
  BrandItem,
  CampaignItem,
  CouponItem,
  Product,
  SupportTicket,
  UserProfile,
} from '../types/fashionverse.ts';
import { CommunityBattlesView } from './CommunityBattlesView.tsx';
import { BrandFitDashboard } from './BrandFitDashboard.tsx';
import { ListingAssistant } from './ListingAssistant.tsx';
import { AdminFitModels } from './AdminFitModels.tsx';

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

  /** Admin write: reports the server's error instead of failing silently. Returns false on failure. */
  const adminAction = async (url: string, init: RequestInit): Promise<boolean> => {
    try {
      const res = await authFetch(url, init);
      if (res.ok) return true;
      const data = await res.json().catch(() => ({}));
      setStatusMsg(data.error || (res.status === 403 ? 'Only admins can do that.' : 'That action failed. Please try again.'));
    } catch {
      setStatusMsg('Network error. Please try again.');
    }
    return false;
  };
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
    brand?: BrandItem;
    managedBrands?: BrandItem[];
    campaigns?: CampaignItem[];
    metrics: {
      followersCount: number;
      productsCount: number;
      productClicks: number;
      activeCampaignsCount: number;
      totalBudgetInr: number;
      totalSpentInr?: number;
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
      contractTerms?: string;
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
      counterOfferInr?: number | null;
      negotiationNotes?: string;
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

  // Campaign Application form
  const [applyCampaignId, setApplyCampaignId] = useState<number>(0);
  const [applyPitch, setApplyPitch] = useState('');
  const [applyRate, setApplyRate] = useState('18000');

  const [invitations, setInvitations] = useState<
    Array<{
      id: number;
      campaignId: number;
      campaignTitle: string;
      brandId: number;
      brandName: string;
      creatorId: number;
      creatorName: string;
      creatorUsername: string;
      message: string;
      offeredRateInr: number;
      status: string;
    }>
  >([]);
  const [disputeCollabId, setDisputeCollabId] = useState<number | null>(null);
  const [disputeReason, setDisputeReason] = useState('');

  // Creator Media Kit Editor, Negotiation & Contract Terms
  const [creatorKitNiche, setCreatorKitNiche] = useState('Editorial & Streetwear');
  const [creatorKitAudience, setCreatorKitAudience] = useState('25000');
  const [creatorKitEng, setCreatorKitEng] = useState('4.8');
  const [creatorKitRate, setCreatorKitRate] = useState('15000');
  const [creatorKitAvail, setCreatorKitAvail] = useState<'available' | 'limited' | 'booked'>('available');
  const [creatorKitSummary, setCreatorKitSummary] = useState('');

  const [counterAppId, setCounterAppId] = useState<number | null>(null);
  const [counterRateInr, setCounterRateInr] = useState('');
  const [counterNotes, setCounterNotes] = useState('');
  const [editingContractId, setEditingContractId] = useState<number | null>(null);
  const [contractTermsDraft, setContractTermsDraft] = useState('');

  // Brand Creation, Agency Roster, Sponsored Ads & Inventory
  const [brandsList, setBrandsList] = useState<BrandItem[]>([]);
  const [agencyClients, setAgencyClients] = useState<AgencyClient[]>([]);
  const [selectedBrandId, setSelectedBrandId] = useState<number>(0);
  const [agNewBrandName, setAgNewBrandName] = useState('');
  const [agNewBrandCat, setAgNewBrandCat] = useState('Luxury');
  const [agRetainerInr, setAgRetainerInr] = useState('45000');
  const [agNotes, setAgNotes] = useState('');

  const [adsList, setAdsList] = useState<AdCampaign[]>([]);
  const [adTitle, setAdTitle] = useState('');
  const [adTargetType, setAdTargetType] = useState<'post' | 'product'>('post');
  const [adTargetId, setAdTargetId] = useState<number>(0);
  const [adBudgetInr, setAdBudgetInr] = useState('2500');

  const [catalogProducts, setCatalogProducts] = useState<Product[]>([]);
  const [creatorsList, setCreatorsList] = useState<
    Array<{ userId: number; displayName: string; username: string }>
  >([]);
  const [inviteCampaignId, setInviteCampaignId] = useState<number>(0);
  const [inviteCreatorId, setInviteCreatorId] = useState<number>(0);
  const [inviteRate, setInviteRate] = useState('20000');
  const [inviteMessage, setInviteMessage] = useState('');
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
      availabilitySlots?: string[];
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
      clientUserId: number;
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
  const [stylistSlotsInput, setStylistSlotsInput] = useState(
    'Saturday 11:00 AM IST, Sunday 4:00 PM IST, Wednesday 6:30 PM IST',
  );

  // Messaging & Notifications
  const [conversations, setConversations] = useState<Array<{ id: number; title: string }>>([]);
  const [directoryUsers, setDirectoryUsers] = useState<
    Array<{ id: number; displayName: string; username: string; role: string }>
  >([]);
  const [activeConvId, setActiveConvId] = useState<number>(0);
  const [messagesList, setMessagesList] = useState<
    Array<{
      id: number;
      senderName: string;
      content: string;
      createdAt: string;
      sharedPost?: { id: number; title: string; imageUrl: string } | null;
      sharedProduct?: { id: number; name: string; priceInr: number; imageUrl: string } | null;
    }>
  >([]);
  const [msgText, setMsgText] = useState('');
  const [msgSearch, setMsgSearch] = useState('');
  const [sharePosts, setSharePosts] = useState<Array<{ id: number; title: string }>>([]);
  const [shareSelection, setShareSelection] = useState('');
  const [notificationsList, setNotificationsList] = useState<
    Array<{ id: number; title: string; body: string; isRead: boolean; createdAt: string }>
  >([]);

  // Admin Console
  const [adminOverview, setAdminOverview] = useState<{
    metrics: Record<string, number>;
    revenueBySource: Record<string, number>;
  } | null>(null);
  const [adminUsers, setAdminUsers] = useState<UserProfile[]>([]);
  const [adminUserSearch, setAdminUserSearch] = useState('');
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
  const [adminDisputes, setAdminDisputes] = useState<
    Array<{
      id: number;
      collaborationId: number;
      reason: string;
      status: string;
      outcome: string | null;
      campaignTitle: string;
      brandName: string;
      agreedAmountInr: number;
      raisedByName: string;
    }>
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
  const [adminAuditLogs, setAdminAuditLogs] = useState<
    Array<{ id: number; action: string; entityType: string; entityId: string; createdAt: string }>
  >([]);
  const [adminTickets, setAdminTickets] = useState<SupportTicket[]>([]);
  const [ticketReplyDrafts, setTicketReplyDrafts] = useState<Record<number, string>>({});
  const [adminCoupons, setAdminCoupons] = useState<CouponItem[]>([]);
  const [newCouponCode, setNewCouponCode] = useState('');
  const [newCouponDesc, setNewCouponDesc] = useState('');
  const [newCouponType, setNewCouponType] = useState<'percent' | 'flat'>('percent');
  const [newCouponVal, setNewCouponVal] = useState('15');
  const [adminAds, setAdminAds] = useState<AdCampaign[]>([]);
  const [announcementDraft, setAnnouncementDraft] = useState('');

  const loadAll = async () => {
    setErrorMsg('');
    const [campRes, stylRes, brandRes, prodRes, creRes, feedRes] = await Promise.all([
      optionalAuthFetch('/api/v1/campaigns'),
      fetch('/api/v1/stylists'),
      optionalAuthFetch('/api/v1/brands'),
      optionalAuthFetch('/api/v1/products'),
      optionalAuthFetch('/api/v1/creators'),
      optionalAuthFetch('/api/v1/feed?limit=15'),
    ]);
    const [cData, sData, bData, pData, crData, fData] = await Promise.all([
      campRes.json(),
      stylRes.json(),
      brandRes.json(),
      prodRes.json(),
      creRes.json(),
      feedRes.json(),
    ]);
    setCampaigns(cData.campaigns || []);
    setStylists(sData.stylists || []);
    setBrandsList(bData.brands || []);
    setCatalogProducts(pData.products || []);
    setCreatorsList(crData.creators || []);
    setSharePosts((fData.posts || []).map((p: { id: number; title: string }) => ({ id: p.id, title: p.title })));
    if (fData.posts?.[0] && !adTargetId) setAdTargetId(fData.posts[0].id);
    if (cData.campaigns?.[0] && !applyCampaignId) setApplyCampaignId(cData.campaigns[0].id);
    if (cData.campaigns?.[0] && !inviteCampaignId) setInviteCampaignId(cData.campaigns[0].id);
    if (crData.creators?.[0] && !inviteCreatorId) setInviteCreatorId(crData.creators[0].userId);

    if (!currentUser) return;

    const brandQuery = selectedBrandId ? `?brandId=${selectedBrandId}` : '';
    const [
      collabRes,
      invRes,
      earnRes,
      affRes,
      bookRes,
      convRes,
      notifRes,
      cAnaRes,
      bAnaRes,
      creMeRes,
      agRes,
      adsRes,
    ] = await Promise.all([
      authFetch('/api/v1/collaborations'),
      authFetch('/api/v1/invitations'),
      authFetch('/api/v1/earnings'),
      authFetch('/api/v1/affiliates'),
      authFetch('/api/v1/bookings'),
      authFetch('/api/v1/messages/conversations'),
      authFetch('/api/v1/notifications'),
      authFetch('/api/v1/analytics/creator'),
      authFetch(`/api/v1/analytics/brand${brandQuery}`),
      authFetch('/api/v1/creators/me'),
      authFetch('/api/v1/agency/clients'),
      authFetch('/api/v1/ads'),
    ]);
    // A failed or non-JSON response must not take down the whole hub: treat it as empty.
    const safeJson = (r: Response) => (r.ok ? r.json().catch(() => ({})) : Promise.resolve({}));
    const [co, inv, ea, af, bk, cv, nf, ca, ba, cm, ag, ad] = await Promise.all([
      safeJson(collabRes),
      safeJson(invRes),
      safeJson(earnRes),
      safeJson(affRes),
      safeJson(bookRes),
      safeJson(convRes),
      safeJson(notifRes),
      safeJson(cAnaRes),
      safeJson(bAnaRes),
      safeJson(creMeRes),
      safeJson(agRes),
      safeJson(adsRes),
    ]);
    setCollaborations(co.collaborations || []);
    setApplications(co.applications || []);
    setInvitations(inv.invitations || []);
    if (earnRes.ok) setEarnings(ea);
    setAffiliateLinks(af.links || []);
    setBookings(bk.bookings || []);
    setConversations(cv.conversations || []);
    setDirectoryUsers(cv.directory || []);
    setNotificationsList(nf.notifications || []);
    if (cAnaRes.ok) setCreatorAnalytics(ca);
    if (bAnaRes.ok) {
      setBrandAnalytics(ba);
      if (ba.brand?.id && !selectedBrandId) setSelectedBrandId(ba.brand.id);
    }
    if (creMeRes.ok && cm.creatorProfile) {
      setCreatorKitNiche(cm.creatorProfile.niche || '');
      setCreatorKitAudience(String(cm.creatorProfile.audienceSize ?? 25000));
      setCreatorKitEng(String(cm.creatorProfile.engagementRatePct ?? 4.8));
      setCreatorKitRate(String(cm.creatorProfile.ratePerPostInr ?? 15000));
      setCreatorKitAvail(cm.creatorProfile.availabilityStatus || 'available');
      setCreatorKitSummary(cm.creatorProfile.mediaKitSummary || '');
    }
    if (agRes.ok) setAgencyClients(ag.clients || []);
    if (adsRes.ok) setAdsList(ad.ads || []);

    if (currentUser.role === 'admin' || currentUser.role === 'moderator') {
      const [ov, vr, rp, dp, tk, aAds] = await Promise.all([
        authFetch('/api/v1/admin/overview'),
        authFetch('/api/v1/admin/verifications'),
        authFetch('/api/v1/admin/reports'),
        authFetch('/api/v1/admin/disputes'),
        authFetch('/api/v1/admin/tickets'),
        authFetch('/api/v1/admin/ads'),
      ]);
      if (ov.ok) setAdminOverview(await ov.json());
      if (vr.ok) setAdminVerifs((await vr.json()).verifications || []);
      if (rp.ok) setAdminReports((await rp.json()).reports || []);
      if (dp.ok) setAdminDisputes((await dp.json()).disputes || []);
      if (tk.ok) setAdminTickets((await tk.json()).tickets || []);
      if (aAds.ok) setAdminAds((await aAds.json()).ads || []);

      if (currentUser.role === 'admin') {
        const [us, py, st, cp] = await Promise.all([
          authFetch('/api/v1/admin/users'),
          authFetch('/api/v1/admin/payouts'),
          authFetch('/api/v1/admin/settings'),
          authFetch('/api/v1/admin/coupons'),
        ]);
        if (us.ok) setAdminUsers((await us.json()).users || []);
        if (py.ok) setAdminPayouts((await py.json()).payouts || []);
        if (cp.ok) setAdminCoupons((await cp.json()).coupons || []);
        if (st.ok) {
          const stData = await st.json();
          const settingsRows: Array<{ key: string; value: string; description: string }> =
            stData.settings || [];
          setPlatformSettings(settingsRows);
          setAdminAuditLogs(stData.auditLogs || []);
          const ann = settingsRows.find((r) => r.key === 'platform_announcement');
          if (ann) setAnnouncementDraft(ann.value);
        }
      }
    }
  };

  useEffect(() => {
    void loadAll();
  }, [currentUser?.id, currentUser?.role, selectedBrandId]);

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

  const loadMessages = async (convId: number, queryOverride?: string) => {
    setActiveConvId(convId);
    const q = queryOverride !== undefined ? queryOverride : msgSearch;
    const res = await authFetch(`/api/v1/messages/${convId}?q=${encodeURIComponent(q)}`);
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
    await loadAll();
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
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return setErrorMsg(data.error || 'Could not complete the booking.');
    setStatusMsg('Session completed and stylist payout credited.');
    await loadAll();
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
    if (!activeConvId || (!msgText.trim() && !shareSelection)) return;
    const [shareKind, shareIdStr] = shareSelection ? shareSelection.split(':') : ['', ''];
    const res = await authFetch(`/api/v1/messages/${activeConvId}`, {
      method: 'POST',
      body: JSON.stringify({
        content: msgText,
        sharedPostId: shareKind === 'post' ? Number(shareIdStr) : undefined,
        sharedProductId: shareKind === 'product' ? Number(shareIdStr) : undefined,
      }),
    });
    const data = await res.json();
    if (res.ok && data.message) {
      setMsgText('');
      setShareSelection('');
      await loadMessages(activeConvId);
    }
  };

  const handleRespondInvitation = async (id: number, action: 'accepted' | 'declined') => {
    setErrorMsg('');
    const res = await authFetch(`/api/v1/invitations/${id}/respond`, {
      method: 'POST',
      body: JSON.stringify({ action }),
    });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Could not respond to invitation.');
    setStatusMsg(action === 'accepted' ? 'Invitation accepted & escrow funded.' : 'Invitation declined.');
    await loadAll();
  };

  const handleInviteCreator = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inviteCampaignId || !inviteCreatorId) return;
    setErrorMsg('');
    const res = await authFetch(`/api/v1/campaigns/${inviteCampaignId}/invite`, {
      method: 'POST',
      body: JSON.stringify({
        creatorId: inviteCreatorId,
        offeredRateInr: Number(inviteRate),
        message: inviteMessage,
      }),
    });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Could not send invitation.');
    setInviteMessage('');
    setStatusMsg('Direct campaign invitation sent to creator.');
    await loadAll();
  };

  const handleRaiseDispute = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!disputeCollabId || !disputeReason.trim()) return;
    setErrorMsg('');
    const res = await authFetch(`/api/v1/collaborations/${disputeCollabId}/dispute`, {
      method: 'POST',
      body: JSON.stringify({ reason: disputeReason }),
    });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Could not open dispute.');
    setDisputeCollabId(null);
    setDisputeReason('');
    setStatusMsg('Dispute logged and escalated to Admin Console.');
    await loadAll();
  };

  const handleCancelCollaboration = async (collabId: number) => {
    setErrorMsg('');
    const res = await authFetch(`/api/v1/collaborations/${collabId}/cancel`, { method: 'POST' });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Could not cancel collaboration.');
    setStatusMsg('Collaboration cancelled and escrow returned to brand ledger.');
    await loadAll();
  };

  const handleToggleProductStock = async (product: Product) => {
    const res = await authFetch(`/api/v1/products/${product.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ inStock: !product.inStock }),
    });
    if (res.ok) {
      setCatalogProducts((prev) =>
        prev.map((p) => (p.id === product.id ? { ...p, inStock: !p.inStock } : p)),
      );
      setStatusMsg(`Updated stock for "${product.name}".`);
    }
  };

  const handleCancelBooking = async (bookingId: number) => {
    const res = await authFetch(`/api/v1/bookings/${bookingId}/cancel`, { method: 'POST' });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Could not cancel booking.');
    setStatusMsg('Booking cancelled and escrow refunded.');
    await loadAll();
  };

  const handleDownloadMediaKit = () => {
    const payload = {
      exportedAt: new Date().toISOString(),
      creator: currentUser
        ? {
            displayName: currentUser.displayName,
            username: currentUser.username,
            role: currentUser.role,
            location: currentUser.location,
          }
        : null,
      analytics: creatorAnalytics,
      earningsSummary: earnings
        ? {
            availableBalanceInr: earnings.availableBalanceInr,
            withdrawableInr: earnings.withdrawableInr,
            pendingPayoutInr: earnings.pendingPayoutInr,
          }
        : null,
      affiliateLinks,
      collaborationsCount: collaborations.length,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `fashionverse-media-kit-${currentUser?.username || 'creator'}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleSaveCreatorMediaKit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    const res = await authFetch('/api/v1/creators/me', {
      method: 'PUT',
      body: JSON.stringify({
        niche: creatorKitNiche,
        audienceSize: Number(creatorKitAudience || 1000),
        engagementRatePct: Number(creatorKitEng || 4),
        ratePerPostInr: Number(creatorKitRate || 10000),
        availabilityStatus: creatorKitAvail,
        mediaKitSummary: creatorKitSummary,
      }),
    });
    if (!res.ok) {
      const d = await res.json();
      return setErrorMsg(d.error || 'Could not save creator media kit.');
    }
    setStatusMsg('Creator Media Kit & rate card updated.');
    await loadAll();
  };

  const handleSendCounterOffer = async (e: React.FormEvent, appId: number) => {
    e.preventDefault();
    setErrorMsg('');
    const res = await authFetch(`/api/v1/applications/${appId}/counter`, {
      method: 'POST',
      body: JSON.stringify({
        counterOfferInr: Number(counterRateInr),
        negotiationNotes: counterNotes,
      }),
    });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Counter-offer failed.');
    setCounterAppId(null);
    setCounterRateInr('');
    setCounterNotes('');
    setStatusMsg('Counter-offer sent to creator.');
    await loadAll();
  };

  const handleSaveContractTerms = async (e: React.FormEvent, collabId: number) => {
    e.preventDefault();
    setErrorMsg('');
    const res = await authFetch(`/api/v1/collaborations/${collabId}/contract`, {
      method: 'PUT',
      body: JSON.stringify({ contractTerms: contractTermsDraft }),
    });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Could not save contract terms.');
    setEditingContractId(null);
    setStatusMsg('Collaboration contract terms updated.');
    await loadAll();
  };

  const handleAddAgencyClient = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    const res = await authFetch('/api/v1/agency/clients', {
      method: 'POST',
      body: JSON.stringify({
        newBrandName: agNewBrandName,
        newBrandCategory: agNewBrandCat,
        retainerInr: Number(agRetainerInr || 35000),
        notes: agNotes,
      }),
    });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Could not add agency client.');
    setAgNewBrandName('');
    setAgNotes('');
    setStatusMsg('Client fashion house added to Agency roster.');
    await loadAll();
  };

  const handleExportBrandCsv = async () => {
    const res = await authFetch('/api/v1/analytics/brand/export');
    if (!res.ok) return setErrorMsg('Could not export campaign analytics CSV.');
    const csv = await res.text();
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'fashionverse-campaign-analytics.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCreateAdCampaign = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    const res = await authFetch('/api/v1/ads', {
      method: 'POST',
      body: JSON.stringify({
        title: adTitle,
        targetType: adTargetType,
        targetId: adTargetId || (adTargetType === 'post' ? sharePosts[0]?.id : catalogProducts[0]?.id) || 1,
        budgetInr: Number(adBudgetInr || 2500),
        brandId: selectedBrandId || undefined,
      }),
    });
    const data = await res.json();
    if (!res.ok) return setErrorMsg(data.error || 'Could not launch sponsored ad.');
    setAdTitle('');
    setStatusMsg(`Sponsored campaign "${data.ad.title}" launched & ledger debited.`);
    await loadAll();
  };

  const handleToggleAdStatus = async (ad: AdCampaign) => {
    const next = ad.status === 'active' ? 'paused' : 'active';
    const res = await authFetch(`/api/v1/ads/${ad.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ status: next }),
    });
    if (res.ok) {
      setAdsList((prev) => prev.map((a) => (a.id === ad.id ? { ...a, status: next } : a)));
      setStatusMsg(`Campaign "${ad.title}" ${next}.`);
    }
  };

  const handleSaveStylistSlots = async (e: React.FormEvent) => {
    e.preventDefault();
    const slots = stylistSlotsInput
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const res = await authFetch('/api/v1/stylists/me/availability', {
      method: 'PUT',
      body: JSON.stringify({ availabilitySlots: slots }),
    });
    if (res.ok) {
      setStatusMsg('Stylist consultation availability slots updated.');
      await loadAll();
    }
  };

  const portalTabs: Array<{ id: typeof portal; label: string; title: string; blurb: string; icon: typeof Sparkles }> = [
    { id: 'creator', label: 'Creators', title: 'Creator Hub', blurb: 'Pitch brand campaigns, track affiliate earnings and keep your media kit current.', icon: Sparkles },
    { id: 'brand', label: 'Brands', title: 'Brand & Agency Portal', blurb: 'Run your catalogue, launch creator campaigns and see how your products perform.', icon: Briefcase },
    { id: 'stylists', label: 'Stylists', title: 'Stylist Bookings', blurb: 'Book 1-on-1 sessions with professional stylists, or offer your own packages.', icon: Scissors },
    { id: 'community', label: 'Community', title: 'Communities & Battles', blurb: 'Join style challenges, vote in outfit battles and talk shop with people who share your taste.', icon: Users },
    { id: 'messages', label: 'Inbox', title: 'Messages', blurb: 'Negotiate collaborations and bookings with brands, creators and stylists.', icon: MessageSquare },
    ...(currentUser?.role === 'admin' || currentUser?.role === 'moderator'
      ? [{ id: 'admin' as const, label: 'Admin', title: 'Admin Console', blurb: 'Moderate reports, manage users and review platform health.', icon: ShieldCheck }]
      : []),
  ];
  const activeTab = portalTabs.find((t) => t.id === portal) ?? portalTabs[0];

  return (
    <div className="space-y-6 sm:space-y-8">
      <header className="space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-violet-700 dark:text-violet-400">
              Marketplace
            </p>
            <h2 className="font-editorial text-3xl sm:text-[2.6rem] leading-tight font-semibold mt-1">
              {activeTab.title}
            </h2>
            <p className="text-sm text-[#6E6963] dark:text-zinc-400 mt-1.5 max-w-xl">{activeTab.blurb}</p>
          </div>
        </div>

        <nav
          aria-label="Marketplace sections"
          className="sticky top-14 md:top-0 z-20 -mx-4 sm:mx-0 bg-white/90 dark:bg-black/85 backdrop-blur border-b border-[#E7E2DA] dark:border-zinc-800"
        >
          <div className="flex gap-1 overflow-x-auto no-scrollbar px-4 sm:px-0" role="tablist">
            {portalTabs.map((t) => {
              const Icon = t.icon;
              const active = portal === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setPortal(t.id)}
                  className={`relative inline-flex items-center gap-2 px-3 sm:px-4 py-3 text-sm whitespace-nowrap shrink-0 transition-colors ${
                    active
                      ? 'text-[#141312] dark:text-white font-semibold'
                      : 'text-[#6E6963] dark:text-zinc-400 hover:text-[#141312] dark:hover:text-white'
                  }`}
                >
                  <Icon className={`w-4 h-4 ${active ? 'text-violet-700 dark:text-violet-400' : ''}`} aria-hidden />
                  <span>{t.label}</span>
                  {active && (
                    <span className="absolute left-2 right-2 -bottom-px h-0.5 rounded-full bg-violet-700 dark:bg-violet-400" />
                  )}
                </button>
              );
            })}
          </div>
        </nav>
      </header>

      {statusMsg && (
        <div
          role="status"
          className="flex items-start gap-2.5 p-3.5 text-sm border border-emerald-200 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300 rounded-xl"
        >
          <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" aria-hidden />
          <p className="flex-1">{statusMsg}</p>
          <button type="button" onClick={() => setStatusMsg('')} aria-label="Dismiss message" className="opacity-70 hover:opacity-100">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}
      {errorMsg && (
        <div
          role="alert"
          className="flex items-start gap-2.5 p-3.5 text-sm border border-red-200 dark:border-red-900 bg-red-50 dark:bg-red-950/30 text-red-800 dark:text-red-300 rounded-xl"
        >
          <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" aria-hidden />
          <p className="flex-1">{errorMsg}</p>
          <button type="button" onClick={() => setErrorMsg('')} aria-label="Dismiss error" className="opacity-70 hover:opacity-100">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* CREATOR HUB */}
      {portal === 'creator' && (
        <div className="space-y-8">
          {/* Ledger Metrics Strip */}
          {earnings && (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              {[
                { label: 'Available balance', value: earnings.availableBalanceInr, note: 'Earned from campaigns and affiliate sales', featured: true },
                { label: 'Withdrawable now', value: earnings.withdrawableInr, note: 'Cleared and ready to pay out', featured: false },
                { label: 'Pending payouts', value: earnings.pendingPayoutInr, note: 'Requested, waiting to be paid', featured: false },
              ].map((c) => (
                <div
                  key={c.label}
                  className={`p-5 rounded-xl border ${
                    c.featured
                      ? 'bg-[#141312] dark:bg-violet-950/40 text-white border-[#141312] dark:border-violet-900'
                      : 'bg-white dark:bg-[#141418] border-[#E7E2DA] dark:border-zinc-800'
                  }`}
                >
                  <p className={`text-xs flex items-center gap-1.5 ${c.featured ? 'text-white/70' : 'text-[#6E6963] dark:text-zinc-400'}`}>
                    <Wallet className="w-3.5 h-3.5" aria-hidden />
                    {c.label}
                  </p>
                  <p className="text-3xl font-semibold tabular-nums tracking-tight mt-2">₹{c.value.toLocaleString('en-IN')}</p>
                  <p className={`text-[11px] mt-1 ${c.featured ? 'text-white/60' : 'text-[#6E6963] dark:text-zinc-500'}`}>{c.note}</p>
                </div>
              ))}
            </div>
          )}

          {creatorAnalytics && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-[#6E6963] dark:text-zinc-400">
                  Creator Performance &amp; Media Kit
                </span>
                <button
                  type="button"
                  onClick={handleDownloadMediaKit}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-900"
                >
                  <Download className="w-3.5 h-3.5" />
                  Export Media Kit (JSON)
                </button>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                {[
                  { label: 'Followers', value: creatorAnalytics.followersCount },
                  { label: 'Look Impressions', value: creatorAnalytics.totalImpressions },
                  { label: 'Engagement Rate', value: `${creatorAnalytics.engagementRatePct}%` },
                  { label: 'Affiliate Clicks', value: creatorAnalytics.affiliateClicks },
                  { label: 'Affiliate Orders', value: creatorAnalytics.affiliateOrders },
                ].map((m) => (
                  <div
                    key={m.label}
                    className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl"
                  >
                    <p className="text-xs text-[#6E6963] dark:text-zinc-400">{m.label}</p>
                    <p className="text-2xl font-semibold tabular-nums tracking-tight mt-1">{m.value}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
            <div className="lg:col-span-7 space-y-6">
              <h3 className="font-editorial text-2xl font-semibold">Open Brand Campaigns</h3>
              {campaigns.map((c) => (
                <div
                  key={c.id}
                  className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3"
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

              {/* Campaign Invitations */}
              {invitations.filter((inv) => inv.creatorId === currentUser?.id).length > 0 && (
                <div className="space-y-3 pt-2">
                  <h3 className="font-editorial text-2xl font-semibold">Campaign Invitations</h3>
                  {invitations
                    .filter((inv) => inv.creatorId === currentUser?.id)
                    .map((inv) => (
                      <div
                        key={inv.id}
                        className="p-4 bg-white dark:bg-[#141418] border border-violet-300 dark:border-violet-800 rounded-lg flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs"
                      >
                        <div>
                          <p className="text-[#6E6963] dark:text-zinc-400">
                            {inv.brandName} · Offered ₹{inv.offeredRateInr.toLocaleString('en-IN')} · {inv.status}
                          </p>
                          <p className="font-semibold text-sm">{inv.campaignTitle}</p>
                          <p className="text-[#57524C] dark:text-zinc-300 mt-0.5">{inv.message}</p>
                        </div>
                        {inv.status === 'pending' && (
                          <div className="flex gap-2 shrink-0">
                            <button
                              type="button"
                              onClick={() => handleRespondInvitation(inv.id, 'accepted')}
                              className="px-3 py-1.5 bg-violet-700 text-white rounded font-medium"
                            >
                              Accept &amp; Fund
                            </button>
                            <button
                              type="button"
                              onClick={() => handleRespondInvitation(inv.id, 'declined')}
                              className="px-3 py-1.5 border border-[#D7D0C5] dark:border-zinc-700 rounded"
                            >
                              Decline
                            </button>
                          </div>
                        )}
                      </div>
                    ))}
                </div>
              )}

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
                      className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-2.5"
                    >
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                        <div>
                          <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                            {col.brandName} · Status: {col.status}
                          </p>
                          <p className="font-semibold text-sm">{col.campaignTitle}</p>
                          <p className="font-mono text-xs tabular-nums">
                            Agreed: ₹{col.agreedAmountInr.toLocaleString('en-IN')}
                          </p>
                          {col.contractTerms && (
                            <p className="text-[11px] text-[#57524C] dark:text-zinc-400 mt-1 inline-flex items-center gap-1">
                              <FileText className="w-3 h-3 shrink-0" />
                              Contract: {col.contractTerms}
                            </p>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-2 shrink-0">
                          {col.status === 'active' && (
                            <button
                              type="button"
                              onClick={() => handleSubmitDeliverable(col.id)}
                              className="px-3.5 py-2 text-xs font-medium bg-violet-700 text-white rounded-md"
                            >
                              Submit Deliverables
                            </button>
                          )}
                          {(col.status === 'active' || col.status === 'submitted') && (
                            <>
                              <button
                                type="button"
                                onClick={() => {
                                  setEditingContractId(editingContractId === col.id ? null : col.id);
                                  setContractTermsDraft(col.contractTerms || '');
                                }}
                                className="px-2.5 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
                              >
                                Contract
                              </button>
                              <button
                                type="button"
                                onClick={() => setDisputeCollabId(disputeCollabId === col.id ? null : col.id)}
                                className="px-2.5 py-1.5 text-xs border border-amber-400 text-amber-700 dark:text-amber-400 rounded-md"
                              >
                                Raise Dispute
                              </button>
                              <button
                                type="button"
                                onClick={() => handleCancelCollaboration(col.id)}
                                className="px-2.5 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
                              >
                                Cancel
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                      {editingContractId === col.id && (
                        <form
                          onSubmit={(e) => handleSaveContractTerms(e, col.id)}
                          className="flex gap-2 pt-2 border-t border-[#EFEAE2] dark:border-zinc-800"
                        >
                          <input
                            type="text"
                            required
                            value={contractTermsDraft}
                            onChange={(e) => setContractTermsDraft(e.target.value)}
                            placeholder="Usage rights, exclusivity window, deliverables..."
                            className="flex-1 px-3 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded bg-transparent"
                          />
                          <button type="submit" className="px-3 py-1.5 text-xs bg-violet-700 text-white rounded">
                            Save Terms
                          </button>
                        </form>
                      )}
                      {disputeCollabId === col.id && (
                        <form onSubmit={handleRaiseDispute} className="flex gap-2 pt-2 border-t border-[#EFEAE2] dark:border-zinc-800">
                          <input
                            type="text"
                            required
                            value={disputeReason}
                            onChange={(e) => setDisputeReason(e.target.value)}
                            placeholder="Describe milestone or scope issue..."
                            className="flex-1 px-3 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded bg-transparent"
                          />
                          <button type="submit" className="px-3 py-1.5 text-xs bg-amber-600 text-white rounded">
                            Submit Dispute
                          </button>
                        </form>
                      )}
                    </div>
                  ))
                )}
              </div>

              {applications.some((a) => a.counterOfferInr) && (
                <div className="space-y-2.5 pt-2">
                  <h4 className="font-editorial text-xl font-semibold">Rate Negotiations</h4>
                  {applications
                    .filter((a) => a.counterOfferInr)
                    .map((app) => (
                      <div
                        key={app.id}
                        className="p-3.5 bg-white dark:bg-[#141418] border border-violet-300 dark:border-violet-800 rounded-lg text-xs space-y-1"
                      >
                        <p className="font-semibold">
                          {app.campaignTitle} · Counter-Offer: ₹{app.counterOfferInr!.toLocaleString('en-IN')}
                        </p>
                        <p className="text-[#6E6963] dark:text-zinc-400">
                          Original Pitch: ₹{app.proposedRateInr.toLocaleString('en-IN')} · {app.negotiationNotes || app.status}
                        </p>
                      </div>
                    ))}
                </div>
              )}
            </div>

            <div className="lg:col-span-5 space-y-6">
              {/* Apply form */}
              <form
                onSubmit={handleApplyCampaign}
                className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3"
              >
                <div>
                  <h4 className="font-editorial text-xl font-semibold">Pitch a campaign</h4>
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400 mt-0.5">Pick a brief, propose your rate and say why you fit.</p>
                </div>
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
              <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3">
                <h4 className="font-editorial text-xl font-semibold">Affiliate Tracking Links</h4>
                {affiliateLinks.length === 0 ? (
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                    Generate affiliate links from any product in Discover to earn configurable commission splits.
                  </p>
                ) : (
                  <div className="space-y-2.5">
                    <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                      Share a code with your audience. When the brand confirms an order made with it, your commission lands in your earnings.
                    </p>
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
                            onClick={() => void navigator.clipboard?.writeText(l.trackingCode).then(() => setStatusMsg(`Copied ${l.trackingCode}`))}
                            className="text-violet-700 dark:text-violet-400 font-medium hover:underline"
                          >
                            Copy code
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Payout Request */}
              {currentUser && (
                <ToolCard icon={Wallet} title="Request a payout" hint="Amount (min ₹100) and your UPI or bank handle">
<form
                  onSubmit={handleRequestPayout}
                  className="space-y-3"
                >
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
</ToolCard>
              )}

              {earnings && (earnings.ledgerEntries.length > 0 || earnings.payoutRequests.length > 0) && (
                <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3 text-xs">
                  <h4 className="font-editorial text-xl font-semibold">Ledger Statement &amp; Payouts</h4>
                  {earnings.payoutRequests.length > 0 && (
                    <div className="space-y-1">
                      <p className="font-semibold text-[#6E6963] dark:text-zinc-400">Payout Requests</p>
                      {earnings.payoutRequests.slice(0, 5).map((pr) => (
                        <div key={pr.id} className="flex justify-between py-1 border-b border-[#EFEAE2] dark:border-zinc-900">
                          <span>
                            ₹{pr.amountInr.toLocaleString('en-IN')} → {pr.payoutMethod}
                          </span>
                          <span className="capitalize font-medium">{pr.status}</span>
                        </div>
                      ))}
                    </div>
                  )}
                  {earnings.ledgerEntries.length > 0 && (
                    <div className="space-y-1 max-h-44 overflow-y-auto">
                      <p className="font-semibold text-[#6E6963] dark:text-zinc-400">Recent Ledger Entries</p>
                      {earnings.ledgerEntries.slice(0, 10).map((le) => (
                        <div key={le.id} className="flex justify-between py-1 border-b border-[#EFEAE2] dark:border-zinc-900 gap-2">
                          <span className="truncate">{le.description}</span>
                          <span
                            className={`font-mono tabular-nums shrink-0 ${
                              le.direction === 'credit'
                                ? 'text-emerald-700 dark:text-emerald-400'
                                : 'text-[#6E6963]'
                            }`}
                          >
                            {le.direction === 'credit' ? '+' : '-'}₹{le.amountInr.toLocaleString('en-IN')}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Creator Media Kit & Availability Editor */}
              {currentUser && (
                <ToolCard icon={FileText} title="Media kit & rate card" hint="Niche, audience, engagement and your rate brands see">
<form
                  onSubmit={handleSaveCreatorMediaKit}
                  className="space-y-3 text-xs"
                >
                  <input
                    type="text"
                    value={creatorKitNiche}
                    onChange={(e) => setCreatorKitNiche(e.target.value)}
                    placeholder="Primary Fashion Niche"
                    className="w-full px-3 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                  <div className="grid grid-cols-3 gap-2">
                    <input
                      type="number"
                      value={creatorKitAudience}
                      onChange={(e) => setCreatorKitAudience(e.target.value)}
                      placeholder="Audience"
                      className="px-2.5 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                    />
                    <input
                      type="number"
                      step="0.1"
                      value={creatorKitEng}
                      onChange={(e) => setCreatorKitEng(e.target.value)}
                      placeholder="Eng %"
                      className="px-2.5 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                    />
                    <input
                      type="number"
                      value={creatorKitRate}
                      onChange={(e) => setCreatorKitRate(e.target.value)}
                      placeholder="Rate ₹"
                      className="px-2.5 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                    />
                  </div>
                  <select
                    value={creatorKitAvail}
                    onChange={(e) => setCreatorKitAvail(e.target.value as 'available' | 'limited' | 'booked')}
                    className="w-full px-3 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                  >
                    <option value="available">Availability: Open for Brand Partnerships</option>
                    <option value="limited">Availability: Limited Slots This Month</option>
                    <option value="booked">Availability: Booked Out</option>
                  </select>
                  <textarea
                    rows={2}
                    value={creatorKitSummary}
                    onChange={(e) => setCreatorKitSummary(e.target.value)}
                    placeholder="Media kit pitch summary for fashion brands..."
                    className="w-full px-3 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                  <button
                    type="submit"
                    className="w-full py-2 font-medium bg-violet-700 text-white rounded-md"
                  >
                    Save Creator Profile
                  </button>
                </form>
</ToolCard>
              )}

              {/* Creator Sponsored Boost */}
              {currentUser && (
                <ToolCard icon={Megaphone} title="Boost a look or product" hint="Promote a post or catalogue piece with a paid boost">
<div className="space-y-3 text-xs">
                  <form onSubmit={handleCreateAdCampaign} className="space-y-2.5">
                    <input
                      type="text"
                      required
                      value={adTitle}
                      onChange={(e) => setAdTitle(e.target.value)}
                      placeholder="Ad Campaign Name (e.g. Festive Capsule Boost)"
                      className="w-full px-3 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                    />
                    <div className="grid grid-cols-2 gap-2">
                      <select
                        value={adTargetType}
                        onChange={(e) => {
                          const t = e.target.value as 'post' | 'product';
                          setAdTargetType(t);
                          setAdTargetId(t === 'post' ? sharePosts[0]?.id || 1 : catalogProducts[0]?.id || 1);
                        }}
                        className="px-2.5 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                      >
                        <option value="post">Promote Look Post</option>
                        <option value="product">Promote Catalog Item</option>
                      </select>
                      <input
                        type="number"
                        min={500}
                        value={adBudgetInr}
                        onChange={(e) => setAdBudgetInr(e.target.value)}
                        placeholder="Budget (₹)"
                        className="px-2.5 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                      />
                    </div>
                    <select
                      value={adTargetId}
                      onChange={(e) => setAdTargetId(Number(e.target.value))}
                      className="w-full px-3 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                    >
                      {adTargetType === 'post'
                        ? sharePosts.map((sp) => (
                            <option key={sp.id} value={sp.id}>
                              {sp.title}
                            </option>
                          ))
                        : catalogProducts.map((cp) => (
                            <option key={cp.id} value={cp.id}>
                              {cp.name}
                            </option>
                          ))}
                    </select>
                    <button type="submit" className="w-full py-2 font-medium border border-violet-700 text-violet-700 dark:text-violet-400 rounded-md">
                      Launch Boost (₹{Number(adBudgetInr || 0).toLocaleString('en-IN')})
                    </button>
                  </form>
                  {adsList.length > 0 && (
                    <div className="space-y-1.5 pt-2 border-t border-[#EFEAE2] dark:border-zinc-800">
                      {adsList.slice(0, 4).map((ad) => (
                        <div key={ad.id} className="flex items-center justify-between gap-2 py-1">
                          <span className="truncate">
                            {ad.title} · {ad.impressionsCount} imp · {ad.clicksCount} clicks
                          </span>
                          <button
                            type="button"
                            onClick={() => handleToggleAdStatus(ad)}
                            className="text-violet-700 dark:text-violet-400 underline shrink-0"
                          >
                            {ad.status === 'active' ? 'Pause' : 'Resume'}
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
</ToolCard>
              )}
            </div>
          </div>
        </div>
      )}

      {/* BRAND PORTAL */}
      {portal === 'brand' && (() => {
        const ownsBrand = brandsList.some((b) => b.ownerUserId === currentUser?.id);
        return (
        <div className="space-y-8">
          {!ownsBrand && (
            <div className="rounded-2xl border border-violet-200 dark:border-violet-900/60 bg-gradient-to-br from-violet-50 via-white to-[#F6F2EC] dark:from-violet-950/40 dark:via-[#141418] dark:to-[#141418] p-6 sm:p-8">
              <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-violet-700 dark:text-violet-400">For brands</p>
              <h3 className="font-editorial text-2xl sm:text-3xl font-semibold mt-1">Open your store on FashionVerse</h3>
              <p className="text-sm text-[#57524C] dark:text-zinc-300 mt-2 max-w-lg">
                Register your brand to list products, let AI write and check your listings, publish size charts and work with creators.
                Start with <span className="font-semibold">Register your brand</span> under Quick actions.
              </p>
            </div>
          )}

            {brandAnalytics?.hasBrand && brandAnalytics.metrics && (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <BarChart3 className="w-4 h-4 text-violet-700 dark:text-violet-400" />
                    <span className="text-xs font-semibold uppercase tracking-wider text-[#6E6963] dark:text-zinc-400">
                      Brand &amp; Agency Analytics
                    </span>
                    {brandAnalytics.managedBrands && brandAnalytics.managedBrands.length > 1 && (
                      <select
                        value={selectedBrandId}
                        onChange={(e) => setSelectedBrandId(Number(e.target.value))}
                        className="px-2.5 py-1 text-xs rounded border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                      >
                        {brandAnalytics.managedBrands.map((mb) => (
                          <option key={mb.id} value={mb.id}>
                            {mb.name}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={handleExportBrandCsv}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#EFEAE2] dark:hover:bg-zinc-900"
                  >
                    <Download className="w-3.5 h-3.5" />
                    Export CSV Report
                  </button>
                </div>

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
                      className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl"
                    >
                      <p className="text-xs text-[#6E6963] dark:text-zinc-400">{bm.label}</p>
                      <p className="text-2xl font-semibold tabular-nums tracking-tight mt-1">{bm.val}</p>
                    </div>
                  ))}
                </div>

                {brandAnalytics.campaigns && brandAnalytics.campaigns.length > 0 && (
                  <div className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-2.5">
                    <p className="text-xs font-semibold">Campaign Budget Utilization</p>
                    {brandAnalytics.campaigns.map((camp) => {
                      const pct =
                        camp.budgetInr > 0
                          ? Math.min(100, Math.round((camp.spentInr / camp.budgetInr) * 100))
                          : 0;
                      return (
                        <div key={camp.id} className="space-y-1 text-xs">
                          <div className="flex justify-between">
                            <span className="truncate">{camp.title}</span>
                            <span className="font-mono tabular-nums shrink-0">
                              ₹{camp.spentInr.toLocaleString('en-IN')} / ₹{camp.budgetInr.toLocaleString('en-IN')} ({pct}%)
                            </span>
                          </div>
                          <div className="h-1.5 bg-[#EFEAE2] dark:bg-zinc-800 rounded-full overflow-hidden">
                            <div className="h-full bg-violet-700" style={{ width: `${pct}%` }} />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
            <div className="lg:col-span-7 space-y-6">
            {/* Brand Catalog Inventory Toggle */}
            {(() => {
              const myBrandIds = new Set(
                brandsList
                  .filter((b) => b.ownerUserId === currentUser?.id || currentUser?.role === 'admin')
                  .map((b) => b.id),
              );
              const myProducts = catalogProducts.filter((p) => myBrandIds.has(p.brandId));
              if (myProducts.length === 0) return null;
              return (
                <section className="bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl">
                  <div className="flex items-center justify-between gap-3 px-5 pt-5 pb-3">
                    <div>
                      <h4 className="font-editorial text-xl font-semibold">Your catalogue</h4>
                      <p className="text-xs text-[#6E6963] dark:text-zinc-400 mt-0.5">
                        {myProducts.length} product{myProducts.length === 1 ? '' : 's'} ·{' '}
                        {myProducts.filter((p) => p.inStock).length} in stock
                      </p>
                    </div>
                  </div>
                  <ul className="divide-y divide-[#EFEAE2] dark:divide-zinc-800 max-h-[420px] overflow-y-auto">
                    {myProducts.map((p) => (
                      <li key={p.id} className="flex items-center gap-3 px-5 py-3">
                        {p.imageUrl ? (
                          <img src={p.imageUrl} alt="" className="w-11 h-11 rounded-lg object-cover bg-[#EFEAE2] shrink-0" loading="lazy" />
                        ) : (
                          <span className="w-11 h-11 rounded-lg bg-[#EFEAE2] dark:bg-zinc-800 flex items-center justify-center shrink-0">
                            <Package className="w-4 h-4 text-[#6E6963]" aria-hidden />
                          </span>
                        )}
                        <div className="flex-1 min-w-0">
                          <p className="text-sm font-medium truncate">{p.name}</p>
                          <p className="text-xs text-[#6E6963] dark:text-zinc-400 truncate">
                            ₹{p.priceInr.toLocaleString('en-IN')} · {p.category} · {p.clicksCount} click{p.clicksCount === 1 ? '' : 's'}
                          </p>
                        </div>
                        <button
                          type="button"
                          role="switch"
                          aria-checked={p.inStock}
                          aria-label={`${p.name}: ${p.inStock ? 'in stock' : 'out of stock'}`}
                          onClick={() => handleToggleProductStock(p)}
                          className="flex items-center gap-2 shrink-0 text-xs"
                        >
                          <span className={`hidden sm:inline ${p.inStock ? 'text-emerald-700 dark:text-emerald-400' : 'text-amber-700 dark:text-amber-400'}`}>
                            {p.inStock ? 'In stock' : 'Sold out'}
                          </span>
                          <span
                            className={`relative w-9 h-5 rounded-full transition-colors ${
                              p.inStock ? 'bg-emerald-600' : 'bg-[#D7D0C5] dark:bg-zinc-700'
                            }`}
                          >
                            <span
                              className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white shadow transition-transform ${
                                p.inStock ? 'translate-x-4' : ''
                              }`}
                            />
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })()}

            <h3 className="font-editorial text-2xl font-semibold">
              Creator Applications &amp; Deliverable Approvals
            </h3>

            {applications.length === 0 && collaborations.length === 0 ? (
              <div className="p-10 text-center border border-[#E7E2DA] dark:border-zinc-800 rounded-xl bg-white dark:bg-[#141418]">
                <p className="text-sm text-[#6E6963] dark:text-zinc-400">
                  No applications or active collaborations yet.
                </p>
              </div>
            ) : (
              <div className="space-y-4">
                {applications.map((app) => (
                  <div
                    key={app.id}
                    className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3"
                  >
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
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
                          — ₹{(app.counterOfferInr ?? app.proposedRateInr).toLocaleString('en-IN')}
                          {app.counterOfferInr ? ` (Countered from ₹${app.proposedRateInr.toLocaleString('en-IN')})` : ''}
                        </p>
                        <p className="text-xs text-[#57524C] dark:text-zinc-300 mt-0.5">{app.pitch}</p>
                      </div>
                      {(app.status === 'pending' || app.status === 'countered') && (
                        <div className="flex flex-wrap gap-2 shrink-0">
                          <button
                            type="button"
                            onClick={() => {
                              setCounterAppId(counterAppId === app.id ? null : app.id);
                              setCounterRateInr(String(app.counterOfferInr || app.proposedRateInr));
                            }}
                            className="px-3 py-2 text-xs font-medium border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
                          >
                            Counter-Offer
                          </button>
                          <button
                            type="button"
                            onClick={() => handleAcceptApplication(app.id)}
                            className="px-3.5 py-2 text-xs font-medium bg-violet-700 text-white rounded-md"
                          >
                            Accept &amp; Fund Escrow
                          </button>
                        </div>
                      )}
                    </div>
                    {counterAppId === app.id && (
                      <form
                        onSubmit={(e) => handleSendCounterOffer(e, app.id)}
                        className="flex flex-wrap gap-2 pt-2 border-t border-[#EFEAE2] dark:border-zinc-800 text-xs"
                      >
                        <input
                          type="number"
                          required
                          value={counterRateInr}
                          onChange={(e) => setCounterRateInr(e.target.value)}
                          placeholder="Counter ₹"
                          className="w-28 px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                        />
                        <input
                          type="text"
                          value={counterNotes}
                          onChange={(e) => setCounterNotes(e.target.value)}
                          placeholder="Terms or scope note..."
                          className="flex-1 min-w-40 px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                        />
                        <button type="submit" className="px-3 py-1.5 bg-violet-700 text-white rounded font-medium">
                          Send Counter
                        </button>
                      </form>
                    )}
                  </div>
                ))}

                {collaborations.map((col) => (
                  <div
                    key={col.id}
                    className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-2.5"
                  >
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <div>
                        <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                          Collaboration · {col.creatorName} · {col.status}
                        </p>
                        <p className="font-semibold text-sm">{col.campaignTitle}</p>
                        <p className="text-xs font-mono tabular-nums">
                          ₹{col.agreedAmountInr.toLocaleString('en-IN')} ({col.platformFeePct}% fee)
                        </p>
                        {col.contractTerms && (
                          <p className="text-[11px] text-[#57524C] dark:text-zinc-400 mt-1">
                            Contract: {col.contractTerms}
                          </p>
                        )}
                      </div>
                      <div className="flex flex-wrap items-center gap-2 shrink-0">
                        {col.status === 'submitted' && (
                          <button
                            type="button"
                            onClick={() => handleApproveDeliverable(col.id)}
                            className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium bg-emerald-700 text-white rounded-md"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            Approve &amp; Release Payment
                          </button>
                        )}
                        {(col.status === 'active' || col.status === 'submitted') && (
                          <>
                            <button
                              type="button"
                              onClick={() => {
                                setEditingContractId(editingContractId === col.id ? null : col.id);
                                setContractTermsDraft(col.contractTerms || '');
                              }}
                              className="px-2.5 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
                            >
                              Contract
                            </button>
                            <button
                              type="button"
                              onClick={() => setDisputeCollabId(disputeCollabId === col.id ? null : col.id)}
                              className="px-2.5 py-1.5 text-xs border border-amber-400 text-amber-700 dark:text-amber-400 rounded-md"
                            >
                              Raise Dispute
                            </button>
                            <button
                              type="button"
                              onClick={() => handleCancelCollaboration(col.id)}
                              className="px-2.5 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded-md"
                            >
                              Cancel
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                    {editingContractId === col.id && (
                      <form
                        onSubmit={(e) => handleSaveContractTerms(e, col.id)}
                        className="flex gap-2 pt-2 border-t border-[#EFEAE2] dark:border-zinc-800"
                      >
                        <input
                          type="text"
                          required
                          value={contractTermsDraft}
                          onChange={(e) => setContractTermsDraft(e.target.value)}
                          placeholder="Usage rights, exclusivity window, deliverables..."
                          className="flex-1 px-3 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded bg-transparent"
                        />
                        <button type="submit" className="px-3 py-1.5 text-xs bg-violet-700 text-white rounded">
                          Save Terms
                        </button>
                      </form>
                    )}
                    {disputeCollabId === col.id && (
                      <form onSubmit={handleRaiseDispute} className="flex gap-2 pt-2 border-t border-[#EFEAE2] dark:border-zinc-800">
                        <input
                          type="text"
                          required
                          value={disputeReason}
                          onChange={(e) => setDisputeReason(e.target.value)}
                          placeholder="Describe milestone or scope issue..."
                          className="flex-1 px-3 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded bg-transparent"
                        />
                        <button type="submit" className="px-3 py-1.5 text-xs bg-amber-600 text-white rounded">
                          Submit Dispute
                        </button>
                      </form>
                    )}
                  </div>
                ))}
              </div>
            )}
            </div>

            <aside className="lg:col-span-5 space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#6E6963] dark:text-zinc-400">Quick actions</h3>
            <ToolCard icon={Briefcase} title={ownsBrand ? 'Register another brand' : 'Register your brand'} hint="Create a brand house to sell and run campaigns" defaultOpen={!ownsBrand}>
<form
              onSubmit={handleRegisterBrand}
              className="space-y-3"
            >
              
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
</ToolCard>

            <ToolCard icon={Package} title="Quick add product" hint="Name, price and category. For a complete AI-written listing use the Listing Assistant below." defaultOpen={ownsBrand}>
<form
              onSubmit={handleAddBrandProduct}
              className="space-y-3"
            >
              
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
</ToolCard>

            <ToolCard icon={Megaphone} title="Launch a creator campaign" hint="Brief creators and set a budget they can pitch against">
<form
              onSubmit={handleLaunchCampaign}
              className="space-y-3"
            >
              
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
</ToolCard>

            <ToolCard icon={Send} title="Invite a creator" hint="Send a direct offer for one of your campaigns">
<form
              onSubmit={handleInviteCreator}
              className="space-y-3"
            >
              
              <select
                value={inviteCampaignId}
                onChange={(e) => setInviteCampaignId(Number(e.target.value))}
                className="w-full px-3 py-2 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
              >
                {campaigns.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.title}
                  </option>
                ))}
              </select>
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={inviteCreatorId}
                  onChange={(e) => setInviteCreatorId(Number(e.target.value))}
                  className="px-3 py-2 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                >
                  {creatorsList.map((cr) => (
                    <option key={cr.userId} value={cr.userId}>
                      {cr.displayName} (@{cr.username})
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  value={inviteRate}
                  onChange={(e) => setInviteRate(e.target.value)}
                  placeholder="Offer (₹)"
                  className="px-3 py-2 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <input
                type="text"
                value={inviteMessage}
                onChange={(e) => setInviteMessage(e.target.value)}
                placeholder="Personal brief or deliverable note..."
                className="w-full px-3 py-2 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <button
                type="submit"
                className="w-full py-2 text-xs font-medium border border-violet-700 text-violet-700 dark:text-violet-400 rounded-md"
              >
                Send Direct Invite
              </button>
            </form>
</ToolCard>

                        <ToolCard icon={FileText} title="Agency clients" hint="Track the fashion houses you manage on retainer">
<form
              onSubmit={handleAddAgencyClient}
              className="space-y-3 text-xs"
            >
              
              <input
                type="text"
                required
                value={agNewBrandName}
                onChange={(e) => setAgNewBrandName(e.target.value)}
                placeholder="Client Fashion House Name"
                className="w-full px-3 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="text"
                  value={agNewBrandCat}
                  onChange={(e) => setAgNewBrandCat(e.target.value)}
                  placeholder="Category"
                  className="px-3 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
                <input
                  type="number"
                  value={agRetainerInr}
                  onChange={(e) => setAgRetainerInr(e.target.value)}
                  placeholder="Monthly Retainer ₹"
                  className="px-3 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <input
                type="text"
                value={agNotes}
                onChange={(e) => setAgNotes(e.target.value)}
                placeholder="Retainer scope (creator management, PR)..."
                className="w-full px-3 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <button type="submit" className="w-full py-2 font-medium bg-violet-700 text-white rounded-md">
                Onboard Agency Client
              </button>
              {agencyClients.length > 0 && (
                <div className="pt-2 border-t border-[#EFEAE2] dark:border-zinc-800 space-y-1.5">
                  {agencyClients.map((cl) => (
                    <div key={cl.id} className="flex items-center justify-between">
                      <span className="font-medium">{cl.brandName} ({cl.brandCategory})</span>
                      <span className="font-mono">₹{cl.retainerInr.toLocaleString('en-IN')}/mo</span>
                    </div>
                  ))}
                </div>
              )}
            </form>
</ToolCard>
            </aside>
          </div>

          {/* Fit & sizing: only for brands this user owns (or every brand for admins) */}
          {(() => {
            const fitBrands = brandsList.filter((b) => b.ownerUserId === currentUser?.id || currentUser?.role === 'admin');
            if (!currentUser || fitBrands.length === 0) return null;
            return (
              <div className="space-y-8">
                <ListingAssistant brands={fitBrands} onCatalogChanged={() => void loadAll()} />
                <BrandFitDashboard brands={fitBrands} products={catalogProducts} />
              </div>
            );
          })()}
        </div>
        );
      })()}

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
                className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-4"
              >
                <div>
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                    {s.specialty} · {s.experienceYears} yrs exp · {s.ratingAvg}.0/5 ({s.reviewsCount}{' '}
                    reviews)
                  </p>
                  <h4 className="font-editorial text-2xl font-semibold">{s.displayName}</h4>
                  <p className="text-sm text-[#57524C] dark:text-zinc-300 mt-1">{s.bio}</p>
                  {s.availabilitySlots && s.availabilitySlots.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 pt-2">
                      <span className="text-[11px] text-[#6E6963] dark:text-zinc-400">Open slots:</span>
                      {s.availabilitySlots.map((slot) => (
                        <button
                          key={slot}
                          type="button"
                          onClick={() => setBookingSlot(slot)}
                          className={`px-2 py-0.5 text-[11px] rounded border ${
                            bookingSlot === slot
                              ? 'border-violet-700 bg-violet-700 text-white'
                              : 'border-[#D7D0C5] dark:border-zinc-700 hover:border-violet-700'
                          }`}
                        >
                          {slot}
                        </button>
                      ))}
                    </div>
                  )}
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
                onSubmit={handleSaveStylistSlots}
                className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3 text-xs"
              >
                <h4 className="font-editorial text-xl font-semibold">Manage Stylist Availability Slots</h4>
                <input
                  type="text"
                  value={stylistSlotsInput}
                  onChange={(e) => setStylistSlotsInput(e.target.value)}
                  placeholder="Comma-separated consultation slots..."
                  className="w-full px-3 py-2 rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
                <button
                  type="submit"
                  className="w-full py-2 font-medium border border-violet-700 text-violet-700 dark:text-violet-400 rounded-md"
                >
                  Save Consultation Slots
                </button>
              </form>
            )}

            {currentUser && (
              <form
                onSubmit={handleCreateStylistService}
                className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3"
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

            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3">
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
                      <div className="flex flex-wrap items-center gap-3">
                        {b.clientUserId === currentUser?.id && (
                        <button
                          type="button"
                          onClick={() => handleCompleteBooking(b.id)}
                          className="text-violet-700 dark:text-violet-400 font-medium hover:underline"
                        >
                          Mark Completed &amp; Leave 5-Star Review
                        </button>
                        )}
                        <button
                          type="button"
                          onClick={() => handleCancelBooking(b.id)}
                          className="text-red-600 dark:text-red-400 hover:underline"
                        >
                          Cancel Booking
                        </button>
                      </div>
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
            <div className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-2">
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

          <div className="lg:col-span-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl p-5 flex flex-col min-h-[380px]">
            <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[#EFEAE2] dark:border-zinc-800">
              <h4 className="font-editorial text-xl font-semibold flex items-center gap-2">
                <MessageSquare className="w-4 h-4" />
                Conversation Thread
              </h4>
              {activeConvId > 0 && (
                <div className="flex items-center gap-1.5">
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 absolute left-2 top-1/2 -translate-y-1/2 text-[#6E6963]" />
                    <input
                      type="text"
                      value={msgSearch}
                      onChange={(e) => setMsgSearch(e.target.value)}
                      placeholder="Search messages..."
                      className="pl-7 pr-2 py-1 text-xs rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent w-36"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => loadMessages(activeConvId)}
                    className="px-2 py-1 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded"
                  >
                    Filter
                  </button>
                </div>
              )}
            </div>
            <div className="flex-1 py-4 space-y-3 overflow-y-auto max-h-72">
              {messagesList.length === 0 ? (
                <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                  Select a conversation or start one from the member list.
                </p>
              ) : (
                messagesList.map((m) => (
                  <div key={m.id} className="text-xs space-y-1">
                    <div>
                      <span className="font-semibold">{m.senderName}: </span>
                      <span>{m.content}</span>
                    </div>
                    {m.sharedPost && (
                      <div className="p-2 rounded border border-[#E7E2DA] dark:border-zinc-800 bg-[#FAF8F5] dark:bg-zinc-900 text-[11px]">
                        Lookbook Shared: <span className="font-semibold">{m.sharedPost.title}</span>
                      </div>
                    )}
                    {m.sharedProduct && (
                      <div className="p-2 rounded border border-[#E7E2DA] dark:border-zinc-800 bg-[#FAF8F5] dark:bg-zinc-900 text-[11px]">
                        Piece Shared: <span className="font-semibold">{m.sharedProduct.name}</span> · ₹
                        {m.sharedProduct.priceInr.toLocaleString('en-IN')}
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
            {activeConvId > 0 && (
              <form onSubmit={handleSendMessage} className="space-y-2 pt-3 border-t border-[#EFEAE2] dark:border-zinc-800">
                <select
                  value={shareSelection}
                  onChange={(e) => setShareSelection(e.target.value)}
                  className="w-full px-2.5 py-1.5 text-xs rounded border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                >
                  <option value="">Attach Lookbook Post or Catalog Piece (Optional)</option>
                  {sharePosts.map((sp) => (
                    <option key={`post-${sp.id}`} value={`post:${sp.id}`}>
                      Look: {sp.title}
                    </option>
                  ))}
                  {catalogProducts.slice(0, 10).map((cp) => (
                    <option key={`prod-${cp.id}`} value={`product:${cp.id}`}>
                      Product: {cp.name} (₹{cp.priceInr.toLocaleString('en-IN')})
                    </option>
                  ))}
                </select>
                <div className="flex gap-2">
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
                </div>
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
                  { label: 'Open Disputes', val: adminOverview.metrics.openDisputes ?? 0 },
                  { label: 'Open Tickets', val: adminOverview.metrics.openTickets ?? 0 },
                  { label: 'Active Ads', val: adminOverview.metrics.activeAds ?? 0 },
                  {
                    label: 'Estimated MRR',
                    val: `₹${(adminOverview.metrics.estimatedMrrInr || 0).toLocaleString('en-IN')}`,
                  },
                  {
                    label: 'Platform Revenue (INR)',
                    val: `₹${(adminOverview.metrics.totalPlatformRevenueInr || 0).toLocaleString('en-IN')}`,
                  },
                ].map((kpi) => (
                  <div
                    key={kpi.label}
                    className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl"
                  >
                    <p className="text-xs text-[#6E6963] dark:text-zinc-400">{kpi.label}</p>
                    <p className="font-mono text-xl font-semibold tabular-nums mt-1">{kpi.val}</p>
                  </div>
                ))}
              </div>

              {/* Revenue Breakdown SVG Chart */}
              <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3">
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
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3">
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
                    {v.status === 'pending' && currentUser?.role === 'admin' && (
                      <div className="flex gap-1.5">
                        <button
                          type="button"
                          onClick={async () => {
                            if (!(await adminAction(`/api/v1/admin/verifications/${v.id}/decide`, {
                              method: 'POST',
                              body: JSON.stringify({ decision: 'approved' }),
                            }))) return;
                            await loadAll();
                          }}
                          className="px-2.5 py-1 bg-emerald-700 text-white rounded"
                        >
                          Approve
                        </button>
                        <button
                          type="button"
                          onClick={async () => {
                            if (!(await adminAction(`/api/v1/admin/verifications/${v.id}/decide`, {
                              method: 'POST',
                              body: JSON.stringify({ decision: 'rejected' }),
                            }))) return;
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
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3">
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
                          if (!(await adminAction(`/api/v1/admin/payouts/${p.id}/process`, {
                            method: 'POST',
                            body: JSON.stringify({ action: 'paid' }),
                          }))) return;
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
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3">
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
                        if (!(await adminAction('/api/v1/admin/settings', {
                          method: 'PUT',
                          body: JSON.stringify({ key: s.key, value: e.target.value }),
                        }))) return;
                        setStatusMsg(`Updated ${s.key} = ${e.target.value}`);
                      }
                    }}
                    className="w-20 px-2 py-1 text-right font-mono border border-[#D7D0C5] dark:border-zinc-700 rounded bg-transparent"
                  />
                </div>
              ))}
            </div>

            {/* Moderation Reports */}
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3">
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
                          if (!(await adminAction(`/api/v1/admin/reports/${r.id}/resolve`, {
                            method: 'POST',
                            body: JSON.stringify({ status: 'resolved', removeTargetPost: true }),
                          }))) return;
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
            {/* Disputes Resolution Queue */}
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3">
              <h4 className="font-editorial text-xl font-semibold flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-amber-600" />
                Collaboration Disputes Queue
              </h4>
              {adminDisputes.length === 0 ? (
                <p className="text-xs text-[#6E6963]">No open collaboration disputes.</p>
              ) : (
                adminDisputes.map((d) => (
                  <div
                    key={d.id}
                    className="p-3 border border-[#EFEAE2] dark:border-zinc-800 rounded space-y-2 text-xs"
                  >
                    <div className="flex justify-between gap-2">
                      <span className="font-semibold">
                        {d.campaignTitle} ({d.brandName}) · ₹{d.agreedAmountInr.toLocaleString('en-IN')}
                      </span>
                      <span className="capitalize text-[#6E6963]">{d.status}</span>
                    </div>
                    <p className="text-[#57524C] dark:text-zinc-300">
                      Raised by {d.raisedByName}: {d.reason}
                    </p>
                    {d.status === 'open' && currentUser?.role === 'admin' && (
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={async () => {
                            if (!(await adminAction(`/api/v1/admin/disputes/${d.id}/resolve`, {
                              method: 'POST',
                              body: JSON.stringify({ outcome: 'release_creator' }),
                            }))) return;
                            setStatusMsg(`Dispute #${d.id} resolved in favor of creator.`);
                            await loadAll();
                          }}
                          className="px-2.5 py-1 bg-emerald-700 text-white rounded"
                        >
                          Release to Creator
                        </button>
                        <button
                          type="button"
                          onClick={async () => {
                            if (!(await adminAction(`/api/v1/admin/disputes/${d.id}/resolve`, {
                              method: 'POST',
                              body: JSON.stringify({ outcome: 'refund_brand' }),
                            }))) return;
                            setStatusMsg(`Dispute #${d.id} refunded to brand escrow.`);
                            await loadAll();
                          }}
                          className="px-2.5 py-1 bg-amber-600 text-white rounded"
                        >
                          Refund Brand
                        </button>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>

            {/* Platform Announcement Broadcast & Settings */}
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3 text-xs">
              <h4 className="font-editorial text-xl font-semibold">Platform Announcement Banner</h4>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={announcementDraft}
                  onChange={(e) => setAnnouncementDraft(e.target.value)}
                  placeholder="Global editorial banner shown at top of Feed..."
                  className="flex-1 px-3 py-2 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
                <button
                  type="button"
                  onClick={async () => {
                    if (!(await adminAction('/api/v1/admin/settings', {
                      method: 'PUT',
                      body: JSON.stringify({
                        key: 'platform_announcement',
                        value: announcementDraft,
                        description: 'Global editorial announcement banner',
                      }),
                    }))) return;
                    setStatusMsg('Platform announcement banner updated.');
                  }}
                  className="px-3 py-2 bg-violet-700 text-white rounded font-medium shrink-0"
                >
                  Publish Banner
                </button>
              </div>
            </div>

            {/* Support Tickets Moderation Queue */}
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3 text-xs">
              <h4 className="font-editorial text-xl font-semibold flex items-center gap-2">
                <TicketCheck className="w-4 h-4 text-violet-700 dark:text-violet-400" />
                Support Tickets Queue ({adminTickets.length})
              </h4>
              {adminTickets.length === 0 ? (
                <p className="text-[#6E6963]">No support tickets queued.</p>
              ) : (
                adminTickets.slice(0, 8).map((tk) => (
                  <div
                    key={tk.id}
                    className="p-3 border border-[#EFEAE2] dark:border-zinc-800 rounded space-y-2"
                  >
                    <div className="flex justify-between gap-2">
                      <span className="font-semibold">
                        {tk.subject} · {tk.userName}
                      </span>
                      <span className="capitalize text-[#6E6963]">
                        {tk.status} · {tk.priority}
                      </span>
                    </div>
                    <p className="text-[#57524C] dark:text-zinc-300">{tk.message}</p>
                    {tk.status !== 'resolved' && (
                      <div className="flex gap-2">
                        <input
                          type="text"
                          value={ticketReplyDrafts[tk.id] || ''}
                          onChange={(e) =>
                            setTicketReplyDrafts((prev) => ({ ...prev, [tk.id]: e.target.value }))
                          }
                          placeholder="Reply to member..."
                          className="flex-1 px-2.5 py-1 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                        />
                        <button
                          type="button"
                          onClick={async () => {
                            if (!(await adminAction(`/api/v1/admin/tickets/${tk.id}/resolve`, {
                              method: 'POST',
                              body: JSON.stringify({
                                status: 'resolved',
                                adminReply: ticketReplyDrafts[tk.id] || 'Resolved by FashionVerse Support.',
                              }),
                            }))) return;
                            setStatusMsg(`Ticket #${tk.id} resolved.`);
                            await loadAll();
                          }}
                          className="px-3 py-1 bg-emerald-700 text-white rounded shrink-0"
                        >
                          Reply &amp; Resolve
                        </button>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>

            {/* Promo Coupons Management */}
            {currentUser?.role === 'admin' && (
              <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3 text-xs">
                <h4 className="font-editorial text-xl font-semibold flex items-center gap-2">
                  <Tag className="w-4 h-4 text-violet-700 dark:text-violet-400" />
                  Subscription Promo Coupons
                </h4>
                <form
                  onSubmit={async (e) => {
                    e.preventDefault();
                    const res = await authFetch('/api/v1/admin/coupons', {
                      method: 'POST',
                      body: JSON.stringify({
                        code: newCouponCode,
                        description: newCouponDesc,
                        discountType: newCouponType,
                        discountValue: Number(newCouponVal || 15),
                      }),
                    });
                    if (res.ok) {
                      setNewCouponCode('');
                      setNewCouponDesc('');
                      setStatusMsg('Promo coupon created.');
                      await loadAll();
                    }
                  }}
                  className="grid grid-cols-2 sm:grid-cols-4 gap-2"
                >
                  <input
                    type="text"
                    required
                    value={newCouponCode}
                    onChange={(e) => setNewCouponCode(e.target.value.toUpperCase())}
                    placeholder="CODE"
                    className="px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                  <select
                    value={newCouponType}
                    onChange={(e) => setNewCouponType(e.target.value as 'percent' | 'flat')}
                    className="px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                  >
                    <option value="percent">% Discount</option>
                    <option value="flat">Flat ₹ Off</option>
                  </select>
                  <input
                    type="number"
                    required
                    value={newCouponVal}
                    onChange={(e) => setNewCouponVal(e.target.value)}
                    placeholder="Value"
                    className="px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                  />
                  <button type="submit" className="px-3 py-1.5 bg-violet-700 text-white rounded font-medium">
                    Create
                  </button>
                </form>
                <div className="space-y-1.5">
                  {adminCoupons.map((cp) => (
                    <div key={cp.id} className="flex justify-between py-1 border-b border-[#EFEAE2] dark:border-zinc-900">
                      <span className="font-mono font-semibold">
                        {cp.code} ({cp.discountType === 'percent' ? `${cp.discountValue}%` : `₹${cp.discountValue}`})
                      </span>
                      <span className="text-[#6E6963]">
                        {cp.usedCount} / {cp.maxUses} used
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Sponsored Ads Overview */}
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3 text-xs">
              <h4 className="font-editorial text-xl font-semibold">Sponsored Ad Campaigns ({adminAds.length})</h4>
              {adminAds.length === 0 ? (
                <p className="text-[#6E6963]">No promoted ads active.</p>
              ) : (
                adminAds.slice(0, 6).map((ad) => (
                  <div key={ad.id} className="flex justify-between py-1.5 border-b border-[#EFEAE2] dark:border-zinc-900">
                    <span>
                      {ad.title} ({ad.targetType} #{ad.targetId})
                    </span>
                    <span className="font-mono">
                      ₹{ad.budgetInr.toLocaleString('en-IN')} · {ad.status}
                    </span>
                  </div>
                ))
              )}
            </div>

            {/* Platform Audit Logs */}
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl space-y-3">
              <h4 className="font-editorial text-xl font-semibold">Admin Audit Logs</h4>
              {adminAuditLogs.length === 0 ? (
                <p className="text-xs text-[#6E6963]">No administrative actions logged yet.</p>
              ) : (
                <div className="max-h-56 overflow-y-auto divide-y divide-[#EFEAE2] dark:divide-zinc-900 text-xs">
                  {adminAuditLogs.map((log) => (
                    <div key={log.id} className="py-2 flex items-center justify-between gap-2">
                      <div>
                        <span className="font-mono text-violet-700 dark:text-violet-400 mr-2">
                          {log.action}
                        </span>
                        <span className="text-[#57524C] dark:text-zinc-300">
                          {log.entityType} #{log.entityId}
                        </span>
                      </div>
                      <span className="text-[11px] text-[#6E6963] shrink-0">
                        {new Date(log.createdAt).toLocaleDateString('en-IN')}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* User RBAC Table */}
          {adminUsers.length > 0 && (
            <div className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl overflow-x-auto space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <h4 className="font-editorial text-xl font-semibold">User RBAC Directory</h4>
                <input
                  type="text"
                  value={adminUserSearch}
                  onChange={(e) => setAdminUserSearch(e.target.value)}
                  placeholder="Search user name, @handle, or email..."
                  className="px-3 py-1.5 text-xs rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent w-full sm:w-64"
                />
              </div>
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
                  {adminUsers
                    .filter((u) => {
                      const q = adminUserSearch.trim().toLowerCase();
                      if (!q) return true;
                      return (
                        u.displayName.toLowerCase().includes(q) ||
                        u.username.toLowerCase().includes(q) ||
                        u.email.toLowerCase().includes(q)
                      );
                    })
                    .map((u) => (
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
                              if (!(await adminAction(`/api/v1/admin/users/${u.id}`, {
                                method: 'PATCH',
                                body: JSON.stringify({ role: e.target.value }),
                              }))) return;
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
                              if (!(await adminAction(`/api/v1/admin/users/${u.id}`, {
                                method: 'PATCH',
                                body: JSON.stringify({ isSuspended: !u.isSuspended }),
                              }))) return;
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

          {currentUser?.role === 'admin' && <AdminFitModels />}
        </div>
      )}
    </div>
  );
}

function ToolCard({
  icon: Icon,
  title,
  hint,
  defaultOpen = false,
  children,
}: {
  icon: typeof Package;
  title: string;
  hint: string;
  defaultOpen?: boolean;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  useEffect(() => setOpen(defaultOpen), [defaultOpen]);
  return (
    <details
      open={open}
      onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}
      className="group bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-xl open:shadow-sm transition-shadow"
    >
      <summary className="flex items-center gap-3 px-4 py-3.5 cursor-pointer list-none [&::-webkit-details-marker]:hidden select-none">
        <span className="w-9 h-9 rounded-lg bg-violet-50 dark:bg-violet-950/40 text-violet-700 dark:text-violet-400 flex items-center justify-center shrink-0">
          <Icon className="w-4 h-4" aria-hidden />
        </span>
        <span className="flex-1 min-w-0">
          <span className="block text-sm font-semibold">{title}</span>
          <span className="block text-xs text-[#6E6963] dark:text-zinc-400 truncate group-open:whitespace-normal">{hint}</span>
        </span>
        <ChevronDown className="w-4 h-4 text-[#6E6963] transition-transform group-open:rotate-180" aria-hidden />
      </summary>
      <div className="px-4 pb-4 pt-1">{children}</div>
    </details>
  );
}
