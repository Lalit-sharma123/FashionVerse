import { count, eq } from 'drizzle-orm';
import { db } from '../db/index.ts';
import {
  adCampaigns,
  brands,
  campaigns,
  communities,
  communityEvents,
  coupons,
  creatorProfiles,
  fashionBattles,
  fashionChallenges,
  follows,
  platformSettings,
  postComments,
  posts,
  productReviews,
  products,
  stylingServices,
  stylists,
  subscriptionPlans,
  users,
  wardrobeItems,
} from '../db/schema.ts';
import { getOrCreateLedgerAccount, recordBalancedLedgerTransfer } from './ledgerService.ts';
import { ensureDemoCatalog } from './demoCatalog.ts';

let seededChecked = false;
let seedingPromise: Promise<void> | null = null;

async function ensureSocialGraphAndExtrasSeeded(): Promise<void> {
  const [{ value: followsCount }] = await db.select({ value: count() }).from(follows);
  const allUsers = await db.select().from(users);
  const byUsername = new Map(allUsers.map((u) => [u.username, u]));
  const ananya = byUsername.get('ananyamehta');
  const kavya = byUsername.get('kavyarao');
  const arjun = byUsername.get('arjunkapoor_style');
  const koraOwner = byUsername.get('koraatelier');

  if (Number(followsCount) === 0 && ananya && kavya && arjun && koraOwner) {
    await db
      .insert(follows)
      .values([
        { followerId: ananya.id, followingId: kavya.id },
        { followerId: ananya.id, followingId: arjun.id },
        { followerId: kavya.id, followingId: ananya.id },
        { followerId: kavya.id, followingId: arjun.id },
        { followerId: arjun.id, followingId: ananya.id },
        { followerId: arjun.id, followingId: kavya.id },
        { followerId: koraOwner.id, followingId: ananya.id },
        { followerId: koraOwner.id, followingId: kavya.id },
      ])
      .onConflictDoNothing();

    // Update cover images and favorite styles/brands on seeded users if blank
    await db
      .update(users)
      .set({
        coverUrl: '/src/assets/images/look_streetwear_mumbai_1797397570570.jpg',
        favoriteStyles: ['Urban Tailoring', 'Monochrome Streetwear'],
        favoriteBrands: ['Kora Atelier', 'NorBlack NorWhite'],
        preferredCategories: ['Jackets', 'Trousers', 'Bags'],
      })
      .where(eq(users.id, ananya.id));
    await db
      .update(users)
      .set({
        coverUrl: '/src/assets/images/look_festive_silk_1797397570962.jpg',
        favoriteStyles: ['Modern Heritage', 'Artisanal Couture'],
        favoriteBrands: ['Kora Atelier', 'Raw Mango'],
        preferredCategories: ['Ethnic Wear', 'Coats'],
      })
      .where(eq(users.id, kavya.id));
    await db
      .update(users)
      .set({
        coverUrl: '/src/assets/images/look_minimal_monochrome_1797397571025.jpg',
        favoriteStyles: ['Architectural Capsule', 'Quiet Luxury'],
        favoriteBrands: ['Kora Atelier'],
        preferredCategories: ['Shirts', 'Coats', 'Trousers'],
      })
      .where(eq(users.id, arjun.id));
  }

  const [{ value: challengesCount }] = await db.select({ value: count() }).from(fashionChallenges);
  if (Number(challengesCount) === 0) {
    const nextWeek = new Date(Date.now() + 7 * 24 * 60 * 60 * 1000);
    const nextMonth = new Date(Date.now() + 25 * 24 * 60 * 60 * 1000);
    await db.insert(fashionChallenges).values([
      {
        title: 'Monsoon Layering Architecture',
        description: 'Style one breathable outer layer over structured trousers or denim for humid evenings.',
        category: 'Streetwear',
        frequency: 'weekly',
        rewardPoints: 200,
        endsAt: nextWeek,
      },
      {
        title: '3-Piece Monochrome Capsule',
        description: 'Build an all-day work-to-gallery look using three tonal pieces from your digital wardrobe.',
        category: 'Minimalist',
        frequency: 'daily',
        rewardPoints: 100,
        endsAt: nextWeek,
      },
      {
        title: 'Heirloom Handloom Remix',
        description: 'Pair a traditional woven textile with contemporary tailored separates.',
        category: 'Ethnic Couture',
        frequency: 'monthly',
        rewardPoints: 350,
        endsAt: nextMonth,
      },
    ]);
  }

  const [{ value: reviewsCount }] = await db.select({ value: count() }).from(productReviews);
  if (Number(reviewsCount) === 0 && ananya && kavya) {
    const prods = await db.select().from(products).limit(3);
    if (prods.length >= 2) {
      await db.insert(productReviews).values([
        {
          productId: prods[0].id,
          userId: ananya.id,
          rating: 5,
          comment: 'Crisp gabardine drape that holds structure even in Mumbai humidity.',
        },
        {
          productId: prods[1].id,
          userId: kavya.id,
          rating: 5,
          comment: 'Sculptural hardware and generous interior proportions for daily studio essentials.',
        },
      ]);
    }
  }

  if (ananya) {
    const [{ value: wCount }] = await db
      .select({ value: count() })
      .from(wardrobeItems)
      .where(eq(wardrobeItems.userId, ananya.id));
    if (Number(wCount) === 0) {
      await db.insert(wardrobeItems).values([
        {
          userId: ananya.id,
          name: 'Slate Relaxed Linen Blazer',
          category: 'Jackets',
          brand: 'Kora Atelier',
          color: 'Slate Gray',
          size: 'M',
          priceInr: 9800,
          imageUrl: '/src/assets/images/look_streetwear_mumbai_1797397570570.jpg',
          isFavorite: true,
          wearCount: 14,
        },
        {
          userId: ananya.id,
          name: 'Obsidian Architectural Top-Handle Bag',
          category: 'Bags',
          brand: 'Kora Atelier',
          color: 'Midnight Black',
          size: 'One Size',
          priceInr: 14200,
          imageUrl: '/src/assets/images/product_sculptural_bag_1797397571543.jpg',
          isFavorite: true,
          wearCount: 22,
        },
      ]);
    }
  }

  const [{ value: cCount }] = await db.select({ value: count() }).from(postComments);
  if (Number(cCount) === 0 && ananya && kavya) {
    const allPosts = await db.select().from(posts).limit(2);
    if (allPosts[0]) {
      const [parent] = await db
        .insert(postComments)
        .values({
          postId: allPosts[0].id,
          authorId: ananya.id,
          content: 'The antique gold zari border against midnight wool trousers balances proportion so well.',
        })
        .returning();
      await db.insert(postComments).values({
        postId: allPosts[0].id,
        authorId: kavya.id,
        parentId: parent.id,
        content: 'Thank you Ananya! Tailoring the trouser hem high keeps the silk drape airy.',
      });
    }
  }

  // Ensure announcement setting exists
  await db
    .insert(platformSettings)
    .values({
      key: 'platform_announcement',
      value:
        'Autumn-Winter Editorial Week is live — use promo code FASHION20 for 20% off Style Insider & Creator Pro.',
      description: 'Global editorial announcement banner displayed at the top of the Fashion Feed',
    })
    .onConflictDoNothing();

  // Ensure promotional coupons exist
  const [{ value: couponsCount }] = await db.select({ value: count() }).from(coupons);
  if (Number(couponsCount) === 0) {
    await db
      .insert(coupons)
      .values([
        {
          code: 'FASHION20',
          description: '20% off any Style Insider, Creator Pro, or Brand plan',
          discountType: 'percent',
          discountValue: 20,
          maxUses: 500,
          isActive: true,
        },
        {
          code: 'ATELIER500',
          description: 'Flat ₹500 editorial welcome credit on paid subscriptions',
          discountType: 'flat',
          discountValue: 500,
          maxUses: 250,
          isActive: true,
        },
      ])
      .onConflictDoNothing();
  }

  // Ensure community events exist
  const [{ value: eventsCount }] = await db.select({ value: count() }).from(communityEvents);
  if (Number(eventsCount) === 0 && ananya && kavya) {
    const comms = await db.select().from(communities).limit(3);
    if (comms.length > 0) {
      await db.insert(communityEvents).values([
        {
          communityId: comms[0].id,
          creatorId: ananya.id,
          title: 'Bandra Courtyard Denim & Tailoring Walk',
          description: 'Casual streetstyle meetup + garment proportion clinic for homegrown denim fans.',
          eventDate: '2026-12-27 17:00 IST',
          location: 'Bandra West, Mumbai',
          rsvpCount: 38,
        },
        {
          communityId: comms[comms.length - 1].id,
          creatorId: kavya.id,
          title: 'Heritage Banarasi Archive Live Salon',
          description: 'Virtual styling workshop covering heirloom textile care and contemporary draping.',
          eventDate: '2027-01-04 19:30 IST',
          location: 'Live Online Showcase',
          rsvpCount: 64,
        },
      ]);
    }
  }

  // Ensure sample promoted ad campaign exists
  const [{ value: adsCount }] = await db.select({ value: count() }).from(adCampaigns);
  if (Number(adsCount) === 0 && koraOwner) {
    const [koraBrand] = await db.select().from(brands).where(eq(brands.ownerUserId, koraOwner.id)).limit(1);
    const [sponsoredPost] = await db.select().from(posts).where(eq(posts.isSponsored, true)).limit(1);
    if (koraBrand && sponsoredPost) {
      await db.insert(adCampaigns).values({
        advertiserUserId: koraOwner.id,
        brandId: koraBrand.id,
        title: 'Kora Atelier AW26 Promoted Editorial Boost',
        targetType: 'post',
        targetId: sponsoredPost.id,
        budgetInr: 15000,
        dailyBudgetInr: 1500,
        impressionsCount: 4120,
        clicksCount: 284,
        status: 'active',
      });
    }
  }
}

