export interface UserProfile {
  id: number;
  uid: string;
  email: string;
  username: string;
  displayName: string;
  bio: string;
  avatarUrl: string;
  coverUrl?: string;
  role: 'user' | 'creator' | 'brand' | 'stylist' | 'agency' | 'moderator' | 'admin';
  isVerified: boolean;
  isSuspended: boolean;
  fashionInterests: string[];
  preferredCategories?: string[];
  favoriteBrands?: string[];
  favoriteStyles?: string[];
  preferredColors: string[];
  genderPreference?: string;
  location: string;
  privacyPrivate: boolean;
  isActive?: boolean;
  points: number;
  streakDays: number;
  onboardingCompleted: boolean;
  followersCount?: number;
  followingCount?: number;
}

export interface UserSummaryCard {
  id: number;
  username: string;
  displayName: string;
  bio?: string;
  avatarUrl: string;
  coverUrl?: string;
  role: string;
  isVerified: boolean;
  location?: string;
  fashionInterests?: string[];
  points?: number;
  followersCount?: number;
  followingCount?: number;
  postsCount?: number;
  isFollowing?: boolean;
}

export interface Product {
  id: number;
  brandId: number;
  brandName?: string;
  brandVerified?: boolean;
  name: string;
  description: string;
  category: string;
  priceInr: number;
  discountPct: number;
  imageUrl: string;
  colors: string[];
  sizes: string[];
  merchantUrl: string;
  inStock: boolean;
  clicksCount: number;
  inWishlist?: boolean;
  tags?: string[];
  attributes?: Record<string, string | string[]>;
}

export interface FeedPost {
  id: number;
  authorId: number;
  title: string;
  caption: string;
  imageUrl: string;
  mediaUrls?: string[];
  videoUrl?: string;
  category: string;
  lookType?: string;
  occasion?: string;
  wornPieces?: Array<{ name: string; brand: string; category: string; color: string; productId?: number }>;
  hashtags: string[];
  taggedProductIds: number[];
  taggedCreatorUsernames?: string[];
  taggedBrandNames?: string[];
  taggedProducts?: Product[];
  isSponsored: boolean;
  sponsorBrandName: string;
  location?: string;
  repostOfPostId?: number | null;
  visibility?: string;
  scheduledAt?: string | null;
  status?: string;
  likesCount: number;
  commentsCount: number;
  savesCount: number;
  sharesCount?: number;
  impressionsCount: number;
  createdAt: string;
  authorUsername: string;
  authorDisplayName: string;
  authorAvatarUrl: string;
  authorVerified: boolean;
  authorRole: string;
  isLiked?: boolean;
  isBookmarked?: boolean;
  isFollowingAuthor?: boolean;
  reactionsSummary?: Record<string, number>;
  myReaction?: string | null;
}

export interface WardrobeItem {
  id: number;
  name: string;
  category: string;
  brand: string;
  color: string;
  size: string;
  priceInr: number;
  imageUrl: string;
  tags: string[];
  isFavorite: boolean;
  wearCount: number;
  isAvailable: boolean;
  aiClassified?: boolean;
  purchaseDate?: string;
  collectionName?: string;
}

export interface OutfitRecord {
  id: number;
  title: string;
  occasion: string;
  season: string;
  itemIds: number[];
  notes: string;
  collageLayout?: Array<{ itemId: number; x: number; y: number; scale: number }>;
  isPublished: boolean;
  createdAt: string;
}

export interface CalendarEntry {
  id: number;
  plannedDate: string;
  eventName: string;
  weatherNote: string;
  outfitId: number | null;
  outfitTitle: string | null;
}

export interface CommunityEvent {
  id: number;
  communityId: number;
  creatorId: number;
  title: string;
  description: string;
  eventDate: string;
  location: string;
  rsvpCount: number;
  myRsvped?: boolean;
}

export interface CommunityJoinRequest {
  id: number;
  communityId: number;
  userId: number;
  username?: string;
  displayName?: string;
  message: string;
  status: string;
  createdAt: string;
}

export interface Community {
  id: number;
  slug: string;
  name: string;
  description: string;
  category: string;
  rules?: string;
  isPrivate: boolean;
  creatorId?: number | null;
  membersCount: number;
  isMember?: boolean;
  hasPendingRequest?: boolean;
  events?: CommunityEvent[];
  pendingRequests?: CommunityJoinRequest[];
}

export interface FashionBattle {
  id: number;
  title: string;
  theme: string;
  votesA: number;
  votesB: number;
  status: string;
  myVote: string | null;
  contenderA: {
    id: number;
    title: string;
    imageUrl: string;
    authorDisplayName: string;
    authorUsername: string;
  } | null;
  contenderB: {
    id: number;
    title: string;
    imageUrl: string;
    authorDisplayName: string;
    authorUsername: string;
  } | null;
}

export interface FashionChallenge {
  id: number;
  title: string;
  description: string;
  category: string;
  frequency: string;
  rewardPoints: number;
  endsAt: string;
  participantsCount: number;
  hasJoined: boolean;
}

export interface CreatorDirectoryItem {
  userId: number;
  username: string;
  displayName: string;
  bio: string;
  avatarUrl: string;
  location: string;
  isVerified: boolean;
  niche: string;
  audienceSize: number;
  engagementRatePct: number;
  ratePerPostInr: number;
  availabilityStatus: string;
  mediaKitSummary: string;
  followersCount?: number;
  followingCount?: number;
  isFollowing?: boolean;
}

export interface BrandItem {
  id: number;
  ownerUserId: number;
  name: string;
  slug: string;
  description: string;
  website: string;
  category: string;
  isVerified: boolean;
  followersCount: number;
  isFollowing?: boolean;
}

export interface CampaignItem {
  id: number;
  brandId: number;
  brandName: string;
  brandVerified: boolean;
  brandOwnerUserId: number;
  title: string;
  description: string;
  objective: string;
  category: string;
  budgetInr: number;
  spentInr: number;
  minFollowers: number;
  deliverables: string;
  platformFeePct: number;
  status: string;
  startDate: string;
  endDate: string;
}

export interface SubscriptionPlan {
  id: number;
  slug: string;
  name: string;
  targetAudience: string;
  monthlyPriceInr: number;
  yearlyPriceInr: number;
  aiCreditsMonthly: number;
  maxWardrobeItems: number;
  platformFeeDiscountPct: number;
  features: string[];
}

export interface SupportTicket {
  id: number;
  userId: number;
  userName?: string;
  userEmail?: string;
  subject: string;
  category: string;
  priority: string;
  message: string;
  status: string;
  adminReply: string;
  createdAt: string;
  updatedAt: string;
}

export interface AdCampaign {
  id: number;
  advertiserUserId: number;
  brandId: number | null;
  brandName?: string;
  title: string;
  targetType: string;
  targetId: number;
  budgetInr: number;
  dailyBudgetInr: number;
  impressionsCount: number;
  clicksCount: number;
  status: string;
  createdAt: string;
}

export interface AgencyClient {
  id: number;
  agencyUserId: number;
  brandId: number;
  brandName: string;
  brandCategory: string;
  brandVerified: boolean;
  retainerInr: number;
  status: string;
  notes: string;
  createdAt: string;
}

export interface CouponItem {
  id: number;
  code: string;
  description: string;
  discountType: string;
  discountValue: number;
  maxUses: number;
  usedCount: number;
  isActive: boolean;
  expiresAt?: string | null;
}
