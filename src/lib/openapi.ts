export const fashionVerseOpenApiSpec = {
  openapi: '3.0.3',
  info: {
    title: 'FashionVerse REST API v1',
    version: '1.0.0',
    description:
      'Production-grade Fashion Social Network, Digital Wardrobe, AI Stylist, Creator-Brand-Agency Marketplace, Stylist Booking, and Double-Entry Financial Ledger API.',
  },
  servers: [{ url: '/api/v1' }],
  components: {
    securitySchemes: {
      BearerAuth: {
        type: 'http',
        scheme: 'bearer',
        bearerFormat: 'Firebase ID Token',
      },
    },
  },
  tags: [
    { name: 'Identity & Safety' },
    { name: 'Social Feed & Search' },
    { name: 'Wardrobe & Outfit Studio' },
    { name: 'Communities, Battles & Challenges' },
    { name: 'Creator, Brand & Agency Marketplace' },
    { name: 'Monetization, Coupons & Ledger' },
    { name: 'AI Styling Studio' },
    { name: 'Moderation & Admin' },
  ],
  paths: {
    '/auth/me': { get: { tags: ['Identity & Safety'], summary: 'Get authenticated profile, credits, subscription & follower counts' } },
    '/auth/me/onboarding': { put: { tags: ['Identity & Safety'], summary: 'Update profile preferences and onboarding settings' } },
    '/users/directory': { get: { tags: ['Identity & Safety'], summary: 'Search member directory with follower stats' } },
    '/profiles/{username}': { get: { tags: ['Identity & Safety'], summary: 'Get public/private user profile, lookbooks, wardrobe preview & badges' } },
    '/users/{id}/follow': { post: { tags: ['Identity & Safety'], summary: 'Toggle follow/unfollow user' } },
    '/users/{id}/block': { post: { tags: ['Identity & Safety'], summary: 'Toggle user block' } },
    '/users/{id}/mute': { post: { tags: ['Identity & Safety'], summary: 'Toggle user mute from feed' } },
    '/support-tickets': {
      get: { tags: ['Identity & Safety'], summary: 'List support tickets for current user' },
      post: { tags: ['Identity & Safety'], summary: 'Submit a new support ticket' },
    },
    '/feed': { get: { tags: ['Social Feed & Search'], summary: 'Personalized / Trending / Following / Drafts lookbook feed with platform announcement' } },
    '/posts': { post: { tags: ['Social Feed & Search'], summary: 'Publish, draft, or schedule a lookbook post (supports multi-image & video)' } },
    '/search': { get: { tags: ['Social Feed & Search'], summary: 'Unified search across posts, creators, brands, products, and communities' } },
    '/wardrobe': { get: { tags: ['Wardrobe & Outfit Studio'], summary: 'Fetch user digital wardrobe items' } },
    '/outfits': {
      get: { tags: ['Wardrobe & Outfit Studio'], summary: 'List composed outfits' },
      post: { tags: ['Wardrobe & Outfit Studio'], summary: 'Save a new outfit collage & notes' },
    },
    '/communities': {
      get: { tags: ['Communities, Battles & Challenges'], summary: 'List communities, discussions, private join requests, and events' },
      post: { tags: ['Communities, Battles & Challenges'], summary: 'Create a public or private style community' },
    },
    '/communities/{id}/events': { post: { tags: ['Communities, Battles & Challenges'], summary: 'Host a community showcase or styling meetup event' } },
    '/challenges': {
      get: { tags: ['Communities, Battles & Challenges'], summary: 'List fashion challenges and gamification leaderboard' },
      post: { tags: ['Communities, Battles & Challenges'], summary: 'Launch a new fashion challenge (creator/moderator/admin)' },
    },
    '/campaigns': {
      get: { tags: ['Creator, Brand & Agency Marketplace'], summary: 'Browse brand collaboration campaigns' },
      post: { tags: ['Creator, Brand & Agency Marketplace'], summary: 'Launch a brand or agency-managed campaign' },
    },
    '/applications/{id}/counter': { post: { tags: ['Creator, Brand & Agency Marketplace'], summary: 'Propose counter-offer rate on creator application' } },
    '/agency/clients': {
      get: { tags: ['Creator, Brand & Agency Marketplace'], summary: 'List agency managed client brands' },
      post: { tags: ['Creator, Brand & Agency Marketplace'], summary: 'Onboard or link a client brand to agency roster' },
    },
    '/ads': {
      get: { tags: ['Monetization, Coupons & Ledger'], summary: 'List promoted post/product ad campaigns' },
      post: { tags: ['Monetization, Coupons & Ledger'], summary: 'Launch and fund a promoted post/product campaign' },
    },
    '/coupons/validate': { get: { tags: ['Monetization, Coupons & Ledger'], summary: 'Validate a subscription promo coupon code' } },
    '/subscriptions/checkout': { post: { tags: ['Monetization, Coupons & Ledger'], summary: 'Subscribe to plan with optional coupon & double-entry ledger transfer' } },
    '/ai/wardrobe/classify': { post: { tags: ['AI Styling Studio'], summary: 'Auto-classify garment image/text into wardrobe metadata' } },
    '/ai/stylist/chat': { post: { tags: ['AI Styling Studio'], summary: 'Personalized wardrobe-aware AI fashion consultation' } },
    '/admin/overview': { get: { tags: ['Moderation & Admin'], summary: 'Platform revenue, escrow, active subscriptions, tickets, and moderation metrics' } },
  },
};
