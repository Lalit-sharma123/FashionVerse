# FashionVerse: features and use cases

FashionVerse is a fashion social network with shopping, styling and a creator economy built in. People share looks, find out what to wear and where to buy it, and sell or rent clothes they no longer wear. Creators earn from their influence. Brands reach buyers at the moment they are deciding what to wear. The platform earns from commissions, subscriptions, advertising and AI credits.

This document lists every feature in the project and shows how each kind of user uses it. For setup and running instructions, see `backend/README.md` and `backend/docs/DEPLOYMENT.md`.

## Contents

1. [Who it is for](#who-it-is-for)
2. [Features](#features)
3. [Use cases](#use-cases)
4. [How the platform earns money](#how-the-platform-earns-money)
5. [How the project is organised](#how-the-project-is-organised)
6. [Current limitations](#current-limitations)

---

## Who it is for

| User type | What they come for |
|---|---|
| **Shopper / fashion lover** (`user`) | Outfit ideas, knowing what fits, planning looks for occasions, buying, and reselling their own clothes |
| **Creator** (`creator`) | Growing an audience, brand deals, affiliate earnings, a media kit |
| **Brand** (`brand`) | Reaching buyers, running creator campaigns and ads, testing designs, sales analytics |
| **Agency** (`agency`) | Managing several creators or brands from one account |
| **Stylist** (`stylist`) | Selling styling services and taking bookings |
| **Moderator / support / admin** | Keeping the platform safe, handling disputes and payouts, running settings |

---

## Features

### 1. Accounts and profiles

| Feature | What it does |
|---|---|
| Email and password sign-in | Sign up and log in without any outside service. Sessions last 7 days. Includes "sign out everywhere", password change, and an account lock after repeated wrong passwords |
| Style onboarding | New users pick their interests, preferred categories, colours, brands and account type (enthusiast, creator, brand, stylist) |
| Profiles | Instagram-style profile: picture with a **+** to change it, bio, posts grid, wardrobe, saved items, portfolio, followers and following |
| Badges and points | Style points, daily streaks and achievement badges (e.g. "Tastemaker", "Lookbook Contributor") |
| Verification | Creators, brands and stylists apply for a verified badge, and admins approve or reject |
| Privacy | Private accounts, blocking, muting, notification preferences, account deactivation and deletion |
| Creator profile | Niche, audience size, engagement rate, rate per post and availability, used as a media kit for brands |

### 2. Social feed

| Feature | What it does |
|---|---|
| Home feed | For you / Following / Trending / Latest tabs with category filters (Streetwear, Minimalist, Ethnic Couture, Tailoring, Sustainable…) |
| Posts | Photo carousels and video, captions, hashtags, location, tagged products, creators and brands. Drafts and scheduled posts |
| Interactions | Like (with double-tap), reactions, comments with replies, save to bookmarks, share, repost |
| Stories | 24-hour photo stories with captions, a full-screen viewer with progress bars, a seen/unseen ring, and a list of who viewed yours |
| "Which one?" polls | Post two outfit options (photos or products) and followers vote. Results appear after you vote. Brands use polls to test designs before producing them |
| Direct messages | An inbox with unread counts, one-to-one chats, and sharing posts and products in chat. Respects blocks |
| Notifications | Likes, comments, follows, collaboration updates and more, with "mark all read" |
| Search and Explore | Search people, posts, hashtags and products. Explore shows trending creators and looks |
| Reporting | Report posts, comments or users to moderators |

### 3. Shopping

| Feature | What it does |
|---|---|
| **AI Shopping Assistant** | Describe what you need in your own words ("something breathable for a summer office, under ₹5,000, size M"). It checks the whole catalogue, keeps only what fits your budget, size, occasion and colours, and shows the 3 best matches with a match %, what fits and any trade-off. It asks one narrowing question at a time (who it's for, the kind of piece, occasion, budget, size, colour). You can remove any filter with one tap. When nothing fits exactly, it says so and shows the closest options. It uses your fit-profile size and style preference when you're signed in, and the self-hosted text model when one is set up (rules otherwise). Reached from the menu or the banner in Explore |
| Product catalog | Brand products with price, discount, colours, sizes and stock, plus a "Shop at Merchant" link to the brand's store |
| Product page | Photos, sale price with discount, reviews with star ratings, similar pieces, and side-by-side comparison of products |
| Reviews | One review per person (posting again updates it), star rating, "size you bought" and "how did it fit?" |
| **Shop the Look** | On any post, tap "Shop the look" to see each garment as a numbered dot, matched to products you can buy, plus a "Get the look for less" row of cheaper alternatives. Uses the creator's tagged products, the AI vision model, or text matching |
| **Fit Score** | "Your size: M, 86% match, runs slightly small (4 of 6 buyers)". Worked out from your measurements, the brand's size chart and other buyers' fit feedback |
| **Fit & Size Intelligence** | Save a body profile once (height, weight, chest, waist, hips, shoulders, inseam, sleeve, fit preference). On every clothing product you see the best size with a confidence, each size coloured tight / perfect / loose, and for the selected size how it fits **each body area** (e.g. chest regular, shoulders tight) with body vs garment centimetres and a plain-language explanation. It uses the brand's size chart (body or garment measurements), fabric stretch, the cut (slim/regular/relaxed/oversized), your fit preference, reviews and verified fit feedback. Runs in the Python **fit-engine** service, measurement-based at first and a LightGBM/XGBoost model once enough verified data exists |
| **Verified fit feedback** | "Bought it? How did it fit?": size worn, overall fit, fit per body area, returned and why. When you click through to a brand store while signed in, the link carries a reference code; when the brand reports that order, your feedback is marked **Verified purchase** |
| Wishlist | Save products for later |
| Visual search | Upload a photo or describe a look to find similar catalog products |
| Affiliate links | Creators get tracked links. Clicks and sales are counted for commission |

### 4. Wardrobe and styling

| Feature | What it does |
|---|---|
| Digital wardrobe | Photograph and catalogue your clothes by category, colour, brand, size and price. Tracks favourites and how often you wear each item |
| AI wardrobe tagging | The AI reads a garment photo and fills in its category, colour and tags |
| Outfit studio | Combine wardrobe pieces into outfit boards and publish them as posts |
| Style calendar | Schedule outfits on dates |
| **Occasion Planner** | Plan for 22 occasions: haldi, mehendi, sangeet, wedding, reception, Diwali, Navratri, Eid, Holi, Durga Puja, Onam, office, date night, travel and more. Shows a countdown to upcoming festivals. Each plan gets 2–3 complete looks: your own wardrobe first, then products to buy within your budget, with palette, accessories, grooming tips and etiquette ("what to avoid") |
| AI Stylist | Chat with a fashion stylist, generate outfits for a brief, and get feedback on an outfit photo |
| Virtual try-on | Preview a product on your own photo (needs the optional AI service) |
| Recommendations | Personalised product and look suggestions from your interests and activity |

### 5. Pre-loved: resell and rent

| Feature | What it does |
|---|---|
| List from your wardrobe | One tap on a wardrobe item ("Sell or rent") turns it into a listing with its photo and details already filled in |
| Sell, rent or both | Sale price, or rent per day with a deposit. Condition (new with tags, like new, good, fair), size and city. A price hint helps you pick a fair price |
| Browse | Search and filter by type, category, size, city and price, then sort |
| Requests | Make an offer or request rental dates. The seller can accept, decline or complete. Rental dates can't overlap, and accepting a sale reserves the item |
| Built-in chat | Every request opens a chat between buyer and seller, with automatic status messages |
| Platform fee | 10% of a sale and 15% of a rental is recorded when the deal completes |

### 6. Community

| Feature | What it does |
|---|---|
| Communities | Public or approval-based groups with posts, votes, events and RSVPs |
| Style battles | Two looks go head to head and the community votes |
| Challenges | Themed challenges (e.g. a weekly theme) that people join with posts |
| Leaderboards | Top creators and contributors by points (Python backend) |

### 7. Creator economy

| Feature | What it does |
|---|---|
| Creator Hub | Earnings, collaborations, invitations, affiliate links and analytics in one place |
| Brand campaigns | Brands publish campaigns. Creators apply, or brands invite creators directly |
| Collaborations | Negotiate (counter-offers), accept, sign a contract, submit deliverables, approve, and raise a dispute or cancel if needed |
| Earnings and payouts | Earnings are held, then released to an available balance. Creators request payouts and admins process them. All money is recorded in a double-entry ledger |
| Creator analytics | Views, likes, comments, saves, followers, affiliate clicks and conversions |

### 8. Brands and agencies

| Feature | What it does |
|---|---|
| Brand portal | Create a brand, add and edit products, run campaigns, view brand analytics and export reports |
| Ads | Promote a post or product with a total and daily budget, with click tracking |
| **AI Listing Assistant** | Brand portal → Listing Assistant. Scores every product 0–100 (content, attributes, sizing, discovery) and lists what is wrong: missing fabric or colours, placeholder or short descriptions, titles in capitals or without the product type, a category that contradicts the title, a description or photo that contradicts the colour or fabric, no search tags, and size charts that are missing, incomplete or inconsistent (e.g. M smaller than S). Shows catalogue health (average score, products needing work, missing size charts). **Improve** writes a better title, description, category, colours, sizes, search tags and attributes (fabric, fit, pattern, occasion, gender, neckline, sleeve, length, care) with the self-hosted model, reading the photo when a vision model is set up, or with built-in rules. The seller ticks and edits each field and sees the score change live; nothing is published until they confirm, and **Undo** restores the previous version. **New listing with AI**: upload a photo, price and a few rough details; the assistant drafts the full listing for review. Guesses are marked "Check"; it never invents measurements, and AI copy that names a different fabric or product is discarded. Fabric and fit flow into the fit engine; tags and attributes feed search, the product page and the Shopping Assistant. 1 AI credit per AI-written suggestion |
| Size charts and fit specs | Brands enter per-size measurements (chest, waist, hips, shoulders, sleeve, inseam, length) as body or garment measurements, plus fabric stretch, cut and fabric, in Brand portal → Fit & sizing |
| **Fit & sizing dashboard** | Orders, size-related return rate, perfect-fit rate and verified feedback; per product: returns by reason, tight/perfect/loose split, the body area causing problems, a per-size breakdown and a suggestion (e.g. "runs small at the shoulder: add 2 cm or advise one size up"). Brands import orders and returns (by reference code) as CSV |
| Design-test polls | Brand accounts get a "Brand" badge on polls and see a clear result summary |
| Agency workspace | Agencies manage a list of creator or brand clients |

### 9. Stylists

| Feature | What it does |
|---|---|
| Stylist directory | Browse stylists with their specialities and ratings |
| Services and availability | Stylists publish packages (price, duration) and their available time slots |
| Bookings | Book, cancel and complete consultations |

### 10. Subscriptions and AI credits

| Plan | Monthly AI credits | For |
|---|---|---|
| Free Explorer | 25 | Everyone |
| Style Insider | 150 | Fashion lovers who use AI styling often |
| Creator Atelier Pro | 500 | Creators |
| Brand Starter | 300 | Small brands |
| Brand Growth | 1,500 | Growing brands |

AI credits pay for AI features (stylist chat, outfit generation, image analysis, visual search, try-on, AI occasion plans). Users can top up credits. Coupons give discounts on plans. Checkout goes through Razorpay, confirmed by a signed webhook.

### 11. Trust, safety and administration

| Feature | What it does |
|---|---|
| Moderation | Report queue, content removal, user suspension |
| Disputes | Collaboration disputes handled by admins |
| Verifications | Approve or reject creator, brand and stylist applications |
| Support tickets | Users open tickets; support staff resolve them |
| Admin console | Platform overview, users and roles, payouts, coupons, ads review, platform settings and announcements, audit log |
| **Fit models** (admin) | Training readiness, model versions with accuracy, precision, recall, F1 and confusion matrix compared with the rules engine, Train now (real or synthetic data), Activate/Deactivate, and monitoring: predictions by engine, average confidence, real accuracy against later feedback, and drift in shoppers' measurements |
| Roles and permissions | 8 roles (user, creator, brand, stylist, agency, moderator, support, admin) with a permission matrix. See `backend/docs/RBAC.md` |
| Rate limits | Limits on writes, AI requests and sign-in attempts |

### 12. Platform and technology

| Area | Details |
|---|---|
| Self-hosted AI | Runs on your own GPU models through any OpenAI-compatible server (vLLM, Ollama, llama.cpp): **gpt-oss-120b** for text, a **Qwen vision model** for photos. No paid AI API is required. Every AI feature also has a rule-based fallback, so the app works even when the models are offline |
| Uploads | Profile pictures and story or listing photos. The server checks the real file type and accepts only JPEG, PNG, WebP or GIF up to 7 MB |
| Database | PostgreSQL (no cloud database needed) |
| Docker | One command (`docker compose up -d --build`) starts the web app, API, workers, Postgres, Redis and Qdrant. Database setup runs automatically |
| Interface | Instagram-inspired layout, light and dark mode, works on phones (bottom tab bar plus a ☰ menu of all sections) |

---

## Use cases

### Ananya, a fashion lover in Mumbai

1. She signs up, picks "Streetwear" and "Minimalist" in onboarding, and adds her clothes to her **digital wardrobe** (the AI tags each photo).
2. Her cousin's wedding is in three weeks. In the **Occasion Planner** she creates a plan for "Sangeet", sets a ₹8,000 budget and generates looks. She gets two outfits built mostly from her own wardrobe, plus a jacket to buy that fits the budget.
3. She isn't sure between two outfits, so she posts a **"Which one?" poll**. Her friends vote, and the emerald one wins.
4. Before buying the jacket she checks **Fit Score**: "Your size: S, 90% match, runs slightly large". She orders an S through **Shop at Merchant**.
5. After the wedding she **lists her old lehenga for rent** at ₹600/day from her wardrobe. Someone in Pune requests it for three days, and they arrange it in the built-in chat.
6. She starts a new job and asks the **Shopping Assistant** for "breathable office clothes under ₹5,000, size M". Instead of scrolling the whole catalogue, she gets two picks with the reasons they fit, taps "Womenswear" when asked, and saves one to her wishlist.

### Kavya, a creator in Jaipur

1. She posts a look and tags the products. Followers tap **Shop the look**, and every click goes through her **affiliate links**.
2. A brand sends her a **campaign invitation**. She counters with her rate, accepts, signs the contract, posts the deliverable and gets it approved.
3. Her **earnings** move from held to available, and she requests a **payout**.
4. She upgrades to **Creator Atelier Pro** for more AI credits and checks her **creator analytics** to see which looks drove the most clicks.

### Kora Atelier, a brand in Bengaluru

1. They create a **brand account**, add products with discounts and upload **size charts** so shoppers get accurate Fit Scores. That means fewer returns.
2. Before producing a new trench colour, they run a **design-test poll**: sand against olive. Olive wins 62–38, so they produce olive.
3. They launch a **campaign** and invite creators. Creator posts with tagged products appear in **Shop the Look**.
4. They run a **sponsored ad** on their best post and read **brand analytics** (clicks, conversions, top creators), exporting the report for their team.

### Riya, a personal stylist

1. She publishes a "Wedding guest styling" **service** at ₹2,500 with her **availability**.
2. Clients **book** her through the stylist directory. She completes the sessions and her earnings are recorded.

### The FashionVerse team (admins and moderators)

1. Moderators work through the **report queue** and suspend accounts that break the rules.
2. Admins approve **verification** requests, settle **collaboration disputes** and process **payouts**.
3. They create **coupons** for a sale week, post a platform **announcement** and review **ads**.

---

## How the platform earns money

| Revenue stream | How it works | Status |
|---|---|---|
| Subscriptions | Monthly plans for shoppers, creators and brands (Razorpay) | Built |
| AI credits | Users spend credits on AI features and can top up | Built |
| Advertising | Brands pay for sponsored posts | Built |
| Affiliate commission | Commission on sales from creator links and Shop the Look clicks | Clicks and conversions tracked |
| Collaboration commission | A platform share of creator–brand deals, through the ledger | Built (Python backend) |
| Resale and rental fees | 10% of sales, 15% of rentals | Recorded on completion; online collection not yet built |
| Stylist bookings | A share of each booking | Built |
| Brand insights | Design-test polls and analytics as paid brand features | Polls and analytics built; paid tier not yet built |

---

## How the project is organised

The repository contains two applications:

| Part | Location | What it is |
|---|---|---|
| **Web app** | repository root (`server.ts`, `src/`) | The app people use today: React + Vite interface with an Express API and PostgreSQL. **All features above work here**, except where a row says "Python backend" |
| **Python backend** | `backend/` | A larger, production-grade FastAPI API (466 endpoints): double-entry ledger, Razorpay payments, invoices, click-fraud checks, leaderboards, presence, multi-tenancy, Celery background jobs, Redis and vector search. It runs alongside the web app in Docker but **is not yet connected to the web interface** |
| **Fit engine** | `fit_engine/` | Python FastAPI service behind the web app for Fit & Size Intelligence: measurement-based engine, LightGBM/XGBoost training pipeline (cleaning, feature engineering, encoding, stratified split, evaluation, versioned models, promotion rules, scheduled retraining), monitoring and brand sizing insights. CPU-only (no GPU or paid cloud services): training and periodic retraining run as Celery background jobs in a separate `fit-worker` container (4 threads by default, configurable), and predictions run directly on the CPU. Shares the web app's database. Contract: `fit_engine/API.md`; setup: `fit_engine/README.md` |
| Optional AI service | `ai_service/` | Image models (garment detection, background removal, try-on adapters) used by the Python backend |

Main web app areas:

- `src/components/`: one component per screen (Feed, Stories, Messages, Discover, Wardrobe, Occasion Planner, Pre-loved, Profile, Marketplace portals…)
- `src/routes/`: the API, one file per area (social, media, fashion, marketplace, monetization, AI, fit, occasions, polls, resale, shop-the-look, admin, sessions)
- `src/services/`: AI client, sizing, occasion and shop-the-look logic, uploads, sign-in, ledger

---

## Current limitations

- **Demo catalogue:** 29 demo products from one demo brand, and they reuse 5 demo photos, so some images don't show the actual product. Brands need to add real products and photos.
- **Shopping Assistant:** products have no gender field, so menswear and womenswear are inferred from product descriptions. A gender field on products would make this exact.
- **Resale payments** are settled directly between buyer and seller. The platform fee is recorded but not yet charged online.
- **Festival dates:** lunar festivals (Diwali, Holi, Eid…) show only the month, because exact dates change every year. The festival list needs a yearly update.
- **No screens yet** for brands to upload size charts (API only) or for sellers to edit a listing (API only).
- **Password reset** by email is not built yet (it needs mail server settings).
- **Without the vision model**, Shop the Look matches by text, and the dot positions are estimates.
- **Python backend** is not yet connected to the web interface.
- **Listing Assistant:** the older "Add Catalog Product" form still fills in default colours (Ivory, Charcoal) when none are given, which the assistant then treats as real; use **New listing with AI** instead. Suggestions from the built-in rules are short when a product has few details; the AI model writes fuller copy. It reads only images stored on FashionVerse.
- **Fit models need real data:** the ML model trains only once there are at least 300 verified, labelled fit outcomes (with enough of each class); until then predictions are measurement-based. A synthetic-data model exists for demos only and is not activated by default.
- **Fit areas need brand charts:** the standard chart only has chest, waist and hips, so shoulder, sleeve and inseam predictions appear only when the brand's chart includes them. Footwear and accessories are not size-predicted.
- **Verified purchases depend on brands reporting orders**, since checkout happens on the brand's store.
