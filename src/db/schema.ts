import {
  boolean,
  index,
  integer,
  jsonb,
  pgTable,
  real,
  serial,
  text,
  timestamp,
  uniqueIndex,
} from 'drizzle-orm/pg-core';
import { sql } from 'drizzle-orm';

// ==========================================
// 1. IDENTITY, PROFILES & RBAC
// ==========================================

export const users = pgTable('users', {
  id: serial('id').primaryKey(),
  uid: text('uid').notNull().unique(),
  email: text('email').notNull(),
  username: text('username').notNull().unique(),
  displayName: text('display_name').notNull(),
  bio: text('bio').default('').notNull(),
  avatarUrl: text('avatar_url').default('').notNull(),
  coverUrl: text('cover_url').default('').notNull(),
  role: text('role').default('user').notNull(), // user | creator | brand | stylist | agency | moderator | admin
  isVerified: boolean('is_verified').default(false).notNull(),
  isSuspended: boolean('is_suspended').default(false).notNull(),
  fashionInterests: jsonb('fashion_interests').$type<string[]>().default([]).notNull(),
  preferredCategories: jsonb('preferred_categories').$type<string[]>().default([]).notNull(),
  favoriteBrands: jsonb('favorite_brands').$type<string[]>().default([]).notNull(),
  favoriteStyles: jsonb('favorite_styles').$type<string[]>().default([]).notNull(),
  preferredColors: jsonb('preferred_colors').$type<string[]>().default([]).notNull(),
  genderPreference: text('gender_preference').default('').notNull(),
  location: text('location').default('Mumbai, India').notNull(),
  privacyPrivate: boolean('privacy_private').default(false).notNull(),
  isActive: boolean('is_active').default(true).notNull(),
  points: integer('points').default(100).notNull(),
  streakDays: integer('streak_days').default(1).notNull(),
  onboardingCompleted: boolean('onboarding_completed').default(false).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

export const blockedUsers = pgTable(
  'blocked_users',
  {
    id: serial('id').primaryKey(),
    blockerId: integer('blocker_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    blockedId: integer('blocked_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('blocked_users_unique').on(table.blockerId, table.blockedId)],
);

export const mutedUsers = pgTable(
  'muted_users',
  {
    id: serial('id').primaryKey(),
    muterId: integer('muter_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    mutedId: integer('muted_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('muted_users_unique').on(table.muterId, table.mutedId)],
);

export const verificationRequests = pgTable('verification_requests', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  targetRole: text('target_role').notNull(), // creator | brand | stylist | agency
  businessName: text('business_name').default('').notNull(),
  portfolioUrl: text('portfolio_url').default('').notNull(),
  notes: text('notes').default('').notNull(),
  status: text('status').default('pending').notNull(), // pending | approved | rejected
  reviewedByUserId: integer('reviewed_by_user_id').references(() => users.id, { onDelete: 'set null' }),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const userSessions = pgTable('user_sessions', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  userAgent: text('user_agent').default('Web Browser').notNull(),
  ipHint: text('ip_hint').default('').notNull(),
  lastActiveAt: timestamp('last_active_at').defaultNow().notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

// ==========================================
// 2. SOCIAL FASHION NETWORK
// ==========================================

export const posts = pgTable('posts', {
  id: serial('id').primaryKey(),
  authorId: integer('author_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  title: text('title').notNull(),
  caption: text('caption').notNull(),
  imageUrl: text('image_url').default('').notNull(),
  mediaUrls: jsonb('media_urls').$type<string[]>().default([]).notNull(),
  videoUrl: text('video_url').default('').notNull(),
  category: text('category').default('Streetwear').notNull(),
  // Fashion-first metadata: what kind of look this is, what it was worn for and the pieces in it.
  lookType: text('look_type').default('ootd').notNull(), // ootd | fit_check | style_tip | haul | grwm | thrift_find
  occasion: text('occasion').default('').notNull(),
  wornPieces: jsonb('worn_pieces')
    .$type<Array<{ name: string; brand: string; category: string; color: string; productId?: number }>>()
    .default([])
    .notNull(),
  hashtags: jsonb('hashtags').$type<string[]>().default([]).notNull(),
  taggedProductIds: jsonb('tagged_product_ids').$type<number[]>().default([]).notNull(),
  taggedCreatorUsernames: jsonb('tagged_creator_usernames').$type<string[]>().default([]).notNull(),
  taggedBrandNames: jsonb('tagged_brand_names').$type<string[]>().default([]).notNull(),
  isSponsored: boolean('is_sponsored').default(false).notNull(),
  sponsorBrandName: text('sponsor_brand_name').default('').notNull(),
  location: text('location').default('').notNull(),
  repostOfPostId: integer('repost_of_post_id'),
  visibility: text('visibility').default('public').notNull(), // public | private
  scheduledAt: timestamp('scheduled_at'),
  status: text('status').default('published').notNull(), // published | draft | scheduled | removed
  likesCount: integer('likes_count').default(0).notNull(),
  commentsCount: integer('comments_count').default(0).notNull(),
  savesCount: integer('saves_count').default(0).notNull(),
  sharesCount: integer('shares_count').default(0).notNull(),
  impressionsCount: integer('impressions_count').default(0).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

export const postReactions = pgTable(
  'post_reactions',
  {
    id: serial('id').primaryKey(),
    postId: integer('post_id')
      .references(() => posts.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    emoji: text('emoji').notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('post_reactions_unique').on(table.postId, table.userId)],
);

export const postLikes = pgTable(
  'post_likes',
  {
    id: serial('id').primaryKey(),
    postId: integer('post_id')
      .references(() => posts.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('post_likes_unique').on(table.postId, table.userId)],
);

export const postBookmarks = pgTable(
  'post_bookmarks',
  {
    id: serial('id').primaryKey(),
    postId: integer('post_id')
      .references(() => posts.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    collectionName: text('collection_name').default('Saved Looks').notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('post_bookmarks_unique').on(table.postId, table.userId)],
);

export const postComments = pgTable('post_comments', {
  id: serial('id').primaryKey(),
  postId: integer('post_id')
    .references(() => posts.id, { onDelete: 'cascade' })
    .notNull(),
  authorId: integer('author_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  parentId: integer('parent_id'),
  content: text('content').notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const follows = pgTable(
  'follows',
  {
    id: serial('id').primaryKey(),
    followerId: integer('follower_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    followingId: integer('following_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('follows_unique').on(table.followerId, table.followingId)],
);

// ==========================================
// 3. DIGITAL WARDROBE, OUTFIT STUDIO & CALENDAR
// ==========================================

export const wardrobeItems = pgTable('wardrobe_items', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  name: text('name').notNull(),
  category: text('category').notNull(),
  brand: text('brand').default('').notNull(),
  color: text('color').default('Neutral').notNull(),
  size: text('size').default('M').notNull(),
  priceInr: integer('price_inr').default(0).notNull(),
  imageUrl: text('image_url').default('').notNull(),
  tags: jsonb('tags').$type<string[]>().default([]).notNull(),
  isFavorite: boolean('is_favorite').default(false).notNull(),
  wearCount: integer('wear_count').default(0).notNull(),
  isAvailable: boolean('is_available').default(true).notNull(),
  aiClassified: boolean('ai_classified').default(false).notNull(),
  purchaseDate: text('purchase_date').default('').notNull(),
  collectionName: text('collection_name').default('Main Closet').notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const outfits = pgTable('outfits', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  title: text('title').notNull(),
  occasion: text('occasion').default('Casual').notNull(),
  season: text('season').default('All Season').notNull(),
  itemIds: jsonb('item_ids').$type<number[]>().default([]).notNull(),
  notes: text('notes').default('').notNull(),
  collageLayout: jsonb('collage_layout')
    .$type<Array<{ itemId: number; x: number; y: number; scale: number }>>()
    .default([])
    .notNull(),
  isPublished: boolean('is_published').default(false).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const outfitCalendar = pgTable('outfit_calendar', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  outfitId: integer('outfit_id').references(() => outfits.id, { onDelete: 'set null' }),
  plannedDate: text('planned_date').notNull(), // YYYY-MM-DD
  eventName: text('event_name').notNull(),
  weatherNote: text('weather_note').default('').notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

// ==========================================
// 4. COMMUNITIES & FASHION BATTLES
// ==========================================

export const communities = pgTable('communities', {
  id: serial('id').primaryKey(),
  slug: text('slug').notNull().unique(),
  name: text('name').notNull(),
  description: text('description').notNull(),
  category: text('category').notNull(),
  rules: text('rules').default('Be respectful, constructive, and credit original creators.').notNull(),
  isPrivate: boolean('is_private').default(false).notNull(),
  creatorId: integer('creator_id').references(() => users.id, { onDelete: 'set null' }),
  membersCount: integer('members_count').default(1).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const communityMembers = pgTable(
  'community_members',
  {
    id: serial('id').primaryKey(),
    communityId: integer('community_id')
      .references(() => communities.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    role: text('role').default('member').notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('community_members_unique').on(table.communityId, table.userId)],
);

export const communityPosts = pgTable('community_posts', {
  id: serial('id').primaryKey(),
  communityId: integer('community_id')
    .references(() => communities.id, { onDelete: 'cascade' })
    .notNull(),
  authorId: integer('author_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  title: text('title').notNull(),
  content: text('content').notNull(),
  postType: text('post_type').default('discussion').notNull(), // discussion | rate_my_outfit | poll
  votesA: integer('votes_a').default(0).notNull(),
  votesB: integer('votes_b').default(0).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const communityVotes = pgTable(
  'community_votes',
  {
    id: serial('id').primaryKey(),
    communityPostId: integer('community_post_id')
      .references(() => communityPosts.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    choice: text('choice').notNull(), // A | B
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('community_votes_unique').on(table.communityPostId, table.userId)],
);

export const communityJoinRequests = pgTable(
  'community_join_requests',
  {
    id: serial('id').primaryKey(),
    communityId: integer('community_id')
      .references(() => communities.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    message: text('message').default('').notNull(),
    status: text('status').default('pending').notNull(), // pending | approved | rejected
    reviewedByUserId: integer('reviewed_by_user_id').references(() => users.id, { onDelete: 'set null' }),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('community_join_req_unique').on(table.communityId, table.userId)],
);

export const communityEvents = pgTable('community_events', {
  id: serial('id').primaryKey(),
  communityId: integer('community_id')
    .references(() => communities.id, { onDelete: 'cascade' })
    .notNull(),
  creatorId: integer('creator_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  title: text('title').notNull(),
  description: text('description').notNull(),
  eventDate: text('event_date').notNull(),
  location: text('location').default('Online Showcase').notNull(),
  rsvpCount: integer('rsvp_count').default(0).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const communityEventRsvps = pgTable(
  'community_event_rsvps',
  {
    id: serial('id').primaryKey(),
    eventId: integer('event_id')
      .references(() => communityEvents.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('community_event_rsvp_unique').on(table.eventId, table.userId)],
);

export const fashionBattles = pgTable('fashion_battles', {
  id: serial('id').primaryKey(),
  title: text('title').notNull(),
  theme: text('theme').notNull(),
  contenderAPostId: integer('contender_a_post_id')
    .references(() => posts.id, { onDelete: 'cascade' })
    .notNull(),
  contenderBPostId: integer('contender_b_post_id')
    .references(() => posts.id, { onDelete: 'cascade' })
    .notNull(),
  votesA: integer('votes_a').default(0).notNull(),
  votesB: integer('votes_b').default(0).notNull(),
  status: text('status').default('active').notNull(),
  endsAt: timestamp('ends_at').notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const battleVotes = pgTable(
  'battle_votes',
  {
    id: serial('id').primaryKey(),
    battleId: integer('battle_id')
      .references(() => fashionBattles.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    choice: text('choice').notNull(), // A | B
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('battle_votes_unique').on(table.battleId, table.userId)],
);

export const fashionChallenges = pgTable('fashion_challenges', {
  id: serial('id').primaryKey(),
  title: text('title').notNull(),
  description: text('description').notNull(),
  category: text('category').default('Styling').notNull(),
  frequency: text('frequency').default('weekly').notNull(), // daily | weekly | monthly
  rewardPoints: integer('reward_points').default(150).notNull(),
  endsAt: timestamp('ends_at').notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const challengeParticipants = pgTable(
  'challenge_participants',
  {
    id: serial('id').primaryKey(),
    challengeId: integer('challenge_id')
      .references(() => fashionChallenges.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    entryNote: text('entry_note').default('').notNull(),
    score: integer('score').default(10).notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('challenge_part_unique').on(table.challengeId, table.userId)],
);

// ==========================================
// 5. BRANDS, PRODUCTS & AFFILIATE COMMERCE
// ==========================================

export const brands = pgTable('brands', {
  id: serial('id').primaryKey(),
  ownerUserId: integer('owner_user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  name: text('name').notNull(),
  slug: text('slug').notNull().unique(),
  description: text('description').notNull(),
  website: text('website').default('').notNull(),
  category: text('category').default('Contemporary').notNull(),
  isVerified: boolean('is_verified').default(false).notNull(),
  followersCount: integer('followers_count').default(0).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const products = pgTable('products', {
  id: serial('id').primaryKey(),
  brandId: integer('brand_id')
    .references(() => brands.id, { onDelete: 'cascade' })
    .notNull(),
  name: text('name').notNull(),
  description: text('description').notNull(),
  category: text('category').notNull(),
  priceInr: integer('price_inr').notNull(),
  discountPct: integer('discount_pct').default(0).notNull(),
  imageUrl: text('image_url').default('').notNull(),
  colors: jsonb('colors').$type<string[]>().default([]).notNull(),
  sizes: jsonb('sizes').$type<string[]>().default([]).notNull(),
  merchantUrl: text('merchant_url').default('https://fashionverse.shop').notNull(),
  inStock: boolean('in_stock').default(true).notNull(),
  clicksCount: integer('clicks_count').default(0).notNull(),
  // Search tags and structured attributes (fabric, fit, pattern, occasion, care…), set by the brand or the Listing Assistant.
  tags: jsonb('tags').$type<string[]>().default([]).notNull(),
  attributes: jsonb('attributes').$type<Record<string, string | string[]>>().default({}).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const wishlists = pgTable(
  'wishlists',
  {
    id: serial('id').primaryKey(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    productId: integer('product_id')
      .references(() => products.id, { onDelete: 'cascade' })
      .notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('wishlists_unique').on(table.userId, table.productId)],
);

export const brandFollows = pgTable(
  'brand_follows',
  {
    id: serial('id').primaryKey(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    brandId: integer('brand_id')
      .references(() => brands.id, { onDelete: 'cascade' })
      .notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('brand_follows_unique').on(table.userId, table.brandId)],
);

export const productReviews = pgTable('product_reviews', {
  id: serial('id').primaryKey(),
  productId: integer('product_id')
    .references(() => products.id, { onDelete: 'cascade' })
    .notNull(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  rating: integer('rating').default(5).notNull(),
  comment: text('comment').notNull(),
  fitFeedback: text('fit_feedback').default('').notNull(), // '' | runs_small | true_to_size | runs_large
  sizePurchased: text('size_purchased').default('').notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const affiliateLinks = pgTable('affiliate_links', {
  id: serial('id').primaryKey(),
  creatorId: integer('creator_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  productId: integer('product_id')
    .references(() => products.id, { onDelete: 'cascade' })
    .notNull(),
  trackingCode: text('tracking_code').notNull().unique(),
  clicksCount: integer('clicks_count').default(0).notNull(),
  conversionsCount: integer('conversions_count').default(0).notNull(),
  commissionRatePct: integer('commission_rate_pct').default(10).notNull(), // Merchant %
  creatorSharePct: integer('creator_share_pct').default(70).notNull(), // Creator split % of commission
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const affiliateEvents = pgTable('affiliate_events', {
  id: serial('id').primaryKey(),
  linkId: integer('link_id')
    .references(() => affiliateLinks.id, { onDelete: 'cascade' })
    .notNull(),
  eventType: text('event_type').notNull(), // click | conversion | refund
  orderAmountInr: integer('order_amount_inr').default(0).notNull(),
  totalCommissionInr: integer('total_commission_inr').default(0).notNull(),
  creatorShareInr: integer('creator_share_inr').default(0).notNull(),
  platformShareInr: integer('platform_share_inr').default(0).notNull(),
  status: text('status').default('recorded').notNull(), // recorded | approved | adjusted
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

// ==========================================
// 6. CREATOR MARKETPLACE & CAMPAIGNS
// ==========================================

export const creatorProfiles = pgTable('creator_profiles', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull()
    .unique(),
  niche: text('niche').default('Editorial & Streetwear').notNull(),
  audienceSize: integer('audience_size').default(0).notNull(),
  engagementRatePct: integer('engagement_rate_pct').default(4).notNull(), // stored * 1 or integer %
  ratePerPostInr: integer('rate_per_post_inr').default(15000).notNull(),
  availabilityStatus: text('availability_status').default('available').notNull(),
  mediaKitSummary: text('media_kit_summary').default('').notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const campaigns = pgTable('campaigns', {
  id: serial('id').primaryKey(),
  brandId: integer('brand_id')
    .references(() => brands.id, { onDelete: 'cascade' })
    .notNull(),
  title: text('title').notNull(),
  description: text('description').notNull(),
  objective: text('objective').default('Brand Awareness & Sales').notNull(),
  category: text('category').default('Contemporary').notNull(),
  budgetInr: integer('budget_inr').notNull(),
  spentInr: integer('spent_inr').default(0).notNull(),
  minFollowers: integer('min_followers').default(1000).notNull(),
  deliverables: text('deliverables').default('1 Editorial Reel + 2 Tagged Outfit Posts').notNull(),
  platformFeePct: integer('platform_fee_pct').default(15).notNull(),
  status: text('status').default('open').notNull(), // open | active | completed | paused
  startDate: text('start_date').notNull(),
  endDate: text('end_date').notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const campaignApplications = pgTable(
  'campaign_applications',
  {
    id: serial('id').primaryKey(),
    campaignId: integer('campaign_id')
      .references(() => campaigns.id, { onDelete: 'cascade' })
      .notNull(),
    creatorId: integer('creator_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    pitch: text('pitch').notNull(),
    proposedRateInr: integer('proposed_rate_inr').notNull(),
    counterOfferInr: integer('counter_offer_inr'),
    negotiationNotes: text('negotiation_notes').default('').notNull(),
    status: text('status').default('pending').notNull(), // pending | countered | accepted | rejected
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('campaign_app_unique').on(table.campaignId, table.creatorId)],
);

export const collaborations = pgTable('collaborations', {
  id: serial('id').primaryKey(),
  campaignId: integer('campaign_id')
    .references(() => campaigns.id, { onDelete: 'cascade' })
    .notNull(),
  brandId: integer('brand_id')
    .references(() => brands.id, { onDelete: 'cascade' })
    .notNull(),
  creatorId: integer('creator_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  agreedAmountInr: integer('agreed_amount_inr').notNull(),
  platformFeePct: integer('platform_fee_pct').default(15).notNull(),
  deliverableUrl: text('deliverable_url').default('').notNull(),
  deliverableNotes: text('deliverable_notes').default('').notNull(),
  contractTerms: text('contract_terms')
    .default('Standard FashionVerse Creator Usage Rights & #Sponsored Disclosure')
    .notNull(),
  status: text('status').default('active').notNull(), // active | submitted | approved | disputed | completed | cancelled
  createdAt: timestamp('created_at').defaultNow().notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

export const campaignInvitations = pgTable('campaign_invitations', {
  id: serial('id').primaryKey(),
  campaignId: integer('campaign_id')
    .references(() => campaigns.id, { onDelete: 'cascade' })
    .notNull(),
  brandId: integer('brand_id')
    .references(() => brands.id, { onDelete: 'cascade' })
    .notNull(),
  creatorId: integer('creator_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  message: text('message').default('').notNull(),
  offeredRateInr: integer('offered_rate_inr').notNull(),
  status: text('status').default('pending').notNull(), // pending | accepted | declined
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const disputes = pgTable('disputes', {
  id: serial('id').primaryKey(),
  collaborationId: integer('collaboration_id')
    .references(() => collaborations.id, { onDelete: 'cascade' })
    .notNull(),
  raisedByUserId: integer('raised_by_user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  reason: text('reason').notNull(),
  status: text('status').default('open').notNull(), // open | resolved
  resolutionNotes: text('resolution_notes').default('').notNull(),
  outcome: text('outcome').default('none').notNull(), // none | release_creator | refund_brand
  resolvedByUserId: integer('resolved_by_user_id').references(() => users.id, { onDelete: 'set null' }),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

// ==========================================
// 7. MONETIZATION, SUBSCRIPTIONS & DOUBLE-ENTRY LEDGER
// ==========================================

export const subscriptionPlans = pgTable('subscription_plans', {
  id: serial('id').primaryKey(),
  slug: text('slug').notNull().unique(),
  name: text('name').notNull(),
  targetAudience: text('target_audience').notNull(), // user | creator | brand
  monthlyPriceInr: integer('monthly_price_inr').notNull(),
  yearlyPriceInr: integer('yearly_price_inr').notNull(),
  aiCreditsMonthly: integer('ai_credits_monthly').notNull(),
  maxWardrobeItems: integer('max_wardrobe_items').notNull(),
  platformFeeDiscountPct: integer('platform_fee_discount_pct').default(0).notNull(),
  features: jsonb('features').$type<string[]>().default([]).notNull(),
  isActive: boolean('is_active').default(true).notNull(),
});

export const subscriptions = pgTable('subscriptions', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  planId: integer('plan_id')
    .references(() => subscriptionPlans.id)
    .notNull(),
  billingCycle: text('billing_cycle').default('monthly').notNull(),
  couponCode: text('coupon_code').default('').notNull(),
  discountInr: integer('discount_inr').default(0).notNull(),
  status: text('status').default('active').notNull(), // active | cancelled | expired
  currentPeriodEnd: timestamp('current_period_end').notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const coupons = pgTable('coupons', {
  id: serial('id').primaryKey(),
  code: text('code').notNull().unique(),
  description: text('description').default('').notNull(),
  discountType: text('discount_type').default('percent').notNull(), // percent | flat
  discountValue: integer('discount_value').notNull(),
  maxUses: integer('max_uses').default(1000).notNull(),
  usedCount: integer('used_count').default(0).notNull(),
  isActive: boolean('is_active').default(true).notNull(),
  expiresAt: timestamp('expires_at'),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const adCampaigns = pgTable('ad_campaigns', {
  id: serial('id').primaryKey(),
  advertiserUserId: integer('advertiser_user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  brandId: integer('brand_id').references(() => brands.id, { onDelete: 'set null' }),
  title: text('title').notNull(),
  targetType: text('target_type').default('post').notNull(), // post | product
  targetId: integer('target_id').notNull(),
  budgetInr: integer('budget_inr').notNull(),
  dailyBudgetInr: integer('daily_budget_inr').default(500).notNull(),
  impressionsCount: integer('impressions_count').default(0).notNull(),
  clicksCount: integer('clicks_count').default(0).notNull(),
  status: text('status').default('active').notNull(), // active | paused | completed
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const agencyClients = pgTable(
  'agency_clients',
  {
    id: serial('id').primaryKey(),
    agencyUserId: integer('agency_user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    brandId: integer('brand_id')
      .references(() => brands.id, { onDelete: 'cascade' })
      .notNull(),
    retainerInr: integer('retainer_inr').default(25000).notNull(),
    status: text('status').default('active').notNull(), // active | pending (awaiting brand owner) | declined | paused
    notes: text('notes').default('').notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('agency_clients_unique').on(table.agencyUserId, table.brandId)],
);

export const ledgerAccounts = pgTable(
  'ledger_accounts',
  {
    id: serial('id').primaryKey(),
    userId: integer('user_id').references(() => users.id, { onDelete: 'set null' }),
    accountType: text('account_type').notNull(), // creator_payable | stylist_payable | brand_billing | platform_revenue | escrow
    currency: text('currency').default('INR').notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [
    // One account per user and type, so balances can never be split across duplicates.
    uniqueIndex('ledger_accounts_user_type_unique')
      .on(table.userId, table.accountType)
      .where(sql`${table.userId} IS NOT NULL`),
    // One shared escrow and one platform revenue account. (Accounts orphaned by deleted users also have a null user.)
    uniqueIndex('ledger_accounts_system_type_unique')
      .on(table.accountType)
      .where(sql`${table.userId} IS NULL AND ${table.accountType} IN ('escrow', 'platform_revenue')`),
  ],
);

export const ledgerEntries = pgTable('ledger_entries', {
  id: serial('id').primaryKey(),
  transactionGroupId: text('transaction_group_id').notNull(),
  accountId: integer('account_id')
    .references(() => ledgerAccounts.id, { onDelete: 'cascade' })
    .notNull(),
  direction: text('direction').notNull(), // credit | debit
  amountInr: integer('amount_inr').notNull(),
  referenceType: text('reference_type').notNull(), // subscription | campaign | affiliate | booking | payout | ai_credits
  referenceId: text('reference_id').notNull(),
  description: text('description').notNull(),
  idempotencyKey: text('idempotency_key').notNull().unique(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const payoutRequests = pgTable('payout_requests', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  amountInr: integer('amount_inr').notNull(),
  payoutMethod: text('payout_method').notNull(),
  status: text('status').default('pending').notNull(), // pending | approved | paid | rejected
  processedByUserId: integer('processed_by_user_id').references(() => users.id, { onDelete: 'set null' }),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

// ==========================================
// 8. STYLIST BOOKING MARKETPLACE
// ==========================================

export const stylists = pgTable('stylists', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull()
    .unique(),
  specialty: text('specialty').notNull(),
  experienceYears: integer('experience_years').default(3).notNull(),
  bio: text('bio').notNull(),
  hourlyRateInr: integer('hourly_rate_inr').default(2500).notNull(),
  ratingAvg: integer('rating_avg').default(5).notNull(),
  reviewsCount: integer('reviews_count').default(0).notNull(),
  availabilitySlots: jsonb('availability_slots')
    .$type<string[]>()
    .default(['Mon 11:00 AM IST', 'Wed 4:00 PM IST', 'Sat 11:00 AM IST'])
    .notNull(),
  isVerified: boolean('is_verified').default(false).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const stylingServices = pgTable('styling_services', {
  id: serial('id').primaryKey(),
  stylistId: integer('stylist_id')
    .references(() => stylists.id, { onDelete: 'cascade' })
    .notNull(),
  title: text('title').notNull(),
  description: text('description').notNull(),
  durationMinutes: integer('duration_minutes').default(60).notNull(),
  priceInr: integer('price_inr').notNull(),
  deliveryMode: text('delivery_mode').default('online').notNull(), // online | in_person
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const bookings = pgTable('bookings', {
  id: serial('id').primaryKey(),
  serviceId: integer('service_id')
    .references(() => stylingServices.id, { onDelete: 'cascade' })
    .notNull(),
  stylistId: integer('stylist_id')
    .references(() => stylists.id, { onDelete: 'cascade' })
    .notNull(),
  clientUserId: integer('client_user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  scheduledSlot: text('scheduled_slot').notNull(),
  notes: text('notes').default('').notNull(),
  amountInr: integer('amount_inr').notNull(),
  platformFeePct: integer('platform_fee_pct').default(15).notNull(),
  status: text('status').default('confirmed').notNull(), // pending | confirmed | completed | cancelled
  reviewRating: integer('review_rating'),
  reviewText: text('review_text'),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

// ==========================================
// 9. MESSAGING, NOTIFICATIONS, MODERATION & ADMIN
// ==========================================

export const conversations = pgTable('conversations', {
  id: serial('id').primaryKey(),
  title: text('title').default('').notNull(),
  isGroup: boolean('is_group').default(false).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const conversationMembers = pgTable(
  'conversation_members',
  {
    id: serial('id').primaryKey(),
    conversationId: integer('conversation_id')
      .references(() => conversations.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('conv_members_unique').on(table.conversationId, table.userId)],
);

export const messages = pgTable('messages', {
  id: serial('id').primaryKey(),
  conversationId: integer('conversation_id')
    .references(() => conversations.id, { onDelete: 'cascade' })
    .notNull(),
  senderId: integer('sender_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  content: text('content').notNull(),
  sharedPostId: integer('shared_post_id').references(() => posts.id, { onDelete: 'set null' }),
  sharedProductId: integer('shared_product_id').references(() => products.id, { onDelete: 'set null' }),
  isRead: boolean('is_read').default(false).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const notifications = pgTable('notifications', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  type: text('type').notNull(),
  title: text('title').notNull(),
  body: text('body').notNull(),
  isRead: boolean('is_read').default(false).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const notificationPreferences = pgTable('notification_preferences', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull()
    .unique(),
  emailFollows: boolean('email_follows').default(true).notNull(),
  emailComments: boolean('email_comments').default(true).notNull(),
  emailCampaigns: boolean('email_campaigns').default(true).notNull(),
  pushMessages: boolean('push_messages').default(true).notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

export const reports = pgTable('reports', {
  id: serial('id').primaryKey(),
  reporterId: integer('reporter_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  targetType: text('target_type').notNull(), // post | user | collaboration | dispute
  targetId: integer('target_id').notNull(),
  reason: text('reason').notNull(),
  status: text('status').default('open').notNull(), // open | resolved | dismissed
  resolutionNotes: text('resolution_notes').default('').notNull(),
  resolvedByUserId: integer('resolved_by_user_id').references(() => users.id, { onDelete: 'set null' }),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

export const supportTickets = pgTable('support_tickets', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  subject: text('subject').notNull(),
  category: text('category').default('general').notNull(), // general | billing | safety | creator_payout | technical
  priority: text('priority').default('normal').notNull(), // low | normal | high
  message: text('message').notNull(),
  status: text('status').default('open').notNull(), // open | in_progress | resolved
  adminReply: text('admin_reply').default('').notNull(),
  resolvedByUserId: integer('resolved_by_user_id').references(() => users.id, { onDelete: 'set null' }),
  createdAt: timestamp('created_at').defaultNow().notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

export const platformSettings = pgTable('platform_settings', {
  id: serial('id').primaryKey(),
  key: text('key').notNull().unique(),
  value: text('value').notNull(),
  description: text('description').default('').notNull(),
  updatedByUserId: integer('updated_by_user_id').references(() => users.id, { onDelete: 'set null' }),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

export const auditLogs = pgTable('audit_logs', {
  id: serial('id').primaryKey(),
  actorUserId: integer('actor_user_id').references(() => users.id, { onDelete: 'set null' }),
  action: text('action').notNull(),
  entityType: text('entity_type').notNull(),
  entityId: text('entity_id').notNull(),
  details: jsonb('details').$type<Record<string, unknown>>().default({}).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

// ==========================================
// 10. AI CREDITS & USAGE TRACKING
// ==========================================

export const aiCredits = pgTable('ai_credits', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull()
    .unique(),
  balance: integer('balance').default(25).notNull(),
  monthlyUsed: integer('monthly_used').default(0).notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

export const aiRequests = pgTable('ai_requests', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull(),
  feature: text('feature').notNull(), // stylist_chat | outfit_generate | outfit_analyze | visual_search | virtual_tryon
  creditsSpent: integer('credits_spent').default(1).notNull(),
  promptSummary: text('prompt_summary').notNull(),
  responseJson: jsonb('response_json').$type<Record<string, unknown>>().default({}).notNull(),
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

// ==========================================
// STORIES (24-hour photo posts)
// ==========================================

export const stories = pgTable(
  'stories',
  {
    id: serial('id').primaryKey(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    mediaUrl: text('media_url').notNull(),
    caption: text('caption').default('').notNull(),
    kind: text('kind').default('ootd').notNull(), // ootd | fit_check | new_in | style_tip | behind_seams
    productId: integer('product_id').references(() => products.id, { onDelete: 'set null' }),
    createdAt: timestamp('created_at').defaultNow().notNull(),
    expiresAt: timestamp('expires_at').notNull(),
  },
  (table) => [index('stories_user_expires_idx').on(table.userId, table.expiresAt)],
);

export const storyViews = pgTable(
  'story_views',
  {
    id: serial('id').primaryKey(),
    storyId: integer('story_id')
      .references(() => stories.id, { onDelete: 'cascade' })
      .notNull(),
    viewerId: integer('viewer_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    viewedAt: timestamp('viewed_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('story_views_unique').on(table.storyId, table.viewerId)],
);

// ==========================================
// EMAIL + PASSWORD SIGN-IN (kept apart from `users` so hashes never leave the auth code)
// ==========================================

export const userCredentials = pgTable('user_credentials', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull()
    .unique(),
  email: text('email').notNull().unique(), // stored lower-case
  passwordHash: text('password_hash').notNull(),
  // Bumped on "sign out everywhere" and password change; tokens carrying an older value stop working.
  sessionVersion: integer('session_version').default(1).notNull(),
  failedAttempts: integer('failed_attempts').default(0).notNull(),
  lockedUntil: timestamp('locked_until'),
  createdAt: timestamp('created_at').defaultNow().notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

// ==========================================
// SHOP THE LOOK: garments detected in a post, matched to catalog products
// ==========================================

export interface LookItem {
  label: string; // e.g. "Beige double-breasted trench"
  category: string;
  color: string;
  x: number; // hotspot centre, 0..1 from the left of the cover image
  y: number; // 0..1 from the top
  productIds: number[]; // best catalog matches first
}

export const postLooks = pgTable('post_looks', {
  id: serial('id').primaryKey(),
  postId: integer('post_id')
    .references(() => posts.id, { onDelete: 'cascade' })
    .notNull()
    .unique(),
  items: jsonb('items').$type<LookItem[]>().default([]).notNull(),
  source: text('source').default('ai').notNull(), // ai | tags | text
  createdAt: timestamp('created_at').defaultNow().notNull(),
});

// ==========================================
// FIT SCORE: body measurements and size charts
// ==========================================

export const fitProfiles = pgTable('fit_profiles', {
  id: serial('id').primaryKey(),
  userId: integer('user_id')
    .references(() => users.id, { onDelete: 'cascade' })
    .notNull()
    .unique(),
  heightCm: integer('height_cm'),
  weightKg: integer('weight_kg'),
  chestCm: integer('chest_cm'),
  waistCm: integer('waist_cm'),
  hipCm: integer('hip_cm'),
  usualTopSize: text('usual_top_size').default('').notNull(),
  usualBottomSize: text('usual_bottom_size').default('').notNull(),
  // Advanced Fit & Size Intelligence (optional extra measurements, cm)
  shoulderCm: integer('shoulder_cm'),
  inseamCm: integer('inseam_cm'),
  sleeveCm: integer('sleeve_cm'),
  fitPreference: text('fit_preference').default('regular').notNull(), // slim | regular | relaxed
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

/** Per-size body measurements in cm, e.g. { "M": { "chest": 96, "waist": 81, "hip": 99 } }. */
export const productSizeCharts = pgTable('product_size_charts', {
  id: serial('id').primaryKey(),
  productId: integer('product_id')
    .references(() => products.id, { onDelete: 'cascade' })
    .notNull()
    .unique(),
  chart: jsonb('chart')
    .$type<Record<string, { chest?: number; waist?: number; hip?: number; length?: number; shoulder?: number; sleeve?: number; inseam?: number }>>()
    .notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

// ==========================================
// OCCASION PLANNER
// ==========================================

export const occasionPlans = pgTable(
  'occasion_plans',
  {
    id: serial('id').primaryKey(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    occasion: text('occasion').notNull(), // haldi | mehendi | sangeet | wedding | reception | diwali | navratri | eid | office | date | travel | party | other
    title: text('title').notNull(),
    eventDate: text('event_date').default('').notNull(), // YYYY-MM-DD
    city: text('city').default('').notNull(),
    role: text('role').default('guest').notNull(), // guest | family | bride | groom | host
    budgetInr: integer('budget_inr').default(0).notNull(),
    notes: text('notes').default('').notNull(),
    plan: jsonb('plan').$type<Record<string, unknown>>().default({}).notNull(), // generated looks
    createdAt: timestamp('created_at').defaultNow().notNull(),
    updatedAt: timestamp('updated_at').defaultNow().notNull(),
  },
  (table) => [index('occasion_plans_user_idx').on(table.userId)],
);

// ==========================================
// "WHICH ONE?" STYLE POLLS
// ==========================================

export const stylePolls = pgTable(
  'style_polls',
  {
    id: serial('id').primaryKey(),
    authorId: integer('author_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    question: text('question').notNull(),
    optionALabel: text('option_a_label').default('').notNull(),
    optionAImageUrl: text('option_a_image_url').notNull(),
    optionAProductId: integer('option_a_product_id').references(() => products.id, { onDelete: 'set null' }),
    optionBLabel: text('option_b_label').default('').notNull(),
    optionBImageUrl: text('option_b_image_url').notNull(),
    optionBProductId: integer('option_b_product_id').references(() => products.id, { onDelete: 'set null' }),
    expiresAt: timestamp('expires_at').notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [index('style_polls_expires_idx').on(table.expiresAt)],
);

export const stylePollVotes = pgTable(
  'style_poll_votes',
  {
    id: serial('id').primaryKey(),
    pollId: integer('poll_id')
      .references(() => stylePolls.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    choice: text('choice').notNull(), // a | b
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [uniqueIndex('style_poll_votes_unique').on(table.pollId, table.userId)],
);

// ==========================================
// RESELL & RENT (pre-loved marketplace)
// ==========================================

export const resaleListings = pgTable(
  'resale_listings',
  {
    id: serial('id').primaryKey(),
    sellerId: integer('seller_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    wardrobeItemId: integer('wardrobe_item_id').references(() => wardrobeItems.id, { onDelete: 'set null' }),
    title: text('title').notNull(),
    description: text('description').default('').notNull(),
    category: text('category').notNull(),
    brand: text('brand').default('').notNull(),
    size: text('size').default('').notNull(),
    color: text('color').default('').notNull(),
    condition: text('condition').notNull(), // new_with_tags | like_new | good | fair
    listingType: text('listing_type').notNull(), // sell | rent | both
    priceInr: integer('price_inr').default(0).notNull(), // sale price
    rentPerDayInr: integer('rent_per_day_inr').default(0).notNull(),
    depositInr: integer('deposit_inr').default(0).notNull(),
    city: text('city').default('').notNull(),
    imageUrls: jsonb('image_urls').$type<string[]>().default([]).notNull(),
    status: text('status').default('active').notNull(), // active | reserved | sold | removed
    viewsCount: integer('views_count').default(0).notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
    updatedAt: timestamp('updated_at').defaultNow().notNull(),
  },
  (table) => [index('resale_listings_status_idx').on(table.status, table.createdAt)],
);

export const resaleRequests = pgTable(
  'resale_requests',
  {
    id: serial('id').primaryKey(),
    listingId: integer('listing_id')
      .references(() => resaleListings.id, { onDelete: 'cascade' })
      .notNull(),
    buyerId: integer('buyer_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    requestType: text('request_type').notNull(), // buy | rent
    offerInr: integer('offer_inr').notNull(), // buy: offered price; rent: total rent for the dates
    rentFrom: text('rent_from').default('').notNull(), // YYYY-MM-DD
    rentTo: text('rent_to').default('').notNull(),
    message: text('message').default('').notNull(),
    status: text('status').default('pending').notNull(), // pending | accepted | declined | cancelled | completed
    commissionInr: integer('commission_inr').default(0).notNull(), // platform fee, set when completed
    conversationId: integer('conversation_id').references(() => conversations.id, { onDelete: 'set null' }),
    createdAt: timestamp('created_at').defaultNow().notNull(),
    updatedAt: timestamp('updated_at').defaultNow().notNull(),
  },
  (table) => [index('resale_requests_listing_idx').on(table.listingId)],
);

// ==========================================
// ADVANCED FIT & SIZE INTELLIGENCE
// Written by the web app (Express); read by the Python fit-engine, which also writes
// fit_predictions and fit_model_versions. Measurements are in cm.
// ==========================================

export type FitArea = 'chest' | 'waist' | 'hip' | 'shoulder' | 'sleeve' | 'inseam' | 'length';
export type FitLabel = 'tight' | 'perfect' | 'loose';

/** Garment properties a brand sets per product. Size values live in product_size_charts.chart. */
export const productFitSpecs = pgTable('product_fit_specs', {
  id: serial('id').primaryKey(),
  productId: integer('product_id')
    .references(() => products.id, { onDelete: 'cascade' })
    .notNull()
    .unique(),
  chartType: text('chart_type').default('body').notNull(), // body (fits these body measurements) | garment (flat garment measurements)
  fabricStretch: text('fabric_stretch').default('low').notNull(), // none | low | medium | high
  fitType: text('fit_type').default('regular').notNull(), // slim | regular | relaxed | oversized
  fabric: text('fabric').default('').notNull(),
  updatedAt: timestamp('updated_at').defaultNow().notNull(),
});

/**
 * A signed-in shopper's click-out to a brand store. The fv_ref code travels in the merchant URL;
 * the brand reports back which refs became orders or returns, which makes fit feedback verified.
 */
export const fitPurchases = pgTable(
  'fit_purchases',
  {
    id: serial('id').primaryKey(),
    ref: text('ref').notNull().unique(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    productId: integer('product_id')
      .references(() => products.id, { onDelete: 'cascade' })
      .notNull(),
    brandId: integer('brand_id')
      .references(() => brands.id, { onDelete: 'cascade' })
      .notNull(),
    size: text('size').default('').notNull(),
    status: text('status').default('clicked').notNull(), // clicked | purchased | returned | exchanged | cancelled
    returnReason: text('return_reason').default('').notNull(), // '' | too_small | too_large | fit_issue | quality | not_as_described | changed_mind | other
    bodySnapshot: jsonb('body_snapshot').$type<Record<string, unknown>>(), // fit profile at click time
    confirmedAt: timestamp('confirmed_at'),
    createdAt: timestamp('created_at').defaultNow().notNull(),
    updatedAt: timestamp('updated_at').defaultNow().notNull(),
  },
  (table) => [
    index('fit_purchases_user_product_idx').on(table.userId, table.productId),
    index('fit_purchases_brand_idx').on(table.brandId, table.status),
  ],
);

/** How a garment actually fitted, overall and per body area. One per user, product and size. */
export const fitFeedback = pgTable(
  'fit_feedback',
  {
    id: serial('id').primaryKey(),
    userId: integer('user_id')
      .references(() => users.id, { onDelete: 'cascade' })
      .notNull(),
    productId: integer('product_id')
      .references(() => products.id, { onDelete: 'cascade' })
      .notNull(),
    purchaseId: integer('purchase_id').references(() => fitPurchases.id, { onDelete: 'set null' }),
    sizeWorn: text('size_worn').notNull(),
    overall: text('overall').notNull(), // tight | perfect | loose
    areas: jsonb('areas').$type<Partial<Record<FitArea, FitLabel>>>().default({}).notNull(),
    returned: boolean('returned').default(false).notNull(),
    returnReason: text('return_reason').default('').notNull(),
    comment: text('comment').default('').notNull(),
    verified: boolean('verified').default(false).notNull(), // linked to a brand-confirmed purchase of this size
    bodySnapshot: jsonb('body_snapshot').$type<Record<string, unknown>>().notNull(), // fit profile when submitted
    createdAt: timestamp('created_at').defaultNow().notNull(),
    updatedAt: timestamp('updated_at').defaultNow().notNull(),
  },
  (table) => [
    uniqueIndex('fit_feedback_unique').on(table.userId, table.productId, table.sizeWorn),
    index('fit_feedback_product_idx').on(table.productId),
  ],
);

/** Every prediction served, for monitoring (confidence, engine mix, agreement with later feedback). */
export const fitPredictions = pgTable(
  'fit_predictions',
  {
    id: serial('id').primaryKey(),
    userId: integer('user_id').references(() => users.id, { onDelete: 'set null' }),
    productId: integer('product_id')
      .references(() => products.id, { onDelete: 'cascade' })
      .notNull(),
    recommendedSize: text('recommended_size'),
    confidence: real('confidence').default(0).notNull(),
    engine: text('engine').notNull(), // rules | ml
    modelVersion: text('model_version'),
    sizes: jsonb('sizes').$type<Record<string, unknown>>().default({}).notNull(), // per-size probabilities
    features: jsonb('features').$type<Record<string, unknown>>(), // body measurements used (for drift)
    latencyMs: integer('latency_ms').default(0).notNull(),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [index('fit_predictions_created_idx').on(table.createdAt), index('fit_predictions_user_product_idx').on(table.userId, table.productId)],
);

/** Trained model registry. Exactly zero or one row has status 'active'. */
export const fitModelVersions = pgTable('fit_model_versions', {
  id: serial('id').primaryKey(),
  version: text('version').notNull().unique(),
  algorithm: text('algorithm').notNull(), // lightgbm | xgboost
  status: text('status').default('candidate').notNull(), // candidate | active | retired | rejected
  dataSource: text('data_source').default('production').notNull(), // production | synthetic
  trainSamples: integer('train_samples').default(0).notNull(),
  testSamples: integer('test_samples').default(0).notNull(),
  metrics: jsonb('metrics').$type<Record<string, unknown>>().default({}).notNull(),
  featureSchema: jsonb('feature_schema').$type<Record<string, unknown>>().default({}).notNull(),
  artifactPath: text('artifact_path').notNull(),
  notes: text('notes').default('').notNull(),
  trainedAt: timestamp('trained_at').defaultNow().notNull(),
  activatedAt: timestamp('activated_at'),
});

/** One row per training job (queued by the API or the scheduler, run by a Celery worker). */
export const fitTrainingRuns = pgTable(
  'fit_training_runs',
  {
    id: serial('id').primaryKey(),
    taskId: text('task_id'), // Celery task id
    source: text('source').default('production').notNull(), // production | synthetic
    trigger: text('trigger').default('manual').notNull(), // manual | scheduled | cli
    status: text('status').default('queued').notNull(), // queued | running | succeeded | failed | skipped
    requestedSamples: integer('requested_samples'),
    version: text('version'), // model version produced, if any
    message: text('message').default('').notNull(),
    trainThreads: integer('train_threads'),
    durationMs: integer('duration_ms'),
    peakMemoryMb: integer('peak_memory_mb'),
    createdAt: timestamp('created_at').defaultNow().notNull(),
    startedAt: timestamp('started_at'),
    finishedAt: timestamp('finished_at'),
  },
  (table) => [index('fit_training_runs_status_idx').on(table.status, table.createdAt)],
);

// ==========================================
// LISTING ASSISTANT
// ==========================================

/** One published Listing Assistant change: the fields before and after, so the brand can undo it. */
export const listingRevisions = pgTable(
  'listing_revisions',
  {
    id: serial('id').primaryKey(),
    productId: integer('product_id')
      .references(() => products.id, { onDelete: 'cascade' })
      .notNull(),
    userId: integer('user_id').references(() => users.id, { onDelete: 'set null' }),
    before: jsonb('before').$type<Record<string, unknown>>().notNull(),
    after: jsonb('after').$type<Record<string, unknown>>().notNull(),
    source: text('source').default('assistant').notNull(), // model | rules | manual
    scoreBefore: integer('score_before'),
    scoreAfter: integer('score_after'),
    createdAt: timestamp('created_at').defaultNow().notNull(),
  },
  (table) => [index('listing_revisions_product_idx').on(table.productId, table.createdAt)],
);