export async function ensureSeeded(): Promise<void> {
  if (seededChecked) return;
  if (seedingPromise) return seedingPromise;

  seedingPromise = (async () => {
    try {
      const [{ value: planCount }] = await db.select({ value: count() }).from(subscriptionPlans);
      if (Number(planCount) > 0) {
        await ensureSocialGraphAndExtrasSeeded();
        await ensureDemoCatalog();
        seededChecked = true;
        return;
      }

      // 1. Platform configurable settings
      await db
        .insert(platformSettings)
        .values([
          {
            key: 'campaign_platform_fee_pct',
            value: '15',
            description: 'Platform service fee percentage deducted from completed creator collaborations',
          },
          {
            key: 'affiliate_creator_share_pct',
            value: '70',
            description: 'Creator percentage share of eligible affiliate commissions',
          },
          {
            key: 'stylist_platform_fee_pct',
            value: '15',
            description: 'Platform commission percentage on completed stylist consultations',
          },
          {
            key: 'ai_credit_pack_price_inr',
            value: '299',
            description: 'Price in INR for 50 additional AI Stylist & Virtual Try-On credits',
          },
        ])
        .onConflictDoNothing();

      // 2. Subscription plans
      await db
        .insert(subscriptionPlans)
        .values([
          {
            slug: 'free',
            name: 'Free Explorer',
            targetAudience: 'user',
            monthlyPriceInr: 0,
            yearlyPriceInr: 0,
            aiCreditsMonthly: 25,
            maxWardrobeItems: 40,
            platformFeeDiscountPct: 0,
            features: ['Social fashion feed', '40 digital wardrobe items', '25 monthly AI stylist credits', 'Community voting'],
          },
          {
            slug: 'premium',
            name: 'Style Insider',
            targetAudience: 'user',
            monthlyPriceInr: 499,
            yearlyPriceInr: 4990,
            aiCreditsMonthly: 150,
            maxWardrobeItems: 500,
            platformFeeDiscountPct: 0,
            features: ['500 digital wardrobe items', '150 AI stylist & try-on credits', 'Outfit calendar weather alerts', 'Priority stylist booking'],
          },
          {
            slug: 'pro-creator',
            name: 'Creator Atelier Pro',
            targetAudience: 'creator',
            monthlyPriceInr: 1499,
            yearlyPriceInr: 14990,
            aiCreditsMonthly: 500,
            maxWardrobeItems: 2000,
            platformFeeDiscountPct: 3,
            features: ['Verified creator media kit', '3% lower marketplace fee', 'Affiliate link analytics', '500 monthly AI credits'],
          },
          {
            slug: 'brand-starter',
            name: 'Brand Starter',
            targetAudience: 'brand',
            monthlyPriceInr: 4999,
            yearlyPriceInr: 49990,
            aiCreditsMonthly: 300,
            maxWardrobeItems: 1000,
            platformFeeDiscountPct: 0,
            features: ['Up to 3 active campaigns', 'Creator discovery filters', 'Product catalog tagging', 'Conversion attribution'],
          },
          {
            slug: 'brand-growth',
            name: 'Brand Growth',
            targetAudience: 'brand',
            monthlyPriceInr: 14999,
            yearlyPriceInr: 149990,
            aiCreditsMonthly: 1500,
            maxWardrobeItems: 5000,
            platformFeeDiscountPct: 5,
            features: ['Unlimited creator campaigns', 'Affiliate commission rules', 'Sponsored feed placements', '5% fee reduction'],
          },
        ])
        .onConflictDoNothing();

      // 3. Seeded editorial creators, brand & stylist accounts
      const insertedUsers = await db
        .insert(users)
        .values([
          {
            uid: 'seed_creator_ananya',
            email: 'ananya@fashionverse.in',
            username: 'ananyamehta',
            displayName: 'Ananya Mehta',
            bio: 'Mumbai street tailoring & modern handloom silhouettes. Curating architectural everyday looks.',
            avatarUrl: '/src/assets/images/look_streetwear_mumbai_1797397570570.jpg',
            role: 'creator',
            isVerified: true,
            fashionInterests: ['Streetwear', 'Handloom', 'Minimalist'],
            preferredColors: ['Slate', 'Indigo', 'Ivory'],
            location: 'Mumbai, India',
            points: 1840,
            streakDays: 14,
            onboardingCompleted: true,
          },
          {
            uid: 'seed_creator_kavya',
            email: 'kavya@fashionverse.in',
            username: 'kavyarao',
            displayName: 'Kavya Rao',
            bio: 'Contemporary Indian couture & textile storytelling. Bridging heritage Banarasi weaves with sharp tailoring.',
            avatarUrl: '/src/assets/images/look_festive_silk_1797397570962.jpg',
            role: 'creator',
            isVerified: true,
            fashionInterests: ['Ethnic Couture', 'Luxury', 'Sustainable'],
            preferredColors: ['Ivory', 'Gold', 'Midnight Black'],
            location: 'Jaipur, India',
            points: 2450,
            streakDays: 21,
            onboardingCompleted: true,
          },
          {
            uid: 'seed_stylist_arjun',
            email: 'arjun@fashionverse.in',
            username: 'arjunkapoor_style',
            displayName: 'Arjun Verma',
            bio: 'Editorial wardrobe architect & capsule stylist. 9 years dressing creative directors and founders.',
            avatarUrl: '/src/assets/images/look_minimal_monochrome_1797397571025.jpg',
            role: 'stylist',
            isVerified: true,
            fashionInterests: ['Minimalist', 'Tailoring', 'Capsule Wardrobe'],
            preferredColors: ['Charcoal', 'Ecru', 'Espresso'],
            location: 'New Delhi, India',
            points: 1620,
            streakDays: 9,
            onboardingCompleted: true,
          },
          {
            uid: 'seed_brand_atelier',
            email: 'atelier@koraatelier.in',
            username: 'koraatelier',
            displayName: 'Kora Atelier',
            bio: 'Architectural outerwear, hand-loomed textiles, and botanical leather accessories crafted in India.',
            avatarUrl: '/src/assets/images/product_silk_trench_1797397571676.jpg',
            role: 'brand',
            isVerified: true,
            fashionInterests: ['Luxury', 'Minimalist', 'Sustainable'],
            preferredColors: ['Sand', 'Obsidian', 'Travertine'],
            location: 'Bengaluru, India',
            points: 980,
            streakDays: 5,
            onboardingCompleted: true,
          },
        ])
        .returning();

      const [ananya, kavya, arjun, koraOwner] = insertedUsers;

      // Creator profiles
      await db
        .insert(creatorProfiles)
        .values([
          {
            userId: ananya.id,
            niche: 'Urban Streetwear & Tailored Denim',
            audienceSize: 124000,
            engagementRatePct: 6,
            ratePerPostInr: 22000,
            availabilityStatus: 'available',
            mediaKitSummary: '72% Tier-1 Indian metro audience, 6.2% avg engagement across reels and tagged lookbooks.',
          },
          {
            userId: kavya.id,
            niche: 'Heritage Couture & Festive Fusion',
            audienceSize: 218000,
            engagementRatePct: 7,
            ratePerPostInr: 38000,
            availabilityStatus: 'available',
            mediaKitSummary: 'High-intent luxury & wedding wardrobe audience across Delhi NCR, Mumbai, and Jaipur.',
          },
        ])
        .onConflictDoNothing();

      // Stylist profile & services
      const [arjunStylist] = await db
        .insert(stylists)
        .values({
          userId: arjun.id,
          specialty: 'Capsule Wardrobe & Monochrome Tailoring',
          experienceYears: 9,
          bio: '1-on-1 wardrobe audits, travel packing edits, and executive occasion styling with actionable shoppable boards.',
          hourlyRateInr: 3500,
          ratingAvg: 5,
          reviewsCount: 28,
          isVerified: true,
        })
        .returning();

      await db.insert(stylingServices).values([
        {
          stylistId: arjunStylist.id,
          title: '90-Min Digital Wardrobe Audit & Capsule Edit',
          description: 'Complete review of your uploaded wardrobe items with 15 ready-to-wear outfit formulas.',
          durationMinutes: 90,
          priceInr: 4500,
          deliveryMode: 'online',
        },
        {
          stylistId: arjunStylist.id,
          title: 'Wedding & Festive Trousseau Curation',
          description: 'End-to-end lookbook planning across 4 ceremonies with curated brand sourcing.',
          durationMinutes: 120,
          priceInr: 8500,
          deliveryMode: 'in_person',
        },
      ]);

      // Brand & products
      const [koraBrand] = await db
        .insert(brands)
        .values({
          ownerUserId: koraOwner.id,
          name: 'Kora Atelier',
          slug: 'kora-atelier',
          description: 'Architectural outerwear, hand-loomed textiles, and sculptural leather goods designed in Bengaluru.',
          website: 'https://koraatelier.example',
          category: 'Luxury Contemporary',
          isVerified: true,
          followersCount: 42800,
        })
        .returning();

      const insertedProducts = await db
        .insert(products)
        .values([
          {
            brandId: koraBrand.id,
            name: 'Travertine Gabardine Trench Coat',
            description: 'Double-breasted water-resistant organic cotton gabardine trench with horn buttons and storm flap.',
            category: 'Coats',
            priceInr: 18500,
            discountPct: 10,
            imageUrl: '/src/assets/images/product_silk_trench_1797397571676.jpg',
            colors: ['Sand', 'Warm Beige'],
            sizes: ['XS', 'S', 'M', 'L'],
            merchantUrl: 'https://koraatelier.example/products/travertine-trench',
            inStock: true,
            clicksCount: 312,
          },
          {
            brandId: koraBrand.id,
            name: 'Obsidian Architectural Top-Handle Bag',
            description: 'Full-grain vegetable-tanned calfskin top-handle bag with custom brushed nickel clasp.',
            category: 'Bags',
            priceInr: 14200,
            discountPct: 0,
            imageUrl: '/src/assets/images/product_sculptural_bag_1797397571543.jpg',
            colors: ['Midnight Black'],
            sizes: ['One Size'],
            merchantUrl: 'https://koraatelier.example/products/obsidian-bag',
            inStock: true,
            clicksCount: 489,
          },
          {
            brandId: koraBrand.id,
            name: 'Banarasi Zari Draped Jacket',
            description: 'Hand-woven silk-organza editorial jacket featuring tonal antique gold brocade borders.',
            category: 'Ethnic Wear',
            priceInr: 24900,
            discountPct: 0,
            imageUrl: '/src/assets/images/look_festive_silk_1797397570962.jpg',
            colors: ['Ivory', 'Antique Gold'],
            sizes: ['S', 'M', 'L'],
            merchantUrl: 'https://koraatelier.example/products/banarasi-jacket',
            inStock: true,
            clicksCount: 274,
          },
          {
            brandId: koraBrand.id,
            name: 'Slate Relaxed Linen Blazer',
            description: 'Unstructured Belgian linen blazer tailored for humid coastal climates and effortless layering.',
            category: 'Jackets',
            priceInr: 9800,
            discountPct: 15,
            imageUrl: '/src/assets/images/look_streetwear_mumbai_1797397570570.jpg',
            colors: ['Slate Gray', 'Charcoal'],
            sizes: ['S', 'M', 'L', 'XL'],
            merchantUrl: 'https://koraatelier.example/products/slate-linen-blazer',
            inStock: true,
            clicksCount: 198,
          },
        ])
        .returning();

      // Editorial Posts
      const insertedPosts = await db
        .insert(posts)
        .values([
          {
            authorId: kavya.id,
            title: 'Sandstone & Silk: Modern Heritage Layering',
            caption: 'Pairing an heirloom ivory Banarasi draped jacket with sharp midnight tailored trousers for twilight receptions.',
            imageUrl: '/src/assets/images/look_festive_silk_1797397570962.jpg',
            category: 'Ethnic Couture',
            lookType: 'ootd',
            occasion: 'Wedding',
            wornPieces: [
              { name: 'Banarasi draped jacket', brand: '', category: 'Outerwear', color: 'Ivory' },
              { name: 'Tailored trousers', brand: '', category: 'Bottoms', color: 'Navy' },
            ],
            hashtags: ['#ModernHeritage', '#BanarasiEdit', '#EveningTailoring'],
            taggedProductIds: [insertedProducts[2].id],
            isSponsored: false,
            likesCount: 418,
            commentsCount: 24,
            savesCount: 162,
            impressionsCount: 8420,
          },
          {
            authorId: ananya.id,
            title: 'Bandra Courtyard Uniform: Relaxed Linen & Selvedge',
            caption: 'Unstructured slate linen blazer over crisp white tee and wide-leg raw denim. Built for 32-degree studio commutes.',
            imageUrl: '/src/assets/images/look_streetwear_mumbai_1797397570570.jpg',
            category: 'Streetwear',
            lookType: 'ootd',
            occasion: 'Work',
            wornPieces: [
              { name: 'Unstructured linen blazer', brand: '', category: 'Outerwear', color: 'Charcoal' },
              { name: 'Crew-neck tee', brand: '', category: 'Tops', color: 'White' },
              { name: 'Wide-leg raw denim', brand: '', category: 'Bottoms', color: 'Denim' },
            ],
            hashtags: ['#MumbaiStreetStyle', '#LinenTailoring', '#DenimEdit'],
            taggedProductIds: [insertedProducts[3].id, insertedProducts[1].id],
            isSponsored: true,
            sponsorBrandName: 'Kora Atelier',
            likesCount: 329,
            commentsCount: 19,
            savesCount: 118,
            impressionsCount: 6190,
          },
          {
            authorId: arjun.id,
            title: 'Monochrome Proportions: Travertine Studio Edit',
            caption: 'When silhouette does the work: crisp ivory poplin tucked into double-pleated charcoal wool trousers and horsebit loafers.',
            imageUrl: '/src/assets/images/look_minimal_monochrome_1797397571025.jpg',
            category: 'Minimalist',
            lookType: 'style_tip',
            occasion: 'Work',
            wornPieces: [
              { name: 'Poplin shirt', brand: '', category: 'Tops', color: 'Ivory' },
              { name: 'Double-pleated wool trousers', brand: '', category: 'Bottoms', color: 'Charcoal' },
              { name: 'Horsebit loafers', brand: '', category: 'Footwear', color: 'Black' },
            ],
            hashtags: ['#CapsuleWardrobe', '#MinimalistTailoring', '#OfficeEdit'],
            taggedProductIds: [insertedProducts[0].id],
            isSponsored: false,
            likesCount: 287,
            commentsCount: 14,
            savesCount: 204,
            impressionsCount: 5340,
          },
        ])
        .returning();

      // Communities
      await db.insert(communities).values([
        {
          slug: 'streetwear-india',
          name: 'Indian Streetwear Collective',
          description: 'Sneaker drops, boxy tailoring, homegrown denim, and daily fit checks across Mumbai, Delhi, and Bengaluru.',
          category: 'Streetwear',
          creatorId: ananya.id,
          membersCount: 4820,
        },
        {
          slug: 'minimalist-capsule',
          name: 'Minimalist Capsule Architects',
          description: 'Neutral palettes, natural fabrics, cost-per-wear tracking, and intentional wardrobe curation.',
          category: 'Minimalist',
          creatorId: arjun.id,
          membersCount: 3190,
        },
        {
          slug: 'modern-ethnic-edit',
          name: 'Modern Handloom & Festive Edit',
          description: 'Contemporary draping, Banarasi weaves, wedding guest styling, and artisanal craft spotlights.',
          category: 'Ethnic Wear',
          creatorId: kavya.id,
          membersCount: 6240,
        },
      ]);

      // Fashion Battle
      const endsAt = new Date(Date.now() + 7 * 24 * 60 * 60 * 1000);
      await db.insert(fashionBattles).values({
        title: 'Tailoring Face-Off: Heritage Silk vs. Urban Linen',
        theme: 'Architectural Layering Week',
        contenderAPostId: insertedPosts[0].id,
        contenderBPostId: insertedPosts[1].id,
        votesA: 148,
        votesB: 132,
        status: 'active',
        endsAt,
      });

      // Brand Campaign
      await db.insert(campaigns).values({
        brandId: koraBrand.id,
        title: 'Autumn-Winter Outerwear & Sculptural Carry Edit',
        description: 'Seeking editorial creators to style our Travertine Gabardine Trench and Obsidian Top-Handle Bag in natural architectural settings.',
        objective: 'Product Discovery & Affiliate Conversions',
        category: 'Luxury Contemporary',
        budgetInr: 250000,
        spentInr: 45000,
        minFollowers: 10000,
        deliverables: '2 Lookbook Posts + 1 Styling Breakdown Reel with Product Tags',
        platformFeePct: 15,
        status: 'open',
        startDate: '2026-12-01',
        endDate: '2027-01-31',
      });

      // Seed initial ledger transaction so analytics charts have verified baseline entries
      const platformRevAcc = await getOrCreateLedgerAccount(null, 'platform_revenue');
      const brandBillingAcc = await getOrCreateLedgerAccount(koraOwner.id, 'brand_billing');
      await recordBalancedLedgerTransfer({
        debitAccountId: brandBillingAcc.id,
        creditAccountId: platformRevAcc.id,
        amountInr: 14999,
        referenceType: 'subscription',
        referenceId: 'seed_brand_growth_1',
        description: 'Kora Atelier — Brand Growth Monthly Subscription',
        idempotencyKey: 'seed_brand_growth_1',
      });

      await ensureSocialGraphAndExtrasSeeded();
      await ensureDemoCatalog();
      seededChecked = true;
    } catch (err) {
      console.error('Seed initialization failed:', err);
      throw err;
    } finally {
      seedingPromise = null;
    }
  })();

  return seedingPromise;
}
